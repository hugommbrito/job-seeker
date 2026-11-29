# 0018. The admin is served on an internal host only, and the catalog of companies is shared

2026-11-29. Accepted. Builds the admin that [ADR 0011](0011-url-capture-and-admin-move-to-phase-2.md)
moved to Phase 2, and the watchlist of the implementation plan, section 7, Phase 2, item 3
(without its seeding, which waits for the owner's approval).

## Context

The plan asks for an admin "for the owner only, [that] registers catalog and operations models
only (never tenant models), and is not routed on the public hostname". The user model has
roles, not Django's staff flag or permission tables. The app has one URLconf and one container.

The watchlist needs a catalog of companies to choose from, and a way for it to grow after the
first researched list.

## Decision

- **One rule for permissions.** The admin site and every model and inline on it allow the
  owner everything and anyone else nothing. Its sign-in form refuses a non-owner with the same
  message as a wrong password, and counts failures in the app's own throttle.
- **Only shared tables are registered**: companies with their offices, collected postings
  (read-only), source state and runs, task runs (read-only). A test fails if a per-user table
  or the user table is ever registered, and another crawls every admin page as the owner and
  fails if any tenant's canary appears.
- **Served by host, not by path.** The public URLconf has no admin route. A middleware gives
  the admin's URLconf to a request whose host is in `DJANGO_ADMIN_HOSTS`, empty by default. The
  public proxy forwards only the public hostname, so such a host is reachable only from inside,
  in practice through an SSH tunnel to the container.
- **The catalog of companies is shared, and a member may add to it.** A member can search it
  by name and follow a company, and can add one from the address of its board on Greenhouse,
  Lever or Ashby. The board is recognised from the address alone; no request is made, and the
  worker's next reading shows whether it exists. The guest sees no catalog.
- **A researched list is loaded from a file that stays out of the repository**, with
  `manage.py import_companies`. Which companies someone targets is personal context.

## Consequences

- Another container on the server's shared network could reach the api directly with an admin
  host in its request and get the sign-in form. It still needs the owner's password, under the
  throttle.
- The tunnel is plain HTTP to `localhost`, where Chrome and Firefox send a secure cookie and
  Safari does not.
- A company added from an address carries its board's name as its own until somebody corrects
  it in the admin.
- A member can add a board that does not exist; its readings fail with 404 every six hours
  until the owner removes it. The catalog is capped at 300 companies.
- A careers page on a company's own domain is not recognised. Its board's address, or the
  address of one of its postings, is.
