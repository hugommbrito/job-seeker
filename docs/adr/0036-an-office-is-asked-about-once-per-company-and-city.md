# 0036. An office is asked about once per company and city, after what is known is used

2026-12-01. Accepted. Adds to [ADR 0020](0020-geocoding-offices-only-and-the-transit-ladder.md)
("unknown gets ... a place in the review queue").

## Context

Judging records an `office_unknown` review for each posting whose office could not be told.
The queue showed one form per review, so a company with five postings in one city asked five
times for the same address, and answering one form closed only that one: the other four stayed
open, because nothing judges a posting again to notice that the office is now known. An address
that one of the company's postings quotes, checked word for word by the extraction, was shown
as the review's detail and then asked for again.

## Decision

- **One question per company and city.** The queue groups open office reviews by the posting's
  company and the city its places name (the part before the first comma), and lists every
  posting that waits on the answer. The rows stay one per posting; only the question is shared.
- **One answer settles them all.** Adding the office closes every open office review of that
  company whose postings name the city given; skipping closes the whole question.
- **A question something else answered is not asked.** The queue hides a review once the
  company has its one located office in the posting's city (the owner placed it, another
  person answered), or has an office there that is waiting for the geocoder, when one is on.
- **A quoted address is used first.** When a posting's reading quotes an address that names a
  city the posting names, and the company has no office in that city, judging records it as
  the office, without coordinates, for the geocoder to place. An address in another city (a
  head office) is not taken. With no geocoder, the question comes with the address filled in
  and only the coordinates missing, and the answer completes that office instead of adding a
  second one in the city.

## Consequences

- Without `GEOCODER=nominatim`, a quoted address still needs a person to give its coordinates.
  The queue offers an OpenStreetMap search link, opened in the person's own browser.
- A posting that quotes a wrong address makes a wrong office for everyone until the owner
  corrects it in the admin; the geocoder's rule that a city is not an answer still applies.
- Looking an office up on the web with a model is not done here. It would be the first model
  call that carries a tool, which project rule 6 and ADR 0008 exclude, and it needs the gateway
  to forward the web search tool. It is left for its own decision.
