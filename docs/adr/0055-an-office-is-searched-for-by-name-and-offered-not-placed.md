# 0055. An office is searched for on the map by the company's name, and what is found is offered, not placed

2026-12-06. Accepted. Adds to [ADR 0020](0020-geocoding-offices-only-and-the-transit-ladder.md)
(what the geocoder is asked) and [ADR 0036](0036-an-office-is-asked-about-once-per-company-and-city.md)
(the office question).

## Context

The office question asks a person for an address and coordinates they have to look up
themselves. The page already offers a link that searches OpenStreetMap for the company's name
and city in the person's own browser, and the geocoder in place since ADR 0020 can run the
same search from the worker. It is only told public business names and cities, as it is now
told public business addresses.

A search by name is weaker evidence than an address. An address comes from the company's own
posting, or from a person; a name can belong to another business in the same city, a cafe or
a shop with the same word in it.

An office on record whose address the geocoder could not place (or a word that is no address
at all, such as "Unknown") came back as the same question, prefilled with that address, under
a line saying that one of the company's postings gave it, whatever its source.

## Decision

- **Searched for once, for an open question only.** With `GEOCODER` set, the worker's
  `geo.locate_offices` run looks for the company by name ("Example Corp, Toronto") for each
  company and city that someone's open office question is about, after the addresses it places.
  A question that something else is answering (an address waiting for the geocoder, an office
  already placed) is left out. The guest's questions are not read. At most ten searches a run,
  through the same breaker and pace as every other Nominatim request.
- **The answer is kept either way**, in the catalog table `companies_officesearch`, one row
  per company and city: the place found, or nothing. The same company and city are not asked
  about again. Deleting the row in the admin has them searched for again.
- **What counts as found**: a named place on a street (the rule of ADR 0020), whose name begins
  with the company's name without its legal suffix ("Example" or "Example Canada" for
  "Example Corp", not "Cafe Example"), and whose address names the city. The first such place
  of up to five results.
- **Offered, never placed.** The question shows the place's name and address with a link to it
  on OpenStreetMap, and fills the form with its address and coordinates. It becomes the
  company's office only when the person presses "Add the office", and is then recorded as the
  person's (`manual`), since a person confirmed it.
- **An address needs its number when there are no coordinates.** Without coordinates the
  address is all the geocoder has, so the form refuses one with no digit in it.
- **The question says where its address came from**: "an address is on record" when one is
  waiting, and that OpenStreetMap could not place it when the geocoder tried and failed.

## Consequences

- OpenStreetMap knows the offices of some companies and not others; many will still be asked
  about with nothing found. Looking an office up on the web is a separate step, proposed in
  [ADR 0056](0056-an-office-looked-up-on-the-web-is-offered-like-one-found-on-the-map.md).
- A namesake in the same city can be offered. The link to the place and the person's press of
  the button are what stand between it and a wrong office for everyone.
- Without `GEOCODER` nothing changes: no search is made and the question is as before.
- One more catalog table, created empty by its migration; nothing existing is altered.
