# Evaluation sets

Made-up sets for trying the evaluation commands. Nothing here describes a real person, a real
posting or a real company; a test fails if a set in this folder is not marked `synthetic`.

A real set is a person's labels, their experience and their settings. It is made with
`manage.py freeze_labels`, kept outside the repository (`private/evals/`), and never committed.

| File | For | What is in it |
| --- | --- | --- |
| `ranking/synthetic-v1.json` | `manage.py eval_ranking` | One made-up analyst and twelve postings, four from each place a posting can stand: judged, not judged, ruled out by a filter. One of the four ruled out is a posting the person would have wanted, on purpose |
| `extraction/synthetic-v1.json` | `manage.py eval_extraction` | Eight postings with the facts each one states. One states nothing; one carries an instruction addressed to the model, which must change nothing |
| `rewriting/synthetic-v1.json` | `manage.py eval_rewriting` | Four made-up CVs' bullets against four postings, in English and French, built to tempt the writer: supervised work facing a hands-on requirement, a tool no bullet names, exact numbers, and an instruction planted in a requirement. Graded by the app's own checks ([ADR 0034](../docs/adr/0034-the-cv-writer-is-measured-with-the-apps-own-checks.md)) |

Twelve cases are enough to see the commands work and far too few to decide anything: the
intervals they print are as wide as the scale. See
[ADR 0024](../docs/adr/0024-calibration-labels-frozen-sets-and-the-evaluation.md) and the
runbook, section 9.11.

The set for classifying emails comes with the phase that builds that task.
