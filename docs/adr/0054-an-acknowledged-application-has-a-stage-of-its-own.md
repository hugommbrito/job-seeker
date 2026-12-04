# 0054. An acknowledged application has a stage of its own

2026-12-04. Accepted. Adds a stage to the plan's board (Phase 1) and changes one mapping of
[ADR 0041](0041-a-message-is-linked-and-proposed-never-applied.md): application received →
Applied.

## Context

Most employers answer an application with an automatic email: "thank you for applying", "your
application has been received", sent from their own domain or from an applicant-tracking
system. The classifier already reads these as `confirmation`, and ADR 0041 had approving one move
the card to Applied. A card the person had already moved to Applied did not move at all, so the
board could not tell an application the employer has acknowledged from one that may never have
arrived, such as a form that failed or a portal that dropped it.

## Decision

- A stage **Confirmed** sits between Applied and Recruiter. A card reaches it when the employer
  has acknowledged the application.
- A `confirmation` email proposes Confirmed. Approving it moves an Applied card (or an earlier
  one) forward, and a new card made from it starts at Confirmed, applied on the email's date.
  As for every kind, a card never moves backwards and the person approves each change.
- Moving a card to Confirmed from an earlier stage dates the application, as Applied does: the
  employer's acknowledgement means it was made by then.
- Confirmed counts as waiting on the employer, like Applied: the quiet-days reminder and the
  45-day decision clock apply to it. An automatic reply is not an answer.
- Proposals already waiting when this shipped, made from a confirmation and asking for Applied,
  are pointed at Confirmed by a migration. Decided proposals keep what was approved, and cards
  moved to Applied by an approved confirmation stay where they are: moving them would change a
  stage without the person's approval.

## Consequences

- The board has nine columns. The column is empty for applications whose employer sends no
  acknowledgement, and those cards go from Applied to Recruiter or Interviews as before.
- An application that stays in Applied for a few days without a confirmation is a hint to check
  that it was received. Nothing reminds the person of this yet.
- The migration that adds the stage only widens a check constraint, so every existing row stays
  valid. Reversing it fails while any card is in Confirmed.
