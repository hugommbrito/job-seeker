# 0066. A posting is set aside with a reason, and what a person answered is labelled first

2026-12-09. Accepted. Changes part of [ADR 0023](0023-the-feed-and-what-a-person-can-do-with-a-posting.md)
(the thumbs) and adds to [ADR 0024](0024-calibration-labels-frozen-sets-and-the-evaluation.md)
(which postings the sample offers).

## Context

The feed had three exits for a posting: saving it to the board, hiding its whole company, or the
posting closing. A person who would not apply to one posting of a company they still follow had
no way to take it off the top of **Ranked**. The thumbs looked like that way and were not: a
thumb changed no score, by design, and nothing read it afterwards. The plan meant thumbs to feed
the next labelled set (plan, 5.6), but the label sample never looked at them. A person read a
thumb down as "remove this" and saw nothing happen.

## Decision

- **"Not for me" replaces the thumbs.** It sets the posting aside: ruled out at once with the
  reason `dismissed` and the person's reason, if they gave one, and kept out by every ranking
  run, as a hidden company is. The reasons are categorical: not the kind of work, the wrong
  level, location or workplace, pay, the company or team, something else. One is asked for in a
  second tap, never required.
- **Setting aside changes no score.** The verdicts stay. A ranking run takes the score off, as it
  does for anything ruled out, and **Put back** gives the posting the score its stored verdicts
  make at once, with no model call, as showing a company again does (ADR 0037).
- **Only a posting still in play is set aside.** One on the board is closed on the board; one a
  filter ruled out is already out.
- **Saving to the board is the positive answer**; there is no thumb up.
- **The label sample offers what the person answered first.** Within each place a posting can
  stand, a posting saved to the board or set aside for a reason about the posting comes before
  the rest. Set aside for the company or team says nothing about the ranking, and is not put
  first. A posting set aside is offered where the ranking had it (judged, or not judged yet), and
  labelled there: it was not ruled out by a filter, so it is no case for checking one. Labels
  stay blind: the sample shows no score, no verdict and no reason.
- **The thumbs given before become postings set aside**: a thumb down on a posting still in play
  is one set aside with no reason given. A thumb up has no successor. The thumb columns leave the
  model and stay in the table for one release, so the release still running during the deploy
  can read them; a later migration drops them.

## Consequences

- The top of **Ranked** is the person's to clear, one posting at a time, and each one they clear
  with a reason about the posting is a case the next labelled set asks about first.
- A reason is the person's own, not a label. The evaluation still measures against fit labels
  given blind; a posting set aside for "not the kind of work" is only more likely to be labelled.
- Setting a company's postings aside one by one is not hiding it: its next posting still comes
  in. Hiding the company remains the way to stop them all.
- The table keeps two unused columns until the migration that drops them.
