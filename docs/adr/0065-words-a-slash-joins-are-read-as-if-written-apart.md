# 0065. Words a slash joins are read as if written apart

2026-12-08. Accepted. Adds to [ADR 0032](0032-a-tailored-cv-is-held-to-its-sources-in-code.md)
(checks 3 to 6) and to the checks of a letter, a CV's summary and a form's answers, which use
the same code.

## Context

The checks read a line in tokens, and a slash stays inside a token, so "JavaScript/TypeScript"
was one name. Code looked for that pair whole in the sources and refused a true line whose
bullets were tagged JavaScript and TypeScript: "It names something your bullets do not", with
**Use the rewrite** disabled. When the posting listed the pair as one skill, the vocabulary
check refused it too. The same reading hid what a pair claims: "designed/built" in a line resting
on supervised work, and "five/six" analysts, passed the verb and number checks, which saw one
word that was neither a verb nor a number.

## Decision

- **Words a slash joins are read as if written apart, by every check in `apps.cv.claims`**, in
  the line and in its sources:
  - a name stands when the sources give it whole or give each of its parts, each looked for as a
    single name is (the bullets' text, skills and numbers, the role's title and organisation). A
    part they lack leaves the line refused;
  - a skill the bank or the posting names as a pair is shown when each part is tagged on the
    sources or said by them;
  - each part counts for the verb and number checks: a strong verb in a pair claims as much as on
    its own, and a number word states its number. A strong verb the sources use in a pair, for
    someone else, may stay, as it may written apart.
- **A CV line still opens with one listed verb.** "Reviewed/approved" is not one and is refused,
  as before. In a summary's sentence, the first of the pair is its opening verb.
- **No other mark splits a word.** A hyphen, a point, a plus, a hash and an apostrophe join one
  name ("React-Native", "Node.js", "C++", "C#", "O'Reilly") whose pieces would name something
  else on their own, so reading them apart would let a new name through. Spaces, commas, "&",
  dashes and brackets already separate words.

## Consequences

- A pair stands exactly when the same words written apart would: nothing it names stands without
  a source, and nothing it claims escapes a check.
- A line's problems are found when it is proposed and kept with it. Lines proposed before this
  keep theirs; a new tailored CV is checked under this rule.
- Left as they were, for a later decision: a number word joined by a hyphen ("thirty-five",
  "three-person") is not read as a number at all, and a name followed by "'s" is looked for with
  it.
