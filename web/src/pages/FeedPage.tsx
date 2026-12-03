import { ThumbsDownIcon, ThumbsUpIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import {
  type Feed,
  type FeedItem,
  type FeedView,
  type Review,
  useAddOffice,
  useDismissReview,
  useFeed,
  useFeedItem,
  useHiddenCompanies,
  useHideCompany,
  useReviews,
  useSaveToBoard,
  useShowCompanyAgain,
  useThumb,
} from "@/api/feed";
import { useCanWrite } from "@/auth/user";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatInstant } from "@/lib/dates";
import {
  eliminationText,
  FLAG_LABELS,
  notEvaluatedText,
  reviewText,
  salaryText,
  VERDICT_LABELS,
  webAddress,
  whereText,
} from "@/lib/feed";
import { COMMUTE, COMPONENT_LABELS, LEANS } from "@/lib/ranking";

const VIEWS: { view: FeedView; label: string; empty: string }[] = [
  {
    view: "ranked",
    label: "Ranked",
    empty: "Nothing has been judged yet. Postings are ranked a few times a day.",
  },
  { view: "waiting", label: "Not judged yet", empty: "Nothing is waiting to be judged." },
  { view: "ruled_out", label: "Ruled out", empty: "Your filters have ruled nothing out." },
];

/** Where the posting was found, said the way the source's terms ask. */
function Source({ item }: { item: FeedItem }) {
  if (item.posting.source !== "adzuna") return null;
  return (
    <span>
      Found by{" "}
      <a className="underline" href="https://www.adzuna.ca" target="_blank" rel="noopener noreferrer">
        Adzuna
      </a>
    </span>
  );
}

