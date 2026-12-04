# The web client's design system

How the interface looks and how a page is put together. The aim is a calm, legible tool: one
accent colour, quiet surfaces, clear hierarchy, and nothing that moves without a reason. ADR 0052
records why it is built this way.

## Foundations

All of these are tokens in `src/index.css`. A component names a role (`bg-card`,
`text-muted-foreground`, `text-success`), never a raw colour, so the dark theme comes for free.

| Role | Use |
| --- | --- |
| `background` | The page canvas, a cool off-white (a deep ink in dark) |
| `card` | Raised surfaces: cards, list items, table containers |
| `primary` | The one accent, indigo, read as ink: primary buttons, links, the active nav item's icon, scores and evidence marks |
| `muted` / `muted-foreground` | Quiet fills and secondary text (about 5:1 on the canvas) |
| `accent` | A neutral step for hover and selected rows; it carries no hue, so the indigo keeps its meaning |
| `success`, `warning`, `info`, `destructive` | Status only, always with words beside them |
| `sidebar*` | The navigation rail |

- **Type.** Plus Jakarta Sans for headings (`font-heading`), Geist for everything else. Page
  title `text-2xl font-semibold tracking-tight`; section title `text-base font-semibold`; body
  `text-sm`; meta `text-xs text-muted-foreground`. Numbers in columns use `tabular-nums`. Only
  text of 24px and up is tracked tight: tightened at 16px, Plus Jakarta Sans closes its word
  spaces up. A label over a group ("Discover", "Your search") is sentence case,
  `text-xs font-medium text-muted-foreground`, never uppercase.
- **Space.** A 4px grid. Pages stack sections with `gap-6`; inside a card, `gap-4`; inside a
  list item, `gap-2` or `gap-3`.
- **Shape.** Radius `0.7rem` (`rounded-lg` on controls, `rounded-xl` on cards and list items).
- **Elevation.** `shadow-xs` at rest on cards and list items, `shadow-md` on hover for things you
  can drag or open, `shadow-lg` for overlays. Cards get their shadow from the theme. Sticky bars
  are solid, not frosted.
- **Motion.** Colour and shadow transitions of about 150ms. No motion that does not show cause
  and effect. Everything stops under `prefers-reduced-motion`.
- **Theme.** Light, dark, or the device's own (`src/lib/theme.ts`), switched from the sidebar.
  Check both themes when a page changes.

## The shell

`components/layout/AppShell.tsx`: a sidebar on screens 1024px and wider, and on smaller screens
a top bar whose menu opens the same sidebar as a drawer. The navigation is configured in
`components/layout/navigation.ts`, grouped as Discover, Track, You and System. A new top-level
page is added there, once.

The sign-in page shows what the app does instead of describing it: one made-up posting, ranked
and explained with the feed's own `ScoreFigure` and `Evidence`, at a placeholder company.

## Building a page

```tsx
<Page width="narrow">
  <PageHeader title="Feed" description="What this page is for." actions={<Button>…</Button>} />
  {query.isPending && <Loading />}
  {query.isError && <ErrorAlert>{query.error.message}</ErrorAlert>}
  {query.isSuccess && rows.length === 0 && (
    <EmptyState icon={RssIcon} title="Nothing yet">Why, and what to do about it.</EmptyState>
  )}
  <Section title="Waiting for you">…</Section>
</Page>
```

