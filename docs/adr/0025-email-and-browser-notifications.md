# 0025. Email and browser notifications: two more channels, and web push without a library

2026-11-29. Accepted. Builds the channels of the implementation plan, Phase 2, item 7 ("Email
(SMTP) and web-push (VAPID, service worker) channels"), on the delivery mechanism of
[ADR 0010](0010-telegram-linking-and-delivery.md).

## Context

Telegram was the only way a notification left the app. The plan adds email and browser
notifications before the daily digest, which is meant to arrive on all three. Both need
something from outside (a mail account, a key pair), both send to an address that is not
fixed in the code, and web push needs code in the browser that runs when the app is closed.

## Decision

- **A channel is a kind, and a delivery is the same for all of them.** One notification, one
  delivery row per channel that is on, claimed before it is sent. Quiet hours hold every
  channel. A delivery on a channel this server cannot send through yet waits and is sent once
  it can: setting up email later does not lose what was raised meanwhile.
- **Email goes to the address the person signs in with**, and to no other. There is nothing
  to link or to verify: the owner created the account with that address. It is on or off.
  Messages are plain text; a subject is one line.
- **Email is configured with Django's `MAILERS`**, which Django 6.1 introduces and which
  replaces the `EMAIL_` settings. The variables are named `SMTP_` so that none of them
  collides with a setting Django is removing.
- **Web push is written directly on the `cryptography` library**: message encryption
  (RFC 8291), the signed header (RFC 8292) and the request (RFC 8030), about a hundred lines.
  The library usually used for this brings nineteen packages, among them a second and a third
  HTTP client. A test reproduces RFC 8291's own worked example octet for octet, and another
  decrypts a message the way a browser does.
- **The address a push is sent to comes from a browser, so it is held to a list.** Only an
  https address on the push services of Chrome, Firefox, Safari and Edge is accepted, when a
  browser subscribes and again when a push is sent. A redirect is not followed. This is the
  same guard as for a posting's address ([ADR 0019](0019-capture-from-an-address.md)), with a
  list instead of a resolution, because the destinations are few and known.
- **The public key is given to every service and the private key to the worker.** They are two
  variables that must agree, so the worker checks that they are a pair before it sends
  anything. A pair that is half set or mismatched is not treated as "off": it appears in the
  counts of the delivery run and in the log, and the other channels carry on. Signed with the
  wrong key, every push would be refused, and each refusal would look like a browser that had
  left.
- **A browser that is gone is forgotten**, and when the last one is, the channel is switched
  off, as a blocked bot is. At most five browsers per person.
- **The service worker does two things**: it shows the notification it was sent, and opens the
  app when it is pressed, on the app's own origin whatever the message says. It caches
  nothing and intercepts no request, so it cannot serve a stale app.
- **One test message for every channel that is on.**

## Consequences

- A push message's words are encrypted for the browser; the push service still learns when
  this server sent something and how long it was. That is inherent to web push.
- Browser notifications need https and a browser that supports them. On an iPhone the app has
  to be added to the Home Screen first.
- Changing the key pair silently invalidates every subscription. The runbook says to keep it.
- The mail account's password and the private key are ordinary variables of the app
  ([ADR 0013](0013-worker-secrets-are-coolify-variables.md)).
- An email that the mail server accepted and then bounced is not noticed.
