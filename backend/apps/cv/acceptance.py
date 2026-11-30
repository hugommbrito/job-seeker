"""Checking a filed CV again, from what is stored: the phase's acceptance, re-runnable.

A CV on file must hold, line by line, what the person approved and nothing else, and every line
must still trace to the bank:

- a line in the person's own words is, word for word, the text of the bullets it names;
- a rewritten line passes every check of ``apps.cv.claims`` against those bullets, and carries the
  lowest evidence level among them;
- each of those bullets is still in the bank, with the same words and the same level (no level
  rises after the fact);
- the stored PDF has at most two pages, and its text layer reads back as the CV's visible text.

``check`` returns the findings; ``manage.py check_cv_build`` prints them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from apps.cv import building, claims, rewriting
from apps.cv.claims import lowest_level
from apps.cv.document import Language
from apps.cv.models import BuildStatus, CvBuild, Decision
from apps.cv.pdf import MAX_PAGES, compare_text, render_html, visible_text
from apps.documents.store import document_store
from apps.experience.models import ExperienceBullet


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems


def check(build: CvBuild) -> Report:
    """In a tenant context: every finding on a filed build."""
    report = Report()
    if build.status != BuildStatus.FINAL or build.document is None:
        report.problems.append("not_filed")
        return report
    lines = list(build.lines.order_by("priority", "id"))
    words = building.role_words(build)
    vocabulary = sorted(
        {
            skill
            for skills in ExperienceBullet.objects.values_list("skills", flat=True)
            for skill in skills
        }
        | set(build.stack)
    )
    bank = {bullet.pk: bullet for bullet in ExperienceBullet.objects.all()}
    language: Language = "fr-CA" if build.language == "fr-CA" else "en-CA"

    for line in lines:
        shown = building.shown_texts(line)
        if not shown:
            continue
        ids = [source["id"] for source in line.sources]
        how = "rewrite" if line.decision == Decision.REWRITE else "own words"
        found: list[str] = []
        if line.evidence_level != lowest_level(source["evidence_level"] for source in line.sources):
            found.append("level_not_lowest")
        if line.decision == Decision.REWRITE:
            given = {s.id: s for s in rewriting.source_of(line, words.get(line.role_id, ""))}
            verdict = claims.check_line(
                line.proposed, ids, given, language=language, vocabulary=vocabulary
            )
            found.extend(verdict.problems)
            if verdict.level != line.evidence_level:
                found.append("level_not_lowest")
        elif shown != [source["text"] for source in line.sources]:
            found.append("not_the_sources_words")
        for source in line.sources:
            now = bank.get(source["id"])
            if now is None:
                found.append(f"source_removed:{source['id']}")
            elif now.text != source["text"] or now.evidence_level != source["evidence_level"]:
                found.append(f"source_changed:{source['id']}")
        found = list(dict.fromkeys(found))
        state = "dropped to fit" if line.pk in build.dropped else "on the CV"
        verdict_text = "OK" if not found else ", ".join(found)
        report.lines.append(
            f"line {line.pk} ({line.evidence_level}, {how}, {state}) from bullets "
            f"{', '.join(map(str, ids))}: {verdict_text}"
        )
        if line.pk not in build.dropped:
            report.problems.extend(f"line {line.pk}: {problem}" for problem in found)

    cv = building.document_of(build, lines)
    printed = cv.without(
        {
            bullet.key
            for bullet in cv.bullets()
            if int(bullet.key.split(":", 1)[0]) in set(build.dropped)
        }
    )
    facts = building.read_back(document_store().read(build.document))
    report.lines.append(f"pdf: {facts.pages} page(s), fonts {', '.join(facts.fonts) or 'none'}")
    if facts.pages > MAX_PAGES:
        report.problems.append("pdf: more than two pages")
    text = compare_text(visible_text(render_html(printed)), facts.text)
    report.lines.append(f"pdf: text layer {'matches' if text.matches else 'DIFFERS'}")
    if not text.matches:
        report.problems.append(f"pdf: text layer differs near …{text.found_near}…")
    return report