/** The points each component gave the score. They add up to it. */
function Breakdown({ item }: { item: FeedItem }) {
  // A focus left at normal, or a commute for a remote job, is no part of the score: "nothing
  // to go on" would read as missing data.
  const remote = item.posting.workplace_type === "remote";
  const parts = Object.entries(item.components)
    .filter(([name, value]) => value !== null || !(LEANS.has(name) || (remote && COMMUTE.has(name))))
    .sort(
    ([a], [b]) => (item.breakdown[b] ?? -1) - (item.breakdown[a] ?? -1),
  );
  return (
    <table className="w-full text-left">
      <caption className="pb-1 text-left font-medium">Where the score comes from</caption>
      <tbody>
        {parts.map(([name, value]) => (
          <tr key={name} className="border-t">
            <th scope="row" className="py-1 pr-2 font-normal">
              {COMPONENT_LABELS[name] ?? name}
            </th>
            <td className="py-1 text-right tabular-nums text-muted-foreground">
              {value === null ? "nothing to go on" : `${Math.round(value * 100)}%`}
            </td>
            <td className="w-20 py-1 text-right tabular-nums">
              {value === null ? "—" : `${(item.breakdown[name] ?? 0).toFixed(1)} pts`}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Requirements({ item }: { item: FeedItem }) {
  if (item.requirements.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <h3 className="font-medium">What it asks, and where you stand</h3>
      <ul className="flex flex-col gap-1.5">
        {item.requirements.map((requirement) => (
          <li key={requirement.id} className="flex flex-col gap-0.5">
            <span className="flex flex-wrap items-baseline gap-x-2">
              <Badge variant={requirement.verdict === "met" ? "default" : "secondary"}>
                {VERDICT_LABELS[requirement.verdict] ?? requirement.verdict}
              </Badge>
              {/* The posting's own words: text, never markup. */}
              <span>{requirement.quote}</span>
              {requirement.importance === "nice" && (
                <span className="text-xs text-muted-foreground">nice to have</span>
              )}
            </span>
            {requirement.flags.map((flag) => (
              <span key={flag} className="text-xs text-muted-foreground">
                {FLAG_LABELS[flag] ?? flag}
              </span>
            ))}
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
    <div className="mt-3 flex flex-col gap-4 border-t pt-3">
      {item.stage === "judged" && <Breakdown item={item} />}
      <Requirements item={item} />
      {item.risks.length > 0 && (
        <div className="flex flex-col gap-1">
          <h3 className="font-medium">Worth knowing</h3>
          <ul className="list-disc pl-5">
            {item.risks.map((risk) => (
              <li key={risk}>{risk}</li>
            ))}
          </ul>
        </div>
      )}
      {item.reviews.length > 0 && (
        <div className="flex flex-col gap-1">
          <h3 className="font-medium">What the filters could not check</h3>
          <ul className="list-disc pl-5 text-muted-foreground">
            {item.reviews.map((review) => (
              <li key={`${review.field}-${review.reason}`}>{reviewText(review)}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-col gap-1">
        <h3 className="font-medium">
          {item.posting.is_snippet ? "The posting's first lines" : "The posting"}
        </h3>
        {detail.isError && (
          <p role="alert" className="text-destructive">
            {detail.error.message}
          </p>
        )}
        {/* Text from outside: shown as text, with its line breaks. */}
        <p className="max-h-96 overflow-y-auto whitespace-pre-wrap text-muted-foreground">
          {detail.data?.description_text ?? (detail.isPending ? "Loading…" : "")}
        </p>
      </div>
    </div>
  );
}

function Actions({ item }: { item: FeedItem }) {
  const save = useSaveToBoard();
  const thumb = useThumb();
  const hide = useHideCompany();
  const { title, company_name: company } = item.posting;
  const error = save.error ?? thumb.error ?? hide.error;

  function give(feedback: "up" | "down") {
    // Pressing the same thumb again takes it back.
    thumb.mutate({ id: item.id, feedback: item.feedback === feedback ? "" : feedback });
  }

  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      {item.application_id === null ? (
        <Button size="sm" disabled={save.isPending} onClick={() => save.mutate(item.id)}>
          Save to board
        </Button>
      ) : (
        <Link className="text-sm underline" to={`/applications/${item.application_id}`}>
          On your board
        </Link>
      )}
      <Button
        size="sm"
        variant={item.feedback === "up" ? "default" : "outline"}
        aria-label={`Good match: ${title}`}
        aria-pressed={item.feedback === "up"}
        onClick={() => give("up")}
      >
        <ThumbsUpIcon className="size-4" />
      </Button>
      <Button
        size="sm"
        variant={item.feedback === "down" ? "default" : "outline"}
        aria-label={`Poor match: ${title}`}
        aria-pressed={item.feedback === "down"}
        onClick={() => give("down")}
      >
        <ThumbsDownIcon className="size-4" />
      </Button>
      {company && !item.eliminated && (
        <Button
          size="sm"
          variant="ghost"
          aria-label={`Hide ${company}`}
          disabled={hide.isPending}
          onClick={() => hide.mutate(item.id)}
        >
          Hide this company
        </Button>
      )}
      {error && (
        <p role="alert" className="w-full text-destructive">
          {error.message}
        </p>
      )}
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
    <li className="rounded-lg border p-3 text-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="font-medium">
            {address ? (
              <a
                className="underline-offset-2 hover:underline"
                href={address}
                target="_blank"
                rel="noopener noreferrer"
              >
                {posting.title}
              </a>
            ) : (
              posting.title
            )}
          </h2>
          <span className="text-muted-foreground">{whereText(posting)}</span>
          <span className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
            {facts.map((fact) => (
              <span key={fact}>{fact}</span>
            ))}
            <span>First seen {formatInstant(posting.first_seen_at)}</span>
            <Source item={item} />
          </span>
        </div>
        {item.score !== null && (
          <span
            aria-label={`Score ${Math.round(item.score)} out of 100`}
            className="font-heading text-2xl font-semibold tabular-nums"
          >
            {Math.round(item.score)}
          </span>
        )}
      </div>

      {item.eliminated && (
        <ul className="mt-2 flex flex-col gap-0.5">
          {item.eliminations.map((elimination) => (
            <li key={JSON.stringify(elimination)}>{eliminationText(elimination)}</li>
          ))}
        </ul>
      )}
      {!item.eliminated && item.stage !== "judged" && (
        <p className="mt-2 text-muted-foreground">
          {notEvaluatedText(item.not_evaluated, item.queue_position, perDay)}
        </p>
      )}

      {canWrite && <Actions item={item} />}
      <Button
        size="sm"
        variant="link"
        className="mt-1 px-0"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {open ? "Hide the details" : "Why it is here"}
      </Button>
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
    <div className="flex flex-col gap-1 text-sm text-muted-foreground">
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
    </div>
  );
}

/** The postings a question settles, in words: "A, B and 3 more". */
function postingTitles(review: Review): string {
  const titles = review.postings.map((posting) => posting.title);
  if (titles.length <= 3) return titles.join(", ").replace(/, ([^,]*)$/, " and $1");
  return `${titles.slice(0, 2).join(", ")} and ${titles.length - 2} more`;
}

/** One thing only the person can settle: where a company's office is in one city. Asked once
 * for every posting that waits on it, with whatever is already known filled in. */
function ReviewRow({ review }: { review: Review }) {
  const canWrite = useCanWrite();
  const addOffice = useAddOffice();
  const dismiss = useDismissReview();
  const [address, setAddress] = useState(review.address);
  const [city, setCity] = useState(review.city);
  const [latitude, setLatitude] = useState("");
  const [longitude, setLongitude] = useState("");
  const company = review.posting.company_name;
  const error = addOffice.error ?? dismiss.error;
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
    <li className="flex flex-col gap-2 rounded-lg border p-3 text-sm">
      <p>
        Where is the office of <span className="font-medium">{company || "this company"}</span>
        {review.city && ` in ${review.city}`}?{" "}
        <span className="text-muted-foreground">
          {review.postings.length > 1
            ? `${review.postings.length} postings wait on it: ${postingTitles(review)}.`
            : `${review.posting.title}${review.detail ? ` names ${review.detail}` : ""}.`}{" "}
          Without it the commute is not scored.
        </span>
      </p>
      {review.address && (
        <p className="text-muted-foreground">
          One of its postings gives the address; only the coordinates are missing.
        </p>
      )}
      {canWrite && (
        <form onSubmit={submit} className="grid gap-2 sm:grid-cols-4">
          <div className="flex flex-col gap-1 sm:col-span-2">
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
          <div className="flex flex-col gap-1 sm:col-span-2">
            <Label htmlFor={`${field}-city`}>City</Label>
            <Input
              id={`${field}-city`}
              required
              maxLength={100}
              value={city}
              onChange={(event) => setCity(event.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1 sm:col-span-2">
            <Label htmlFor={`${field}-latitude`}>Latitude, if you know it</Label>
            <Input
              id={`${field}-latitude`}
              inputMode="decimal"
              value={latitude}
              onChange={(event) => setLatitude(event.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1 sm:col-span-2">
            <Label htmlFor={`${field}-longitude`}>Longitude</Label>
            <Input
              id={`${field}-longitude`}
              inputMode="decimal"
              value={longitude}
              onChange={(event) => setLongitude(event.target.value)}
            />
          </div>
          <p className="text-xs text-muted-foreground sm:col-span-4">
            The office is added for everyone here. Without coordinates it is used once it has
            been placed on the map.{" "}
            <a className="underline" href={lookup} target="_blank" rel="noreferrer noopener">
              Look it up on OpenStreetMap
            </a>
            .
          </p>
          {error && (
            <p role="alert" className="text-destructive sm:col-span-4">
              {error.message}
            </p>
          )}
          <div className="flex gap-2 sm:col-span-4">
            <Button type="submit" size="sm" variant="outline" disabled={addOffice.isPending}>
              Add the office
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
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
    <Card>
      <CardHeader>
        <CardTitle>Waiting for you</CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col gap-2">
          {reviews.data.map((review) => (
            <ReviewRow key={review.id} review={review} />
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

function Hidden() {
  const canWrite = useCanWrite();
  const hidden = useHiddenCompanies();
  const showAgain = useShowCompanyAgain();
  if (!hidden.data || hidden.data.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Companies you hid</CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col gap-2 text-sm">
          {hidden.data.map((company) => (
            <li key={company.id} className="flex items-center justify-between gap-2">
              <span>{company.name}</span>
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
        <p className="mt-2 text-xs text-muted-foreground">
          A company shown again has its postings back at once, with the scores they had.
        </p>
      </CardContent>
    </Card>
  );
}

export function FeedPage() {
  const canWrite = useCanWrite();
  const [view, setView] = useState<FeedView>("ranked");
  const feed = useFeed(view);
  const current = VIEWS.find((entry) => entry.view === view) ?? VIEWS[0];

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <h1 className="font-heading text-lg font-semibold">Feed</h1>
      <p className="text-sm text-muted-foreground">
        Postings from the companies you follow and from your saved searches, ranked against your
        experience. Every score opens into what it is made of.{" "}
        <Link className="underline" to="/feed/labels">
          Label a sample
        </Link>{" "}
        to check the ranking against your own judgement.
      </p>
      {!canWrite && (
        <p className="text-sm text-muted-foreground">
          The demo collects no postings, so that it never shows what was gathered for real people.
        </p>
      )}
      <NeedsYou />
      <div role="tablist" aria-label="Which postings" className="flex flex-wrap gap-1">
        {VIEWS.map((entry) => (
          <Button
            key={entry.view}
            role="tab"
            size="sm"
            variant={entry.view === view ? "default" : "outline"}
            aria-selected={entry.view === view}
            onClick={() => setView(entry.view)}
          >
            {entry.label}
            {feed.data && ` (${feed.data[entry.view]})`}
          </Button>
        ))}
      </div>
      {feed.isError && (
        <p role="alert" className="text-sm text-destructive">
          {feed.error.message}
        </p>
      )}
      {feed.isSuccess && feed.data.items.length === 0 && (
        <p className="text-sm text-muted-foreground">{current?.empty}</p>
      )}
      {/* Above the list, where what was hidden is listed: under it, nobody scrolls that far. */}
      {view === "ruled_out" && <Hidden />}
      {view === "waiting" && feed.data && feed.data.waiting > 0 && <QueueSummary feed={feed.data} />}
      <ul className="flex flex-col gap-2">
        {feed.data?.items.map((item) => (
          <Item key={item.id} item={item} perDay={feed.data?.per_day} />
        ))}
      </ul>
    </div>
  );
}
