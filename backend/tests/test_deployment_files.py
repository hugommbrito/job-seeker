"""Files that must agree and that nothing else compares: the compose files, the code that reads
the environment, and the runbook that tells the operator which variables to set.

The Phase 1 deploy found three faults of exactly this kind, each invisible to every test that
ran one side at a time. These read the files as text and compare the names in them.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
from pathlib import Path

import pytest
from django.conf import settings

ROOT = Path(__file__).resolve().parents[2]
APP_COMPOSE = ROOT / "infra" / "docker-compose.coolify.yml"
GATEWAY_COMPOSE = ROOT / "infra" / "litellm" / "docker-compose.coolify.yml"
GATEWAY_CONFIG = ROOT / "infra" / "litellm" / "config.yaml"
ENTRYPOINT = ROOT / "infra" / "entrypoint.sh"
RUNBOOK = ROOT / "docs" / "operations" / "deploy.md"

_READ_IN_PYTHON = re.compile(
    r"""(?:\benv(?:_bool|_list)?|_secret)\(\s*"([A-Z][A-Z0-9_]+)"|"""
    r"""os\.environ(?:\.get\(|\.setdefault\(|\[)\s*"([A-Z][A-Z0-9_]+)\""""
)
_READ_IN_SHELL = re.compile(r"\$\{([A-Z][A-Z0-9_]+)")


def code_names() -> set[str]:
    """Every environment variable the backend or the entrypoint reads."""
    names: set[str] = set()
    for path in [
        *(ROOT / "backend" / "config").rglob("*.py"),
        *(ROOT / "backend" / "apps").rglob("*.py"),
    ]:
        for match in _READ_IN_PYTHON.finditer(path.read_text()):
            names.add(match[1] or match[2])
    names |= set(_READ_IN_SHELL.findall(ENTRYPOINT.read_text()))
    # NAME_FILE is read wherever NAME is (config.settings.env).
    return names | {f"{name}_FILE" for name in names}


def compose_keys(path: Path) -> set[str]:
    """The variables a compose file hands to a container."""
    return set(re.findall(r"^\s+([A-Z][A-Z0-9_]+):", path.read_text(), flags=re.MULTILINE))


def compose_inputs(path: Path) -> set[str]:
    """The variables a compose file takes from the platform."""
    return set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", path.read_text()))


def runbook_variables() -> set[str]:
    """Every variable the runbook tells the operator to set: the first cell of a table row."""
    return set(re.findall(r"^\| `([A-Z][A-Z0-9_]+)` \|", RUNBOOK.read_text(), flags=re.MULTILINE))


def test_the_compose_file_hands_over_nothing_the_code_does_not_read():
    # A name here that nothing reads is a typo or a leftover: the feature it was meant to
    # configure is silently running on its default.
    read_by_a_container_itself = {
        "REDIS_PASSWORD",  # the broker's own command line
    }
    unread = compose_keys(APP_COMPOSE) - code_names() - read_by_a_container_itself
    assert not unread, f"Named in the compose file and read by nothing: {sorted(unread)}"


def test_the_api_is_told_whether_a_geocoder_is_on():
    # The review queue hides an office waiting for the geocoder only when one is on. Given to
    # the worker alone, the api would read it as off and keep asking (ADR 0036).
    text = APP_COMPOSE.read_text()
    api = text[text.index("\n  api:\n") : text.index("\n  worker:\n")]
    assert "GEOCODER: ${GEOCODER:-}" in api


def _service(name: str) -> str:
    """One service's block of the app's compose file."""
    text = APP_COMPOSE.read_text()
    start = text.index(f"\n  {name}:\n")
    following = re.search(r"\n  [a-z][a-z-]*:\n", text[start + 1 :])
    return text[start : start + 1 + following.start()] if following else text[start:]


def test_only_the_mail_worker_holds_the_key_that_opens_mailbox_passwords():
    # ADR 0038: the private key is a file mounted into mail-reader alone, and only mail-reader
    # takes the queue whose tasks open a password. Anywhere else it is one more place to steal
    # it from, and `mail.E002` would refuse to start that service.
    assert "MAIL_SEAL_PRIVATE_KEY_FILE: /run/secrets/mail/private_key" in _service("mail-reader")
    assert "/data/job-seeker/mail-key:/run/secrets/mail:ro" in _service("mail-reader")
    for other in ("migrate", "api", "worker", "beat"):
        assert "mail-key" not in _service(other), other
        assert "MAIL_SEAL_PRIVATE_KEY" not in _service(other), other
    # Never a variable from the platform: Coolify gives those to every service (ADR 0013).
    assert not {name for name in compose_inputs(APP_COMPOSE) if "PRIVATE_KEY" in name} - {
        "VAPID_PRIVATE_KEY"
    }
    entrypoint = ENTRYPOINT.read_text()
    mail_worker = entrypoint[entrypoint.index("  mail-reader)") : entrypoint.index("  beat)")]
    assert "export SERVICE_NAME=mail-reader" in mail_worker
    assert "--queues mail" in mail_worker
    worker = entrypoint[entrypoint.index("  worker)") : entrypoint.index("  mail-reader)")]
    assert "--queues default" in worker
    # Every task that opens a mailbox is named mailbox.*, and those go to that queue. A task
    # opens one when it calls into the modules that log in.
    assert settings.CELERY_TASK_ROUTES == {"mailbox.*": {"queue": "mail"}}
    from apps.mail import tasks

    tree = ast.parse(Path(tasks.__file__).read_text())
    opening = []
    for function in tree.body:
        if not isinstance(function, ast.FunctionDef):
            continue
        name = next(
            keyword.value.value
            for decorator in function.decorator_list
            if isinstance(decorator, ast.Call)
            for keyword in decorator.keywords
            if keyword.arg == "name"
        )
        logs_in = any(
            isinstance(node, ast.Name) and node.id in {"accounts", "fetching", "suggesting"}
            for node in ast.walk(function)
        )
        if logs_in:
            opening.append(name)
            assert name.startswith("mailbox."), name
    assert opening, "no task that opens a mailbox was found"


def _beat_branch() -> str:
    entrypoint = ENTRYPOINT.read_text()
    return entrypoint[entrypoint.index("  beat)") : entrypoint.index("  migrate)")]


def test_the_scheduler_keeps_its_schedule_in_the_directory_the_server_mounts():
    # ADR 0064: in /tmp, the schedule was forgotten at every deploy. The directory is mounted
    # where the entrypoint writes, into beat alone, and the runbook makes it before the deploy,
    # owned by the user the image runs as.
    assert "- /data/job-seeker/beat:/var/lib/beat\n" in _service("beat")
    for other in ("migrate", "api", "worker", "mail-reader", "jobseeker-redis"):
        assert "/data/job-seeker/beat" not in _service(other), other
    assert "schedule_dir=/var/lib/beat\n" in _beat_branch()
    assert '--schedule "$schedule_dir/celerybeat-schedule"' in _beat_branch()
    assert "install -d -m 700 -o 999 -g 999 /data/job-seeker/beat" in RUNBOOK.read_text()


@pytest.mark.parametrize("directory", ["writable", "missing", "read-only"])
def test_beat_schedules_whether_or_not_it_can_write_its_directory(tmp_path, directory):
    # The directory is made by hand on the server. A deploy without it gets one Docker made,
    # which belongs to root: beat must still schedule, in /tmp as before, and say so.
    if directory == "read-only" and os.geteuid() == 0:
        pytest.skip("root can write anywhere")
    schedule_dir = tmp_path / "beat"
    if directory != "missing":
        schedule_dir.mkdir(mode=0o700 if directory == "writable" else 0o500)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # Stands in for Celery: prints the arguments it was started with, one to a line.
    (bin_dir / "celery").write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    (bin_dir / "celery").chmod(0o755)
    script = tmp_path / "entrypoint.sh"
    script.write_text(
        ENTRYPOINT.read_text().replace(
            "schedule_dir=/var/lib/beat\n", f"schedule_dir={schedule_dir}\n", 1
        )
    )

    started = subprocess.run(
        ["sh", str(script), "beat"],
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
    )

    arguments = started.stdout.splitlines()
    schedule = arguments[arguments.index("--schedule") + 1]
    if directory == "writable":
        assert schedule == f"{schedule_dir}/celerybeat-schedule"
        assert started.stderr == ""
    else:
        assert schedule == "/tmp/celerybeat-schedule"
        assert f"cannot write to {schedule_dir}" in started.stderr


def test_every_container_the_runbook_looks_up_is_found_alone():
    # The runbook's commands find a container with `docker ps -qf name=worker-`, a substring of
    # Coolify's "<service>-<id>" names. A service whose name also contains it (a "mail-worker")
    # would make every such command name two containers and fail.
    services = set()
    for compose in (APP_COMPOSE, GATEWAY_COMPOSE):
        services |= set(re.findall(r"^  ([a-z][a-z-]*):$", compose.read_text(), flags=re.M))
    filters = set(re.findall(r"docker ps -qf name=([a-z][a-z-]*-)", RUNBOOK.read_text()))
    assert {"api-", "worker-"} <= filters
    for name in filters:
        found = [service for service in services if name in f"{service}-"]
        assert len(found) == 1, (name, found)


def test_every_variable_in_the_runbook_exists_somewhere():
    # The runbook is followed by hand. A variable it names that no file takes is a step that
    # changes nothing, and nobody is told.
    taken = (
        compose_inputs(APP_COMPOSE)
        | compose_inputs(GATEWAY_COMPOSE)
        | set(re.findall(r"os\.environ/([A-Z][A-Z0-9_]+)", GATEWAY_CONFIG.read_text()))
    )
    documented = runbook_variables()
    assert documented, "the runbook's variable tables were not found"
    unknown = documented - taken
    assert not unknown, f"In the runbook and in no compose file: {sorted(unknown)}"


def test_an_unset_user_agent_still_names_the_app(monkeypatch):
    # The compose file passes the variable through empty when the operator set nothing.
    assert settings.HTTP_USER_AGENT.startswith("job-seeker/")
    compose = APP_COMPOSE.read_text()
    assert "HTTP_USER_AGENT: ${HTTP_USER_AGENT:-}" in compose
    source = (ROOT / "backend" / "config" / "settings.py").read_text()
    assert 'env("HTTP_USER_AGENT", "").strip() or' in source


def test_the_runbook_lets_the_workers_key_call_every_alias_the_gateway_has():
    # A new alias needs three things: the gateway's configuration, the provider's key, and the
    # worker's key being allowed to call it. The third is a command in the runbook, typed by
    # hand; this keeps the list in that command the same as the gateway's.
    aliases = set(re.findall(r"^\s*- model_name: (\S+)$", GATEWAY_CONFIG.read_text(), flags=re.M))
    lists = re.findall(r'\\?"models\\?": \[([^\]]+)\]', RUNBOOK.read_text())
    assert lists, "the runbook's command for the worker's key was not found"
    latest = set(re.findall(r"[a-z][a-z-]+", lists[-1]))
    assert latest == aliases
    # And every alias the app asks for is one the gateway has.
    assert settings.EMBEDDING_ALIAS in aliases
    assert {spec["model"] for spec in settings.LLM_TASKS.values()} <= aliases


def test_the_image_carries_the_made_up_sets_the_runbook_runs():
    # The evaluation commands are run inside the container, where only what the image copied
    # exists. The runbook names these files; the image has to have them.
    assert "COPY evals/ /app/evals/" in (ROOT / "infra" / "Dockerfile").read_text()
    named = set(re.findall(r"evals/[a-z]+/[a-z0-9-]+\.json", RUNBOOK.read_text()))
    assert named, "the runbook no longer tries the evaluation on a made-up set"
    for path in named:
        assert (ROOT / path).is_file(), path
    assert "evals/" not in (ROOT / ".dockerignore").read_text()


def test_the_client_registers_the_service_worker_where_the_build_puts_it():
    # A file in web/public is served from the root of the site, which is the only place a
    # service worker may control the whole app from. The client names that path in a string.
    assert (ROOT / "web" / "public" / "sw.js").is_file()
    assert 'const WORKER = "/sw.js";' in (ROOT / "web" / "src" / "lib" / "push.ts").read_text()
    # The page's own policy lets a worker load from the same origin and from nowhere else.
    assert settings.SECURE_CSP["default-src"] == ["'self'"]
    assert "worker-src" not in settings.SECURE_CSP


def _packages(text: str, after: str) -> set[str]:
    """The Debian packages of the first `apt-get install` after the given words."""
    command = text.split(after, 1)[1].split("install", 2)[2]
    # The packages end at the next command: a cache built, or the lists removed.
    command = command.split("&&", 1)[0].split("\n      - ", 1)[0]
    words = re.findall(r"(?<![\w-])[a-z0-9][a-z0-9.+-]*[a-z0-9]", command)
    return {word for word in words if word not in {"y", "qq", "no-install-recommends"}}


def test_ci_installs_the_pdf_libraries_and_fonts_the_image_has():
    # The tests that lay out a real PDF run in CI only because CI has what the image has. A
    # package added to one and not the other would test a different renderer from the one
    # that makes the CVs.
    dockerfile = (ROOT / "infra" / "Dockerfile").read_text()
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    image = _packages(dockerfile, "FROM python:3.14-slim AS runtime")
    ci = _packages(workflow, "The PDF renderer's libraries and the CV's fonts")
    assert {"libpango-1.0-0", "fonts-crosextra-carlito"} <= image
    assert image == ci


def test_the_cv_check_is_a_command_the_runbook_runs():
    # The runbook asks for it inside the worker after a deploy.
    command = ROOT / "backend" / "apps" / "cv" / "management" / "commands" / "check_cv_pdf.py"
    assert command.is_file()
    assert "check_cv_pdf" in RUNBOOK.read_text()
