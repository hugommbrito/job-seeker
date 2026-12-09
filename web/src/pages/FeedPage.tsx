import {
  ArrowUpRightIcon,
  BanIcon,
  BookmarkPlusIcon,
  CheckIcon,
  ChevronDownIcon,
  CircleHelpIcon,
  EyeIcon,
  EyeOffIcon,
  HourglassIcon,
  InfoIcon,
  ListFilterIcon,
  ListOrderedIcon,
  type LucideIcon,
  MapPinIcon,
  TriangleAlertIcon,
  Undo2Icon,
} from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import {
  type Feed,
  type FeedItem,
  type FeedView,
  type Lookup,
  type Review,
  useAddOffice,
  useDismissReview,
  useFeed,
  useFeedItem,
  useHiddenCompanies,
  useHideCompany,
  useLookUpOffice,
  usePutBack,
  useReviews,
  useSaveToBoard,
  useSetAside,
  useShowCompanyAgain,
} from "@/api/feed";
import { useCanWrite } from "@/auth/user";
import { Evidence } from "@/components/common/Evidence";
import { ScoreFigure } from "@/components/common/Score";
import { SegmentedTabs } from "@/components/common/SegmentedTabs";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { Callout, EmptyState, ErrorAlert, FormError, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatInstant } from "@/lib/dates";
import { VERDICT_FILLS } from "@/lib/evidence";
import {
  DISMISS_REASONS,
  eliminationText,
  FLAG_LABELS,
  notEvaluatedText,
  reviewText,
  salaryText,
  VERDICT_LABELS,
  webAddress,
  whereText,
} from "@/lib/feed";
import { COMMUTE, COMPONENT_LABELS, DIFFERENT_ROLE, LEANS } from "@/lib/ranking";
import { cn } from "@/lib/utils";

// The empty text is split into a title and what follows it, so the empty state reads as a
// heading with its reason; the words are the same.
const VIEWS: { view: FeedView; label: string; empty: string; hint?: string; icon: LucideIcon }[] = [
  {
    view: "ranked",
    label: "Ranked",
    empty: "Nothing has been judged yet",
    hint: "Postings are ranked a few times a day.",
    icon: ListOrderedIcon,
  },
  { view: "waiting", label: "Not judged yet", empty: "Nothing is waiting to be judged", icon: HourglassIcon },
  { view: "ruled_out", label: "Ruled out", empty: "Your filters have ruled nothing out", icon: ListFilterIcon },
];

const SUBHEAD = "font-heading text-sm font-semibold";

/** Where the posting was found, said the way the source's terms ask. */
function Source({ item }: { item: FeedItem }) {
  if (item.posting.source !== "adzuna") return null;
  return (
    <span>
      Found by{" "}
      <a className="link" href="https://www.adzuna.ca" target="_blank" rel="noopener noreferrer">
        Adzuna
      </a>
    </span>
  );
}

/** What a component's value column says when it had none. */
function noValueText(item: FeedItem, name: string): string {
  // Left out on purpose: a level in another kind of work says nothing of fit (ADR 0067).
  if (name === "seniorityFit" && item.role === "different") return "not counted";
  return "nothing to go on";
}

