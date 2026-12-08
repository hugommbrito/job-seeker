# 0061. A form's questions come from a paste or from the person, and code sorts them

2026-12-08. Accepted. Adds to Phase 3's "screening-answer bank" (implementation plan, section 7)
and to [ADR 0033](0033-cover-letters-are-flagged-not-refused.md). Its answers are
[ADR 0062](0062-facts-about-a-persons-circumstances-are-answered-in-code.md) and
[ADR 0063](0063-a-forms-other-answers-are-drafted-flagged-and-kept-only-when-saved.md).

## Context

An application form asks its own questions besides the CV: a salary in a given currency, the
city the person will live in, whether they need sponsorship, "what interests you here", "the most
complex system you designed". They sit on the employer's page, on the posting itself or one
click past "Apply". The kept answers of ADR 0033 cover a few kinds, and the person still had to
read each form, find the right answer and adapt it.

The app cannot read that page itself. A browser on the server that opens it and clicks through
is the scraping project rule 7 forbids, and ADR 0019 installs no browser anywhere. Fetching the
page's HTML gets nothing from the forms that build themselves with scripts, and the internal
endpoints those scripts call are not public APIs. One applicant-tracking system documents its
form's questions, but only for postings collected from it; the owner chose not to build that
path, nor a bookmarklet that reads the open page from the person's own browser.

## Decision

- **Two ways in, both the person's.** They paste the form's text (select everything on the page,
  copy, paste), or they type a question. No request is made to the form's page.
- **A paste is read in one call** (`extractor`, prompt `form-reading-v1`, no tools, an answer
  bound to a schema). The paste is untrusted data, delimited, at most 50,000 characters. It is
  kept on the form, so that the call can be shown again (ADR 0049) and the paste read again.
- **Code keeps only what the paste says** (rule 4). A question stands only when its words are
  in the paste, case and spacing ignored. Its help text, its options and its character limit
  are kept on the same terms, and dropped alone when they are not. A question the model gave
  that the paste lacks is listed on the form, not hidden (rule 2), and the person can add it
  with one click. A question already on the form is not added twice, so a form on two pages
  takes two pastes.
- **By hand**: the question's words, its help text, the kind of field (short text, paragraph,
  choice, yes or no, number, file), its options, whether it is required and its limit.
- **Code sorts each question into a topic** from its words, in English and French, never the
  model: salary, work authorisation, sponsorship, location, relocation, start date, links;
  "only you can answer" (how they heard of the job, a referral, other offers and deadlines,
  conferences); voluntary self-identification; a file to upload; why this company; and, for
  everything else, the person's work. The topic decides who answers (ADRs 0062 and 0063). The
  person may change it, and from then on code leaves it alone.
- **A form is one per application**, with at most 60 questions in the order the person keeps.
  A failed or refused reading keeps the paste and says why; the person adds the questions by
  hand (rule 8).

## Consequences

- Two new per-user tables, `cv_applicationform` and `cv_formquestion`.
- A select's options are rarely in copied text (a closed list shows only "Select…"), so the
  person adds the ones that matter. Rules misfile some questions; the topic is one click to
  change.
- A form behind a login or inside a frame is pasted like any other: the person sees it.
- A paste costs one `extractor` call, asked by the person, within that task's daily limit.
