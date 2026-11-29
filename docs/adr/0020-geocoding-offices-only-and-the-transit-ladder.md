# 0020. Only offices are geocoded, and an office's transit is the best rung of the ladder

2026-11-29. Accepted, taken without the owner's answer and reversible. Settles the geocoding
source that [ADR 0009](0009-first-run-wizard-scope.md) deferred to Phase 2, and one detail of
the implementation plan, section 5.5.

## Context

Section 5.5 sets a home "either by dropping a map pin or by geocoding an address once", and
resolves an office from an address "then geocoded". Decision 25 chose an offline commute so
that the home location never leaves the server. A geocoder is a third party that is told the
address it is asked about.

Section 5.5 also describes `officeTransit` as "a ladder in profile data, first match wins ...
with linear decay inside the tier".

## Decision

- **Offices are geocoded; homes are not.** An office is a public business address. It is sent
  to OpenStreetMap's Nominatim, from the worker, when `GEOCODER=nominatim` is set, and to
  nobody otherwise. A home is set on a map served by this app, typed as coordinates, or taken
  from the browser's own geolocation. No address of a person is sent anywhere. This narrows the
  plan's "geocoding an address once" for the home to nothing.
- **Nominatim on its own terms**: one request every two seconds, paced and paused through the
  same breaker as every source; a User-Agent that names the app; each address asked about once
  and the answer stored on the office with its source.
- **A city is not an answer.** A result is kept only when it has a house number or is a
  building or business. A geocoder that does not know an address answers with the middle of its
  city, and an office placed there makes every posting in the city look equally close: the
  office is marked `not_found` for a person to place.
- **An office is used only when it is known to be the right one**: the company's one located
  office in a city the posting names. Another city, or two offices in one city, is unknown.
  Unknown gets the profile's neutral credit and, from the ranking slice on, a place in the
  review queue.
- **The best rung, not the first.** `officeTransit` is the highest value any tier of the
  ladder gives. Under "first match wins", an office at the far edge of a subway station's range
  scored almost nothing even with a streetcar stop at its door, because the subway tier matched
  first and had decayed. Taking the best keeps both things the plan asks `verify` to prove: a
  closer stop never scores lower, and at the same distance subway, streetcar and bus rank in
  that order.
- **The transit seed covers all four modes** over Greater Toronto, and is refused whole when a
  rapid-transit line or most of a mode is missing from the answer.

## Consequences

- Without a geocoder every office is placed by hand, in the admin or in the catalog file.
- A person who wants their home found from an address has to look the coordinates up
  themselves, or use the map.
- The floors the transit seed is checked against are estimates of Toronto's network. They were
  not tried against a real answer from here; the runbook says what to look at if a sound seed
  is refused.
- OpenStreetMap's data is used under the Open Database License and credited in the README.
