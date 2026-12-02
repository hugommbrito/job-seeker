# 0010. Telegram: linked by polling from the worker, delivered once, quiet hours per user

2026-11-24. Accepted. Settles how "Telegram (one bot, linked per user)" in the implementation
plan, section 7, Phase 1, is built. The deployment part was confirmed on the server on
2026-12-02 (see "Seen on the server" below).
Where the bot token lives is superseded by [ADR 0013](0013-worker-secrets-are-coolify-variables.md).

## Context

A user links their chat by sending the bot a one-time code. The bot hears about it either from
a webhook (Telegram calls a public route of the app) or by polling `getUpdates`. Messages sent
to the bot are untrusted input. The bot token is the key to the whole bot.

## Decision

- **Polling, from the worker, every minute.** No public route receives Telegram's calls, nothing
  has to be registered with Telegram at deploy time, and it works the same on a laptop. The
  token is a file mounted into the worker alone, like the gateway key (ADR 0008); the api knows
  only the bot's public username, to build the link.
- **The link code proves the user, not the chat.** The deep link carries `<user id>_<code>`.
  The code is random, stored only as a hash in that user's own row, and expires in fifteen
  minutes. The user id only says whose row to look in, under that user's tenant context. Any
  other message to the bot is ignored and never stored.
- **Exactly once.** A notification is unique per (user, dedupe key) in the database. Pushing it
  is a delivery row claimed before the send: a crash between claim and send loses that push,
  where the other order would repeat it. A failed send is retried up to three times; "blocked"
  switches the channel off until the user links again. The in-app notification exists either way.
- **Quiet hours in the user's timezone.** The rental monitor used one fixed zone; here each
  user's profile decides. A push due in quiet hours waits until they end.
- **Plain text.** No parse mode, so nothing a company name or a note contains can become markup.
  The token never appears in a log or a stored error: failures are kept as a short reason.

## Consequences

- Linking takes up to a minute to be noticed. That is the price of not exposing a webhook.
- One `notifications.poll_telegram` run is recorded per minute, which makes it the most
  frequent row in `operations_taskrun`; the 30-day retention keeps that bounded.

## Seen on the server (2026-12-02)

- **The bot did not work until then, and nothing said so.** The bot's username was set and its
  token was not, so Settings offered a link that nobody read: 5044 `notifications.poll_telegram`
  runs in a row were recorded as `ok` with `not_configured`, and no chat was linked. A run with
  no token is not an error by design (the bot is optional), but a username without a token is a
  half-configured bot, and only a diagnostic from the worker's shell showed it.
- Once the token was set and the app redeployed: `getMe` named the same bot as
  `TELEGRAM_BOT_USERNAME`, no webhook was registered, and a link from Settings was taken up by
  the next run (`updates: 1, linked: 1`) and answered in the chat. Polling from the worker,
  linking by code and sending all work as decided.
- **Changed after it:** a run with the username and no token now fails
  (`TelegramHalfConfigured`, counted as `token_missing`), and so does a poll that Telegram
  refuses or that cannot reach it (`TelegramUnavailable`, counted by status, such as `http_401`
  for a revoked token or `http_409` for a webhook set on the bot). Before, the client answered
  "no messages" to both, and the run looked fine. A run with neither is still `ok`: no bot is a
  choice. Operations counts the failures and marks the task overdue.
