# 0052. The web client has a design system and a sidebar shell

2026-12-03. Accepted. Adds to the plan's front-end stack (section 3.1: React, Tailwind,
shadcn/ui) and to [ADR 0005](0005-web-scaffold-scope.md), which left the look of the client
open.

## Context

The client grew page by page for four phases on shadcn's neutral defaults. Each page wrote its
own title, loading line, error line, empty message and card layout, so the same thing looked
slightly different from page to page, and a new page copied whichever page was nearest. Status
was shown with two badge colours, where red meant both "rejected" and "overdue". The top bar
held nine links in a row and wrapped on a phone. Nothing switched the dark tokens on, though
they were defined.

## Decision

- **Tokens are the only source of colour, type and depth.** `web/src/index.css` defines a
  palette of cool neutrals with one indigo accent, semantic `success`, `warning` and `info`
  beside `destructive`, three elevation steps, and a dark theme designed with the light one.
  Every text pair is measured at 4.5:1 or more in both themes. Headings use Plus Jakarta Sans
  and the rest Geist, both self-hosted through Fontsource, so the strict content security
  policy needs no change.
- **A sidebar shell.** On screens 1024px and wider, navigation is a rail grouped as Discover,
  Track, You and System; on smaller screens the same rail opens as a drawer from a top bar. The
  groups are configured in one file. The rail's foot holds the signed-in person, a theme switch
  (light, dark, or the device's own, kept in the browser) and sign out.
- **Pages are assembled from shared pieces.** `Page`, `PageHeader` and `Section`; `Loading`,
  `ErrorAlert`, `FormError` and `EmptyState`; `Tag` for status by meaning and `SegmentedTabs`
  for views over a list. `web/DESIGN.md` describes them and the patterns between them.
- **The generated shadcn components stay as generated.** They are themed through the tokens;
  the one rule that reaches them by `data-slot` gives cards the theme's shadow.
- **Behaviour is unchanged.** Every route, action, accessible name and visible wording stayed
  as it was; the existing tests pass without being edited.

## Consequences

- A new page needs no styling decisions of its own beyond its content, and looks like the rest.
- A new colour pair must be measured before it is used, in both themes.
- The theme is a per-browser choice in local storage, not a profile setting, so it does not
  follow a person between devices. Moving it to the profile would be a schema change.
- One dependency is added, `@fontsource-variable/plus-jakarta-sans`, at a release older than
  two weeks (ADR 0007), and two shadcn components, `sheet` and `skeleton`.
