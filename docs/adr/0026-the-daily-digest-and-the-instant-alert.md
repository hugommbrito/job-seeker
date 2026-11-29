# 0026. The daily digest and the instant alert: once a day by a row, at once by a threshold

2026-11-29. Accepted. Builds the last part of the implementation plan, Phase 2, item 7 ("daily
digest with the five best new postings, follow-ups due and the week's interviews; instant
alert above a minimum score").

## Context

A ranking is of use only if what it finds reaches the person. The plan names two messages and
leaves open when the digest goes, what "new" means in it, what happens on an empty day, and
what the alert's minimum is. The Phase 1 deploy also showed that a timer kept by the scheduler
is lost at every deploy.

## Decision

- **The digest is due from an hour of the person's own clock**, eight by default, and is sent
  once that day. "Once" is the notification's dedupe key, which carries the person's date; the
  scheduler only asks every quarter of an hour whose hour has come. A deploy at the wrong
  minute delays a digest and cannot drop or repeat it.
- **"New" is "judged since the last digest"**, and the first digest looks back one day. Up to
  five postings, best first, leaving out what was ruled out, what closed and what is already
  on the board.
- **"Follow-ups due" is the same list the reminders are made from**, under the person's own
  reminder switches: one definition of "due", not two.
- **"The week's interviews" are interview events dated today or in the six days after.**
- **A day with nothing to say sends nothing.** If something turns up later the same day, the
  digest goes then.
- **The digest is an ordinary notification.** It is in the app, it goes out on every channel
  that is on, and quiet hours hold it like anything else. It is plain text everywhere, and a
  posting's title is put on one line.
- **The alert has no default minimum.** Scores are not calibrated yet
  ([ADR 0024](0024-calibration-labels-frozen-sets-and-the-evaluation.md)), so any number chosen
  for the person would be a guess. Until they set one in Settings, nothing is announced at once.
- **A posting is announced once**, when it is first judged at or above the minimum. Judging it
  again or recomputing stored scores announces nothing. The alert is pushed straight after the
  ranking run that produced it.

## Consequences

- The digest's hour is checked every fifteen minutes, so it arrives up to a quarter of an hour
  after the hour.
- A digest whose hour falls inside quiet hours is in the app at that hour and on the phone
  when the quiet hours end.
- Changing a weight can lift an already judged posting above the minimum without an alert.
  The digest and the feed still show it.
- The three channels carry the same words. An email is not formatted beyond plain text.
