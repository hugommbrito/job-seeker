# 0057. An office is looked up on the company's site in one call, checked against what it cites

2026-12-06. Accepted. Takes up the proposal of
[ADR 0056](0056-an-office-looked-up-on-the-web-is-offered-like-one-found-on-the-map.md), with
the changes below, on the owner's go-ahead. Adds to [ADR 0008](0008-model-gateway-calls-and-keys.md)
("no tools") and to how project rule 6 is read for this one task.

## Context

ADR 0056 proposed one call with web search and a schema-bound answer, its quoted words checked
against the text the response cites. Anthropic's documentation, read after it was written,
leaves that combination open: structured output (`output_config.format`) is refused beside
citations, and web search always returns citations. Whether the two together are accepted, and
whether the citations survive, is not said.

The citations are what make the check possible. Each carries the page's address and up to 150
characters of the page's own text, returned by the API, not written by the model.

The gateway has not yet been shown to pass the tool through. `llm_spike` reports it, and the
deployment has not run it since the check was added.

## Decision

- **One call, no JSON.** The task `office-finder` sends the company's name, its site and the
  city as JSON data, with one tool: `web_search` (`web_search_20260209`), `max_uses` 3,
  `allowed_domains` the company's site. It asks for no structured output. The model answers
  with one line, `ADDRESS: <as the page writes it>` or `NOT FOUND`. The gateway turns the
  response into `SearchAnswer`: the model's text, every passage cited (address, title, words)
  and every result found, all as the API returned them. That is what the call stores.
- **Code decides (rule 4).** The address is kept only when a passage cited from a page on the
  company's domain (or a subdomain of it) contains the address word for word, the address has a
  number, and the address or that passage names the city. Otherwise the lookup has found
  "nothing that could be checked", and the pages of the site that the search found are listed
  for the person to read.
- **Rule 6, read for this task.** The input carries no posting or email text. The pages are
  untrusted: the model is told so, the one tool is the server-side search held to one site, and
  nothing the model writes is used unless the page's own words, as the API returns them, show
  it. The page shows the address, the words and the titles as text, and links only to pages of
  the company's site.
- **On request, paid by the person.** A button on an office question, "Look it up on <site>",
  shown when the company has a site, the map found nothing (ADR 0055), and no lookup has been
  made or is under way. The worker makes the call (`geo.look_up_office`) for the person who
  asked: it counts in their daily calls, is listed on their AI usage page, and each search is
  priced at $0.01 on top of the tokens.
- **Kept for everyone, once.** The lookup is a catalog row (`companies_officelookup`), one per
  company and city. A lookup that did not run (no gateway, the day's calls used, an error) can
  be asked for again, and so can one still marked as under way after ten minutes. Deleting the
  row in the admin allows a new one.
- **Offered, never placed.** A checked address is placed by the geocoder when one is switched
  on, and fills the form with its coordinates; the person still presses "Add the office".
- **A trial carries the same search.** A trial of such a call on another model (ADR 0050)
  sends the tool too: without it, the model could only make citations up.

## Consequences

- The first model call with a tool. The gateway module says so, and every other call still
  carries none.
- Until `llm_spike`'s "web search with citations" line passes on the server, a lookup may fail
  at the gateway. It then ends as not evaluated, says why, and drops nothing (rule 8). If the
  gateway's Anthropic endpoint does not pass the tool through, LiteLLM's pass-through route is
  the way out, as ADR 0008 describes.
- A page that writes the address across a line break, or in a passage longer than the 150
  characters a citation carries, will not be matched, and the person gets the page to read.
- Each lookup costs a few cents: the searches, and the result pages they add to the input.
