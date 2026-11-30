# 0029. How a CV becomes a PDF, and what every PDF is checked for

2026-11-30. Accepted. Builds the PDF part of Phase 3 in the implementation plan, section 7
("HTML/CSS template, single column, bundled fonts, PDF through WeasyPrint"), and the
renderer's limits in section 3.5.

## Context

The plan names the renderer and the checks: at most two pages, with bullets dropped in a fixed
priority order on overflow; the Canadian format; and a text layer that matches the rendered
content after whitespace normalisation. It leaves open where the fonts come from, what "fixed
order" is, how the text layer is compared, and where any of this can be tested, since WeasyPrint
needs Pango and the development machines do not have it.

## Decision

- **WeasyPrint 70, imported only when a PDF is made.** It loads Pango on import, so the api and
  the test suite run without it and only the worker renders. Its new dependencies were locked at
  releases at least two weeks old (fonttools 4.68.0 and Pyphen 0.18.1, not the newer ones).
- **Fonts are the image's own.** The runtime stage installs Debian's `fonts-crosextra-carlito`
  (metric-compatible with Calibri, a usual CV face) and `fonts-dejavu-core` for any character
  Carlito lacks, with Pango and HarfBuzz. No font file is kept in the repository. CI installs the
  same packages, and a test compares the two lists.
- **The renderer fetches nothing.** The template's styles are inline and its fonts come from the
  system, so its URL fetcher refuses every URL and a request for one stops the rendering. This is
  stricter than the plan's "restricted to bundled fonts and styles".
- **The template keeps the text layer honest.** One column, no floats, no generated content, no
  `text-transform` or `letter-spacing`, ligatures off, no automatic hyphenation, no image. A
  test reads the template for each of these.
- **Two pages, by dropping in a fixed order.** Each bullet carries a priority when the lines are
  chosen; on overflow the highest number goes first, and among equals the one lower on the page.
  The fewest bullets that make it fit are found by halving. A role whose bullets are all dropped
  keeps its heading. The bullets dropped are named in the result. If dropping every bullet is
  still not enough, nothing is dropped and the PDF is reported as too long.
- **The checks read the finished file**, with pypdf, which had no part in making it: the page
  count, the fonts embedded, any image, and the text. The expected text is the HTML's visible
  text, block by block; both sides are compared after Unicode normalisation (NFKC), with runs of
  whitespace made one space and a space before punctuation removed. A difference is reported
  with the place it starts. A PDF that fails any check, or that was set in a font other than
  Carlito, is not one to send.
- **The Canadian format is a check on free text.** The CV document has no field for a photo, a
  birth date, an age or a marital status. The header and the summary, which a person types, are
  searched for those, and for a social insurance number, in English and French. Bullets are not:
  they come from the reviewed bank.
- **The image proves itself.** `manage.py check_cv_pdf` lays out a made-up CV that is too long,
  in English and French, and runs every check. It needs no database and calls nothing outside,
  so it runs in the worker after a deploy and locally as `make pdf-check`. The tests that need
  the real renderer are skipped where Pango is missing and run in CI.

## Consequences

- The image carries about 21 MB more of system packages, plus WeasyPrint's Python packages.
- The page is US Letter, which is what Canadian employers print on.
- A CV is only as long as Carlito's metrics make it. A different font package version could move
  a line; every build counts its own pages, so that changes what is dropped, not what is checked.
- Developers without Pango cannot see a CV locally except through the image.
