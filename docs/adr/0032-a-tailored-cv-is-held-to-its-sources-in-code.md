# 0032. A tailored CV is chosen in code, rewritten by the model and held to its sources in code

2026-11-30. Accepted. Builds the tailored CV of Phase 3 in the implementation plan, section 7,
and enforces project rule 5 ("every generated CV bullet cites its source bullets and inherits the
lowest evidence level among them"). The verb rule (check 3) is refined by
[ADR 0034](0034-the-cv-writer-is-measured-with-the-apps-own-checks.md). How checks 3 to 6 read words a
slash joins is set by [ADR 0065](0065-words-a-slash-joins-are-read-as-if-written-apart.md).

## Context

The plan asks for bullet selection per track and posting, rewritten bullets that carry their
sources and inherit their lowest evidence level, code checks on verbs, numbers, names and
vocabulary, and the person's approval of a diff per bullet before the build becomes the sent
version. A check that only asks the model to behave does not count: what stands must be decided
by code over what the person put in the bank.

## Decision

- **A CV starts from the analysis** of the application's posting (ADR 0031): its track, its
  requirements, the bullets its verdicts cite. Code scores each bullet of the track (3 per
  must-have it supports, 1 per nice-to-have, half for a partial verdict, 0.5 per posting tool it
  is tagged with, up to 1 for a recent role) and keeps up to 6 for the latest role, 4 for each
  other, 18 in all. Work and education roles are always listed; a role's lines go most relevant
  first. The same order gives each line its priority: the least relevant, and among equals the
  older, are dropped first when the CV runs past two pages.
- **A build freezes what it starts from**: the roles, each line's source bullets with their text,
  level, skills and numbers, and the header. The review and the PDF say the same thing whatever
  happens to the bank meanwhile.
- **The model proposes** one line per bullet, or one for two or three bullets of the same role,
  naming them in `source_bullet_ids`, through the `writer` alias at high effort, with no tools.
  The posting's requirements are in the request, delimited as data, to decide what to bring
  forward; the prompt states every rule below so that fewer lines are refused.
- **Code decides** (`apps.cv.claims`), on every line, whatever the prompt said:
  1. the sources are bullets it was given, of one role, each used once;
  2. the line's level is the lowest of its sources, computed (the model gives none);
  3. it opens with a verb listed for that level or a lower one, in the CV's language (English and
     French lists), and no plainly stronger verb ("built", "led", "conçu", "dirigé") appears
     anywhere in it;
  4. every number in it, in figures or words, is stated by its sources;
  5. every name in it (a capitalised word past the first, an acronym, letters mixed with digits,
     capitals inside a word) appears in its sources, their skills and numbers, or their role's
     title and organisation;
  6. a skill the bank or the posting names appears only if a source is tagged with it or says it.
  Each failure is a named problem. The checks lean strict: refusing a true line costs a click,
  passing a false one would cost the person their credibility.
- **The person decides each line**: use the rewrite (only when it has no problem), keep their own
  words (the source bullets exactly as the bank had them), or leave it out. The database refuses a
  line marked "rewrite" while it has a problem or no proposal. A model failure, a refusal or no
  gateway leaves every line in the person's words, with the reason (rule 8).
- **The PDF** is made by the worker once every line is decided, with the checks of ADR 0029 and
  the Canadian format. Its skills line lists only skills tagged on the bullets it shows, the
  posting's first. When it passes, it is filed as one of the application's documents (kind CV):
  that is the sent version. When it does not, the build returns to review with the reasons.
- **French (Canada)** is the default when the analysis found the posting in French; the person
  may choose either. The French verb list applies, so an English line in a French CV is refused.
- **The header** (name, headline, city, email, phone, links, languages, summary) is the person's
  own words, kept once per person (`cv_cvdetails`) and copied into each build, where it can be
  adjusted for that CV. A build cannot start without a name.

## Consequences

- Rewrites that say true things in words the lists do not hold are refused; the lists grow as
  real use shows which verbs are missing. The person's own words are always available.
- A line written from several bullets is kept, if refused, as each of its bullets.
- Three new per-user tables: `cv_cvdetails`, `cv_cvbuild`, `cv_cvline`.
- One model call per CV, within the daily limit per person.
