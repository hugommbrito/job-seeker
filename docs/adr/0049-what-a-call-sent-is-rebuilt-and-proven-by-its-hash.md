# 0049. What a call sent is built again from its source and proven by its hash, never stored

2026-12-02. Accepted. Adds to [ADR 0048](0048-a-persons-model-calls-are-theirs-to-see-task-by-task.md)
and keeps [ADR 0008](0008-model-gateway-calls-and-keys.md) ("content sent to the model is not
stored").

## Context

The audit should show what each call sent. `llm_calls` holds no prompt on purpose: what is sent
holds a person's emails, CV and the postings they read, and the gateway is set not to keep
prompts either. Storing it per call would keep that text twice, in every backup, and the
judging prompt alone runs to thousands of tokens. The owner chose to rebuild it.

## Decision

- **Each kind of call has a builder** (`apps.llm.rebuild`) that makes the instructions and the
  content again with the same functions the call used, from the posting, message, application,
  import or build the call names. Where a call site built its content inline (the CV writer),
  that code became a function the call and the builder share.
- **The hash proves it.** Every call already stores the hash of its instructions, content and
  answer schema. A rebuilt prompt with the same hash is exactly what was sent, and the page
  says so. A different hash means the source or the instructions changed since: the page shows
  what would be sent today and says which of the two changed.
- **Some calls cannot be shown again, and say why**: a source deleted since; a tag suggestion,
  which is twenty companies chosen by what was waiting at that hour; the embedder, which sends
  no prompt.
- **A test reads every call site** and fails when a kind of call has no builder, so a new model
  task cannot slip past the audit.
- The rebuilt text is the person's own or shared, read in their tenant context, and shown as
  text.

## Consequences

- An exact copy is shown only while the source is unchanged. For a posting judged months ago
  whose text or whose evidence has changed, the page shows today's version, marked as such.
- Opening a call's detail does the work of building its prompt (reading the posting and, for
  judging, the evidence), which is a few queries.
