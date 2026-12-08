"""Checking a filed CV again, from what is stored: the phase's acceptance, re-runnable.

A CV on file must hold, line by line, what the person approved and nothing else, and every line
must still trace to the bank:

- a line in the person's own words is, word for word, the text of the bullets it names;
- a rewritten line passes every check of ``apps.cv.claims`` against those bullets, and carries the
  lowest evidence level among them;
- each of those bullets is still in the bank, with the same words and the same level (no level
  rises after the fact);
- a summary the writer proposed passes ``apps.cv.rewriting.check_summary`` against the bullets it
  names and the person's own words, and those bullets are still in the bank as they were;
- every skill on the skills line is tagged on a bullet the CV shows;
- the stored PDF has at most two pages, and its text layer reads back as the CV's visible text.

``check`` returns the findings; ``manage.py check_cv_build`` prints them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from apps.cv import building, claims, rewriting
from apps.cv.claims import lowest_level
from apps.cv.document import Language
from apps.cv.models import BuildStatus, CvBuild, CvLine, Decision
from apps.cv.pdf import MAX_PAGES, compare_text, render_html, visible_text
from apps.cv.rewriting import OwnWords, SummarySentence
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

    _check_summary(build, lines, vocabulary, bank, report)
    _check_skills(build, lines, report)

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


def _check_summary(
    build: CvBuild,
    lines: list[CvLine],
    vocabulary: list[str],
    bank: dict[int, ExperienceBullet],
    report: Report,
) -> None:
    if build.summary_decision != Decision.REWRITE:
        own = OwnWords.of(build.header).summary
        kept = build.summary_decision == Decision.ORIGINAL and own
        report.lines.append(f"summary ({'own words' if kept else 'none'}): OK")
        return
    sentences = [SummarySentence.stored(entry) for entry in build.summary_sentences]
    given = building.given_sources(build, lines)
    found = list(
        rewriting.check_summary(
            sentences,
            given,
            OwnWords.of(build.header),
            language=building.language_of(build),
            vocabulary=vocabulary,
            role_words=building.role_words(build).values(),
        )
    )
    if rewriting.summary_text(sentences) != build.summary_proposed:
        found.append("not_the_sentences_checked")
    ids = list(dict.fromkeys(i for sentence in sentences for i in sentence.source_ids))
    for source_id in ids:
        now, then = bank.get(source_id), given.get(source_id)
        if now is None:
            found.append(f"source_removed:{source_id}")
        elif then is None or (now.text, now.evidence_level) != (then.text, then.evidence_level):
            found.append(f"source_changed:{source_id}")
    found = list(dict.fromkeys(found))
    report.lines.append(
        f"summary (rewrite) from bullets {', '.join(map(str, ids)) or 'none'}: "
        f"{'OK' if not found else ', '.join(found)}"
    )
    report.problems.extend(f"summary: {problem}" for problem in found)


def _check_skills(build: CvBuild, lines: list[CvLine], report: Report) -> None:
    shown = building.tagged_on(line for line in lines if building.shown_texts(line))
    skills = building.skills_of(build, lines)
    stray = [skill for skill in skills if skill.casefold() not in shown]
    report.lines.append(
        f"skills: {len(skills)}, "
        f"{'each on a bullet shown' if not stray else 'not on a bullet shown: ' + ', '.join(stray)}"
    )
    report.problems.extend(f"skills: not_on_a_shown_bullet:{skill}" for skill in stray)
