# 0013. The worker's secrets are Coolify variables, shared with the api

2026-11-27. Accepted. Supersedes the "Keys" part of ADR 0008 about the worker's key, and the
part of ADR 0010 about where the bot token lives. ADR 0008's gateway settings and ADR 0004's
file for the schema owner's credential are unchanged.

## Context

ADRs 0008 and 0010 kept the gateway key and the Telegram bot token out of the api: each was a
file in a directory on the server mounted into the worker alone, and the api refused to start
with a model credential in its environment (`llm.E001`). That is one more directory and two
files managed by hand on the server, outside Coolify's UI, for the two secrets of Phase 1.

The worker stays in the same compose application as the api, for reasons that do not change:
both must run the same commit, the worker must start after `migrate`, and a second application
would build the same image twice and duplicate the shared variables. In one compose application,
Coolify gives every variable set in its UI to every service (ADR 0004).

## Decision

- `LLM_GATEWAY_KEY` and `TELEGRAM_BOT_TOKEN` are ordinary variables of the app in Coolify. The
  compose file names them under the worker only, but the api receives them as well.
- `llm.E001` is removed: with the key in a shared variable, the api would never start.
- The code still reads `NAME_FILE` for either secret, so moving back to files needs no code change.
- Unchanged: the Anthropic key, LiteLLM's master key and its database URL live only in the
  gateway's own Coolify resource, and the schema owner's DSN is still a file for `migrate` alone.

## Consequences

- No secret of Phase 1 is managed on the server by hand; deploy steps 7.2 to 7.4 are shorter.
- The api, the service that faces the internet, holds both secrets. A flaw that exposes its
  environment, or lets a request reach arbitrary code, gives away a gateway key and the bot. The
  gateway key is limited by its budget and its model list (`max_budget`, `budget_duration`),
  so the loss is bounded by the budget; the bot token is not limited and has to be revoked with
  BotFather if it leaks.
- Nothing fails loudly any more if a model credential reaches the api. The runbook's check only
  covers the Anthropic and LiteLLM keys, which must still never be in this app.