| Piece | Where | Use |
| --- | --- | --- |
| `Page` | `layout/Page.tsx` | Every page. `width`: `narrow` (reading, forms, one item), `default` (lists, tables), `wide` (the board) |
| `PageHeader` | `layout/Page.tsx` | The page's only `h1`, a description, actions on the right, `back` for a page under another, `meta` for badges under the title |
| `Section` | `layout/Page.tsx` | A titled card (`h2`), with optional description and actions |
| `BackLink` | `layout/Page.tsx` | A quiet link back to the parent page |
| `Loading`, `PageLoading` | `layout/States.tsx` | Waiting; keeps the words "Loading…" |
| `ErrorAlert` | `layout/States.tsx` | A failure the page shows (`role="alert"`) |
| `FormError` | `layout/States.tsx` | A failure under the form or control it belongs to |
| `Callout` | `layout/States.tsx` | Where something stands, in a tinted box: `tone` (neutral, info, success, warning, danger), `busy` for work under way, `actions` at the end |
| `EmptyState` | `layout/States.tsx` | Nothing to show: icon, title, why, and an action when there is one |
| `Tag` | `common/Tag.tsx` | A status pill coloured by meaning (`lib/tones.ts`); `StatusBadge` for stages |
| `Evidence` | `common/Evidence.tsx` | How much evidence stands behind a verdict or a bullet: a mark and its word |
| `ScoreFigure` | `common/Score.tsx` | A posting's score out of 100: the figure in ink and a bar under it |
| `SegmentedTabs` | `common/SegmentedTabs.tsx` | Views over one list; options are `tab`s named exactly by their label |
| `AuthTag` | `mail/AuthTag.tsx` | What the mail provider found about a sender: quiet text on a pass, a warning tag otherwise |
| `link` | utility in `index.css` | An inline text link (`className="link"`) |

Patterns that recur:

- **A list of things** is a `ul` with `flex flex-col gap-2` (or `gap-3`); each `li` is
  `rounded-xl border bg-card p-4 shadow-xs`. Add `transition-[box-shadow,border-color]
  hover:border-primary/30 hover:shadow-md` only when the whole item opens or drags.
- **Facts about a thing** are a `dl` in `grid grid-cols-[auto_1fr] gap-x-6 gap-y-2`, with `dt`
  in `text-muted-foreground`.
- **Tables** sit in a `rounded-xl border bg-card` box that scrolls sideways on a phone, with
  every column kept: hiding one would hide what the page can sort by.
- **Meta lines** (dates, sources, counts) are `text-xs text-muted-foreground`, separated by
  `gap-x-3`, not by punctuation.
- **Forms** stack fields with `gap-4`; a label sits above its control with `gap-1.5` (`gap-2`
  on the sign-in page); actions end the form, primary first. The generated `Textarea` grows
  with its content and ignores `rows`, so give a large one a `min-h-*`.
- **Destructive actions** use the `destructive` button variant, sit apart from the primary
  action, and confirm in a dialog when they cannot be undone.
- **Stages** are coloured by whose move it is: grey while it is still yours (discovered, saved,
  preparing), indigo while it is with the employer, green at a good end. An ending has its own
  tag beside the stage.
- **Evidence** is the client's one signature. A requirement's verdict (met, partly, missing, not
  known) and a bullet's evidence level (hands-on, led, supervised) are drawn with `Evidence`: a
  full, half, open or dashed mark beside its word, from `lib/evidence.ts`. They are never tags,
  and the mark is used for nothing else.
- **A score opens into a sum.** The feed's breakdown lists each part with a bar, its percentage
  and its points, and ends with the score under a rule, because the parts add up to it.
- **Titles are not sentences.** Page, section and empty-state titles, labels and buttons end
  without a full stop; a paragraph of more than one sentence keeps its own.
- **Colour for the exception.** What is true of nearly every row (a sender that passes its
  checks) is quiet text; only the exception gets a coloured tag.
- **Icons** are lucide, `size-4` in buttons and lines, `aria-hidden="true"` when words sit
  beside them; an icon-only button has an `aria-label`. No sparkles for "AI": an icon says what
  the thing does (ranking, reading a message).
- **Text from outside** (postings, emails) is rendered as text with `whitespace-pre-wrap`, never
  as markup (project rule 6). Long words wrap with `break-words`.

## Rules

- `components/ui/` is generated by the shadcn CLI and stays as generated. Theme it through the
  tokens, and wrap it in `components/common/` or `components/layout/` when a page needs more.
- Accessible names, roles and visible wording are part of the behaviour, and the tests query
  them. Restyling never changes them.
- Colour never carries meaning alone: a status has its word, a score has its number.
- Text contrast is at least 4.5:1 in both themes. The palette's pairs are measured; a new
  colour pair is measured before it is used.