/** The points each component gave the score, laid out like a sum: they add up to it. */
function Breakdown({ item }: { item: FeedItem }) {
  // A focus left at normal, or a commute for a remote job, is no part of the score: "nothing
  // to go on" would read as missing data.
  const remote = item.posting.workplace_type === "remote";
  // What the kind of work took off: a line of its own, not a component, so the sum still holds.
  const roleCut = item.breakdown[DIFFERENT_ROLE];
  const kept =
    roleCut !== undefined && item.score !== null && item.score - roleCut > 0
      ? Math.round((item.score / (item.score - roleCut)) * 100)
      : null;
  const parts = Object.entries(item.components)
    .filter(([name, value]) => value !== null || !(LEANS.has(name) || (remote && COMMUTE.has(name))))
    .sort(
    ([a], [b]) => (item.breakdown[b] ?? -1) - (item.breakdown[a] ?? -1),
  );
  return (
    <div className="flex flex-col">
      <table className="w-full text-left">
        <caption className={cn(SUBHEAD, "pb-2 text-left")}>Where the score comes from</caption>
        <tbody>
          {parts.map(([name, value]) => (
            <tr key={name} className="border-t">
              {/* The label takes the spare width, so each bar sits beside its own figures. */}
              <th scope="row" className="w-full py-2 pr-3 font-normal">
                {COMPONENT_LABELS[name] ?? name}
              </th>
              {/* How much of this part the posting earned, drawn; the figure beside it says it. */}
              <td aria-hidden="true" className="hidden py-2 pr-3 sm:table-cell">
                {value !== null && (
                  <span className="block h-1 w-24 overflow-hidden rounded-full bg-muted">
                    <span
                      className="block h-full rounded-full bg-primary"
                      style={{ width: `${Math.min(100, Math.max(0, value * 100))}%` }}
                    />
                  </span>
                )}
              </td>
              <td className="py-2 pr-3 text-right whitespace-nowrap text-muted-foreground tabular-nums">
                {value === null ? noValueText(item, name) : `${Math.round(value * 100)}%`}
              </td>
              <td className="w-20 py-2 text-right font-medium whitespace-nowrap tabular-nums">
                {value === null ? "—" : `${(item.breakdown[name] ?? 0).toFixed(1)} pts`}
              </td>
            </tr>
          ))}
          {roleCut !== undefined && (
            <tr className="border-t">
              <th scope="row" className="w-full py-2 pr-3 font-normal">
                Another kind of work than your track
              </th>
              <td aria-hidden="true" className="hidden py-2 pr-3 sm:table-cell" />
              <td className="py-2 pr-3 text-right whitespace-nowrap text-muted-foreground tabular-nums">
                {kept === null ? "" : `${kept}% kept`}
              </td>
              <td className="w-20 py-2 text-right font-medium whitespace-nowrap tabular-nums">
                {`${roleCut.toFixed(1)} pts`}
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {/* The sum, under a rule, the way a column of figures is added up on paper. */}
      {item.score !== null && (
        <p className="flex items-baseline justify-between border-t border-foreground/25 pt-2 font-medium">
          <span>Score</span>
          <span className="text-primary tabular-nums">{item.score.toFixed(1)} pts</span>
        </p>
      )}
      {item.role === "different" && item.role_quote && (
        // The posting's own words: text, never markup.
        <p className="pt-3 text-muted-foreground">
          Judged another kind of work than your track, on its words: “{item.role_quote}”.
        </p>
      )}
    </div>
  );
}

function Requirements({ item }: { item: FeedItem }) {
  if (item.requirements.length === 0) return null;
  return (
    <div className="flex flex-col gap-2.5">
      <h3 className={SUBHEAD}>What it asks, and where you stand</h3>
      <ul className="flex flex-col gap-2.5">
        {item.requirements.map((requirement) => (
          <li key={requirement.id} className="grid grid-cols-[5.5rem_minmax(0,1fr)] items-start gap-x-3">
            <Evidence fill={VERDICT_FILLS[requirement.verdict] ?? "unknown"} className="mt-0.5">
              {VERDICT_LABELS[requirement.verdict] ?? requirement.verdict}
            </Evidence>
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="flex flex-wrap items-baseline gap-x-2">
                {/* The posting's own words: text, never markup. */}
                <span className="break-words">{requirement.quote}</span>
                {requirement.importance === "nice" && (
                  <span className="text-xs text-muted-foreground">nice to have</span>
                )}
              </span>
              {requirement.flags.map((flag) => (
                <span key={flag} className="text-xs text-muted-foreground">
                  {FLAG_LABELS[flag] ?? flag}
                </span>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Everything behind one posting's place, asked for only when the person opens it. */
function Explanation({ item }: { item: FeedItem }) {
  const detail = useFeedItem(item.id, true);
  return (
    <div className="flex flex-col gap-5 border-t pt-4">
      {item.stage === "judged" && <Breakdown item={item} />}
      <Requirements item={item} />
      {item.risks.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className={SUBHEAD}>Worth knowing</h3>
          <ul className="flex flex-col gap-1.5">
            {item.risks.map((risk) => (
              <li key={risk} className="flex items-start gap-2">
                <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
                <span className="min-w-0 break-words">{risk}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {item.reviews.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className={SUBHEAD}>What the filters could not check</h3>
          <ul className="flex flex-col gap-1.5 text-muted-foreground">
            {item.reviews.map((review) => (
              <li key={`${review.field}-${review.reason}`} className="flex items-start gap-2">
                <CircleHelpIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0 break-words">{reviewText(review)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-col gap-2">
        <h3 className={SUBHEAD}>
          {item.posting.is_snippet ? "The posting's first lines" : "The posting"}
        </h3>
        {detail.isError && <FormError>{detail.error.message}</FormError>}
        {/* Text from outside: shown as text, with its line breaks. */}
        <p className="max-h-96 overflow-y-auto rounded-lg border bg-muted/40 p-3 leading-relaxed break-words whitespace-pre-wrap text-muted-foreground empty:hidden dark:bg-muted/25">
          {detail.data?.description_text ?? (detail.isPending ? "Loading…" : "")}
        </p>
      </div>
    </div>
  );
}

/** "Not for me", with a reason picked in one more tap. The reason is asked for, not required. */
function SetAside({ item, setAside }: { item: FeedItem; setAside: ReturnType<typeof useSetAside> }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          size="sm"
          variant="outline"
          aria-label={`Not for me: ${item.posting.title}`}
          disabled={setAside.isPending}
        >
          <EyeOffIcon aria-hidden="true" />
          Not for me
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="min-w-56">
        <DropdownMenuLabel>Why not?</DropdownMenuLabel>
        {DISMISS_REASONS.map(([reason, label]) => (
          <DropdownMenuItem key={reason} onSelect={() => setAside.mutate({ id: item.id, reason })}>
            {label}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => setAside.mutate({ id: item.id, reason: "" })}>
          Skip the reason
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function Actions({ item }: { item: FeedItem }) {
  const save = useSaveToBoard();
  const setAside = useSetAside();
  const putBack = usePutBack();
  const hide = useHideCompany();
  const { title, company_name: company } = item.posting;
  const error = save.error ?? setAside.error ?? putBack.error ?? hide.error;

  // Its buttons join the row of the item's footer, so on a phone the toggle beside them can
  // share their last line instead of taking one of its own.
  return (
    <div className="contents">
      {item.dismissed_at !== null ? (
        <Button
          size="sm"
          variant="outline"
          aria-label={`Put back: ${title}`}
          disabled={putBack.isPending}
          onClick={() => putBack.mutate(item.id)}
        >
          <Undo2Icon aria-hidden="true" />
          Put back
        </Button>
      ) : item.application_id === null ? (
        <Button size="sm" disabled={save.isPending} onClick={() => save.mutate(item.id)}>
          <BookmarkPlusIcon aria-hidden="true" />
          Save to board
        </Button>
      ) : (
        <Button asChild size="sm" variant="secondary">
          <Link to={`/applications/${item.application_id}`}>
            <CheckIcon aria-hidden="true" />
            On your board
          </Link>
        </Button>
      )}
      {!item.eliminated && item.application_id === null && <SetAside item={item} setAside={setAside} />}
      {company && !item.eliminated && (
        <Button
          size="sm"
          variant="ghost"
          className="text-muted-foreground"
          aria-label={`Hide ${company}`}
          disabled={hide.isPending}
          onClick={() => hide.mutate(item.id)}
        >
          Hide this company
        </Button>
      )}
      {error && <FormError className="w-full">{error.message}</FormError>}
    </div>
  );
}

function Item({ item, perDay }: { item: FeedItem; perDay?: number | null }) {
  const canWrite = useCanWrite();
  const [open, setOpen] = useState(false);
  const { posting } = item;
  const address = webAddress(posting.url);
  const closeness =
    item.stage !== "judged" && item.similarity !== null ? `Closeness ${item.similarity.toFixed(2)}` : "";
  const facts = [salaryText(posting), item.track ? `Track: ${item.track}` : "", closeness].filter(Boolean);

  return (
    <li className="flex flex-col gap-3 rounded-xl border bg-card p-4 text-sm shadow-xs">
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <h2 className="text-[0.9375rem] leading-snug font-medium break-words">
            {address ? (
              <a
                className="group/title rounded-sm underline-offset-4 outline-none hover:text-primary hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                href={address}
                target="_blank"
                rel="noopener noreferrer"
              >
                {posting.title}
                <ArrowUpRightIcon
                  className="ml-0.5 inline size-3.5 align-[-0.1em] text-muted-foreground transition-colors group-hover/title:text-primary"
                  aria-hidden="true"
                />
              </a>
            ) : (
              posting.title
            )}
          </h2>
          <span className="break-words text-muted-foreground">{whereText(posting)}</span>
          <span className="flex flex-wrap gap-x-3 gap-y-0.5 pt-0.5 text-xs text-muted-foreground tabular-nums">
            {facts.map((fact) => (
              <span key={fact}>{fact}</span>
            ))}
            <span>First seen {formatInstant(posting.first_seen_at)}</span>
            <Source item={item} />
          </span>
        </div>
        {item.score !== null && <ScoreFigure score={item.score} />}
      </div>

      {item.eliminated && (
        <ul className="flex flex-col gap-1.5 rounded-lg bg-muted/60 px-3 py-2.5 dark:bg-muted/40">
          {item.eliminations.map((elimination) => (
            <li key={JSON.stringify(elimination)} className="flex items-start gap-2">
              <BanIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span className="min-w-0 break-words">{eliminationText(elimination)}</span>
            </li>
          ))}
        </ul>
      )}
      {!item.eliminated && item.stage !== "judged" && (
        <p className="flex items-start gap-2 text-muted-foreground">
          <HourglassIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0">
            {notEvaluatedText(item.not_evaluated, item.queue_position, perDay)}
          </span>
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {canWrite && <Actions item={item} />}
        <Button
          size="sm"
          variant="ghost"
          className="ml-auto text-primary hover:bg-accent hover:text-primary aria-expanded:bg-transparent aria-expanded:text-primary aria-expanded:hover:bg-accent"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? "Hide the details" : "Why it is here"}
          <ChevronDownIcon
            className={cn("transition-transform duration-150", open && "rotate-180")}
            aria-hidden="true"
          />
        </Button>
      </div>
      {open && <Explanation item={item} />}
    </li>
  );
}

/** What the "not judged yet" list is: a line, its pace, and what is not in it. */
function QueueSummary({ feed }: { feed: Feed }) {
  const pace =
    feed.per_day === null
      ? "Nothing is judged until your ranking settings are fixed in Settings."
      : `${feed.per_day} are judged a day (Settings → Ranking).`;
  return (
    <Callout icon={InfoIcon}>
      <p>
        {feed.queued} in line to be judged, closest to your tracks first. {pace} Closeness compares
        what a posting is about with each of your tracks, from 0 to 1; only the order it gives
        counts.
      </p>
      {feed.snippets > 0 && (
        <p>
          {feed.snippets} came from a saved search with only their first lines. They are not in
          line: the app looks for each company's own board and follows it for you when the same
          job is there (Companies), and the job is then judged from the board. One whose board
          is not found is judged once its whole text is added from “Add posting”.
        </p>
      )}
      {feed.items.length < feed.waiting && <p>The first {feed.items.length} are listed.</p>}
    </Callout>
  );
}

/** The postings a question settles, in words: "A, B and 3 more". */
function postingTitles(review: Review): string {
  const titles = review.postings.map((posting) => posting.title);
  if (titles.length <= 3) return titles.join(", ").replace(/, ([^,]*)$/, " and $1");
  return `${titles.slice(0, 2).join(", ")} and ${titles.length - 2} more`;
}

/** Why a lookup on a company's site did not finish, in words. */
const LOOKUP_NOT_EVALUATED: Record<string, string> = {
  over_budget: "your model calls for today are used up",
  unavailable: "no model gateway is configured",
  paused: "the lookup is paused in the AI settings",
  error: "the call to the model failed",
};

/** What a lookup on the company's own site found, or why it found nothing. Its words come from
 * the web: shown as text, and linked only to pages of the company's own site. */
function LookupNote({ lookup, city }: { lookup: Lookup; city: string }) {
  const site = lookup.domain;
  if (lookup.status === "looking") {
    return (
      <p className="text-muted-foreground" role="status">
        Looking for the office on {site}…
      </p>
    );
  }
  if (lookup.status === "found") {
    return (
      <p className="text-muted-foreground">
        {site} gives “{lookup.address}”, filled in below. Its{" "}
        <a className="link" href={lookup.page} target="_blank" rel="noreferrer noopener">
          page
        </a>{" "}
        reads: “{lookup.quote}”. Check it before you add it.
      </p>
    );
  }
  if (lookup.status === "nothing_found") {
    return (
      <div className="flex flex-col gap-1 text-muted-foreground">
        <p>
          Nothing on {site} gave an address{city ? ` in ${city}` : ""} that could be checked
          word for word.
          {lookup.pages.length > 0 && " Pages it found:"}
        </p>
        {lookup.pages.length > 0 && (
          <ul className="flex flex-col gap-0.5">
            {lookup.pages.map((page) => (
              <li key={page.url}>
                <a className="link break-all" href={page.url} target="_blank" rel="noreferrer noopener">
                  {page.title || page.url}
                </a>
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  }
  const reason = LOOKUP_NOT_EVALUATED[lookup.outcome] ?? lookup.outcome.replaceAll("_", " ");
  return (
    <p className="text-muted-foreground">
      The lookup on {site} did not finish{reason ? `: ${reason}` : ""}. You can try again.
    </p>
  );
}

/** One thing only the person can settle: where a company's office is in one city. Asked once
 * for every posting that waits on it, with whatever is already known filled in. A place the
 * map found under the company's name, or an address the company's own site gives, fills the
 * form too, but is only added once the person has checked it and pressed the button. */
function ReviewRow({ review }: { review: Review }) {
  const canWrite = useCanWrite();
  const addOffice = useAddOffice();
  const dismiss = useDismissReview();
  const lookUp = useLookUpOffice();
  const found = review.suggestion;
  const onSite = review.lookup?.status === "found" ? review.lookup : null;
  const coordinate = (value: number | null | undefined) => (value == null ? "" : String(value));
  const [address, setAddress] = useState(
    found ? found.address : onSite ? onSite.address : review.address,
  );
  const [city, setCity] = useState(review.city);
  const [latitude, setLatitude] = useState(
    coordinate(found ? found.latitude : onSite?.latitude),
  );
  const [longitude, setLongitude] = useState(
    coordinate(found ? found.longitude : onSite?.longitude),
  );
  const company = review.posting.company_name;
  const error = addOffice.error ?? dismiss.error ?? lookUp.error;
  const lookup = `https://www.openstreetmap.org/search?query=${encodeURIComponent(
    [company, review.address || review.city].filter(Boolean).join(" "),
  )}`;

  function submit(event: FormEvent) {
    event.preventDefault();
    addOffice.mutate({
      id: review.id,
      office: {
        address,
        city,
        latitude: latitude.trim() || null,
        longitude: longitude.trim() || null,
      },
    });
  }

  const field = `review-${review.id}`;
  return (
    <li className="flex flex-col gap-4 py-5 text-sm first:pt-0 last:pb-0">
      <div className="flex items-start gap-3">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
          <MapPinIcon className="size-4" aria-hidden="true" />
        </span>
        <div className="flex min-w-0 flex-col gap-1 pt-1">
          <p className="leading-relaxed">
            Where is the office of <span className="font-medium">{company || "this company"}</span>
            {review.city && ` in ${review.city}`}?{" "}
            <span className="text-muted-foreground">
              {review.postings.length > 1
                ? `${review.postings.length} postings wait on it: ${postingTitles(review)}.`
                : `${review.posting.title}${review.detail ? ` names ${review.detail}` : ""}.`}{" "}
              Without it the commute is not scored.
            </span>
          </p>
          {found ? (
            <p className="text-muted-foreground">
              OpenStreetMap has a place called “{found.name}” at {found.address}, filled in below.
              Another business can have the same name, so{" "}
              {found.link ? (
                <a className="link" href={found.link} target="_blank" rel="noreferrer noopener">
                  check it on the map
                </a>
              ) : (
                "check it on the map"
              )}{" "}
              before you add it.
            </p>
          ) : onSite ? null : review.address_not_found ? (
            <p className="text-muted-foreground">
              OpenStreetMap could not place the address on record. Correct it, or give the
              coordinates.
            </p>
          ) : (
            review.address && (
              <p className="text-muted-foreground">
                An address is on record; only the coordinates are missing.
              </p>
            )
          )}
          {!found && review.lookup && <LookupNote lookup={review.lookup} city={review.city} />}
          {canWrite && review.look_up_on && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={lookUp.isPending}
                onClick={() => lookUp.mutate(review.id)}
              >
                Look it up on {review.look_up_on}
              </Button>
              <span className="text-xs text-muted-foreground">
                One model call with a web search of that site, a few cents, counted in your daily
                calls. What it finds is kept for everyone.
              </span>
            </div>
          )}
        </div>
      </div>
      {canWrite && (
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2 sm:pl-11">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${field}-address`}>Street address</Label>
            <Input
              id={`${field}-address`}
              required
              minLength={5}
              maxLength={300}
              value={address}
              onChange={(event) => setAddress(event.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${field}-city`}>City</Label>
            <Input
              id={`${field}-city`}
              required
              maxLength={100}
              value={city}
              onChange={(event) => setCity(event.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${field}-latitude`}>Latitude, if you know it</Label>
            <Input
              id={`${field}-latitude`}
              inputMode="decimal"
              className="tabular-nums"
              value={latitude}
              onChange={(event) => setLatitude(event.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${field}-longitude`}>Longitude</Label>
            <Input
              id={`${field}-longitude`}
              inputMode="decimal"
              className="tabular-nums"
              value={longitude}
              onChange={(event) => setLongitude(event.target.value)}
            />
          </div>
          <p className="text-xs leading-relaxed text-muted-foreground sm:col-span-2">
            The office is added for everyone here. Without coordinates, give the street address
            with its number: it is used once it has been placed on the map.{" "}
            <a className="link" href={lookup} target="_blank" rel="noreferrer noopener">
              Look it up on OpenStreetMap
            </a>
            .
          </p>
          {error && <FormError className="sm:col-span-2">{error.message}</FormError>}
          <div className="flex flex-wrap gap-2 sm:col-span-2">
            <Button type="submit" size="sm" variant="outline" disabled={addOffice.isPending}>
              Add the office
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="text-muted-foreground"
              aria-label={`Skip the office of ${company || review.posting.title}`}
              disabled={dismiss.isPending}
              onClick={() => dismiss.mutate(review.id)}
            >
              Skip
            </Button>
          </div>
        </form>
      )}
    </li>
  );
}

function NeedsYou() {
  const reviews = useReviews();
  if (!reviews.data || reviews.data.length === 0) return null;
  return (
    <Section title="Waiting for you">
      <ul className="flex flex-col divide-y">
        {reviews.data.map((review) => (
          // A lookup that finishes fills the form in again, from what it found.
          <ReviewRow key={`${review.id}-${review.lookup?.status ?? ""}`} review={review} />
        ))}
      </ul>
    </Section>
  );
}

function Hidden() {
  const canWrite = useCanWrite();
  const hidden = useHiddenCompanies();
  const showAgain = useShowCompanyAgain();
  if (!hidden.data || hidden.data.length === 0) return null;
  return (
    <Section
      title="Companies you hid"
      description="A company shown again has its postings back at once, with the scores they had."
    >
      <ul className="flex flex-col divide-y text-sm">
        {hidden.data.map((company) => (
          <li key={company.id} className="flex min-h-11 items-center justify-between gap-2 py-1.5 first:pt-0 last:pb-0">
            <span className="min-w-0 font-medium break-words">{company.name}</span>
            {canWrite && (
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Show ${company.name} again`}
                onClick={() => showAgain.mutate(company.id)}
              >
                Show again
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

export function FeedPage() {
  const canWrite = useCanWrite();
  const [view, setView] = useState<FeedView>("ranked");
  const feed = useFeed(view);
  const current = VIEWS.find((entry) => entry.view === view) ?? VIEWS[0];

  return (
    <Page width="narrow">
      <PageHeader
        title="Feed"
        description={
          // One paragraph: the header lays its children out as a column.
          <p>
            Postings from the companies you follow and from your saved searches, ranked against
            your experience. Every score opens into what it is made of.{" "}
            <Link className="link" to="/feed/labels">
              Label a sample
            </Link>{" "}
            to check the ranking against your own judgement.
          </p>
        }
      />
      {!canWrite && (
        <Callout icon={EyeIcon}>
          <p>
            The demo collects no postings, so that it never shows what was gathered for real
            people.
          </p>
        </Callout>
      )}
      <NeedsYou />
      {/* On a phone the three views are wider than the screen: they scroll sideways in one row
          instead of breaking the control in two. */}
      <div className="-mx-4 overflow-x-auto px-4 sm:mx-0 sm:px-0">
        <SegmentedTabs
          className="max-w-none flex-nowrap"
          label="Which postings"
          value={view}
          onChange={setView}
          options={VIEWS.map((entry) => ({
            value: entry.view,
            // The space stays outside the count's span: the tab's name is "Ranked (3)", and a name
            // is computed from each element's trimmed text.
            label: feed.data ? (
              <>
                {`${entry.label} `}
                <span className="font-normal text-muted-foreground tabular-nums">
                  ({feed.data[entry.view]})
                </span>
              </>
            ) : (
              entry.label
            ),
          }))}
        />
      </div>
      {feed.isPending && <Loading />}
      {feed.isError && <ErrorAlert>{feed.error.message}</ErrorAlert>}
      {feed.isSuccess && feed.data.items.length === 0 && (
        <EmptyState icon={current?.icon} title={current?.empty}>
          {current?.hint}
        </EmptyState>
      )}
      {/* Above the list, where what was hidden is listed: under it, nobody scrolls that far. */}
      {view === "ruled_out" && <Hidden />}
      {view === "waiting" && feed.data && feed.data.waiting > 0 && <QueueSummary feed={feed.data} />}
      <ul className="flex flex-col gap-3 empty:hidden">
        {feed.data?.items.map((item) => (
          <Item key={item.id} item={item} perDay={feed.data?.per_day} />
        ))}
      </ul>
    </Page>
  );
}
