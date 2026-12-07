# 0056. An office looked up on the web is offered like one found on the map

2026-12-06. Proposed. Not built. Would add to [ADR 0008](0008-model-gateway-calls-and-keys.md)
("no tools") and [ADR 0055](0055-an-office-is-searched-for-by-name-and-offered-not-placed.md),
and answers the step that [ADR 0036](0036-an-office-is-asked-about-once-per-company-and-city.md)
left for its own decision. It waits on the gateway check below and on the owner's decision.
Taken up, with one call that asks for no JSON in place of a schema-bound answer, by
[ADR 0057](0057-an-office-is-looked-up-on-the-companys-site-in-one-call-checked-against-what-it-cites.md).

## Context

After ADR 0055, an office question with nothing found on the map is answered by hand: a person
looks for the address on the company's own site.

A model asked without a tool answers from what it remembers: a plausible address, possibly
years old, with nothing to check it against. That is not good enough for a row that every
person's score is measured to.

Anthropic's web search is a server-side tool: the search runs on Anthropic's side, and the
response carries the results and the citations, each with the page's address and the text it
cites. The tool can reach nothing in the app.

Project rule 6 says that model calls over posting and email text have no tools. This call would
carry no posting text, only the company's name, its site and a city from the catalog. But a
company's name and site can come from outside (a job board's employer name, ADR 0047), and the
pages a search reads are untrusted, so the answer has to be held to what code can check.

Four things are not known yet:

- whether LiteLLM passes the server tool and its result blocks through (the spike of ADR 0014
  checked structured output, caching and thinking only);
- whether a search and a schema-bound answer work in one call;
- whether citations come back beside such an answer;
- what a lookup costs: searches are billed per search, on top of the tokens.

## Proposed decision

- **On request only.** A button on the question, "Look it up on the web", shown when the map
  found nothing and the company has a site. It never runs by itself: each lookup is one
  person's request, counted in their daily calls (ADR 0044) and listed on their AI usage page
  (ADR 0048).
- **One call, one tool.** A task of its own (`office-finder`), with its alias and effort set in
  the app like the others (ADR 0050). The only tool is `web_search` (`web_search_20260209`),
  with `max_uses` 3 and `allowed_domains` set to the company's site. The answer is bound to a
  schema: an address, the city, the page it was found on and the words on that page, or "not
  found". The company's name, site and city go into the prompt as data.
- **Code decides (rule 4).** The answer is kept only when the page is on the company's domain,
  the address has a number and names the city, and the quoted words appear in the text the
  response cites from that page: text the API returns, not text the model wrote. Anything else
  is "not found", and the question says so.
- **No coordinates from the model.** A kept address is recorded for the geocoder like an
  address a posting quotes (ADR 0036). If the geocoder cannot place it, the person is asked as
  now, with the address and its page filled in.
- **Offered, never placed** (ADR 0055): filled into the form with a link to the page it came
  from, and added only when the person presses "Add the office".
- **A failure drops nothing (rule 8).** No key, an error, a refusal or a cut-off answer leaves
  the question as it was.
- **The gateway is checked first.** `manage.py llm_spike` now tries a search with a schema-bound
  answer and reports it as "web search with structured output (not gating)". Nothing here is
  built until that line passes on the server. If the gateway drops the tool or the citations,
  or the two do not work in one call, this record is revised first.

## Consequences

- It would be the app's first model call with a tool. ADR 0008's "no tools" would become "no
  tools, except the server-side web search of this one task", and rule 6 would be read as
  above for it.
- Each lookup costs searches as well as tokens. On request only, the cost follows how often a
  person asks.
- A company without a site gets no lookup: without a domain to hold the page to, a job board's
  or an aggregator's copy could be the source.
- A company's site may not list every office, so some questions will still be answered by hand.
