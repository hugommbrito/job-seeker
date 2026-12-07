import { ArrowUpRightIcon, CheckIcon, EyeIcon, ListFilterIcon, SearchIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  type Company,
  type Focus,
  useAddCompany,
  useChangeWatch,
  useCompanySearch,
  useFollow,
  useUnfollow,
  useWatchlist,
  type Watch,
} from "@/api/watchlist";
import { useCanWrite } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { Callout, ErrorAlert, FormError, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatInstant } from "@/lib/dates";
import { webAddress } from "@/lib/feed";
import { splitList } from "@/lib/lists";
import { type Tone, TONE_DOTS } from "@/lib/tones";
import { cn } from "@/lib/utils";

/** How the company's board is doing, in a few words. */
function boardState(watch: Watch): string {
  if (watch.company.ats_type === "none") return "No job board the app can read.";
  if (!watch.last_read_at) return "Its board has not been read yet.";
  const when = formatInstant(watch.last_read_at);
  if (watch.last_read_outcome === "ok") {
    return `${watch.open_postings} open posting(s) · read ${when}`;
  }
  if (watch.last_read_outcome === "paused") return `Its source is paused · last tried ${when}`;
  return `The last reading failed (${when}). Check the board's address.`;
}

/** The dot beside the board's state: the same cases as the words, never instead of them. */
function boardTone(watch: Watch): Tone {
  if (watch.company.ats_type === "none" || !watch.last_read_at) return "neutral";
  if (watch.last_read_outcome === "ok") return "success";
  if (watch.last_read_outcome === "paused") return "warning";
  return "danger";
}

/** Where to learn about the company: its own site when the catalog knows it, and its board's
 * page, which every company the app reads has. Only a plain web address becomes a link. */
function CompanyLinks({ company }: { company: Company }) {
  const links = [
    { label: "Website", href: webAddress(company.site) },
    { label: "Careers page", href: webAddress(company.board_url) },
  ].filter((link): link is { label: string; href: string } => link.href !== null);
  if (links.length === 0) return null;
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
      {links.map((link) => (
        <a
          key={link.label}
          className="link inline-flex items-center gap-0.5"
          href={link.href}
          target="_blank"
          rel="noopener noreferrer"
          // Every row has one of each, so the name tells them apart for a screen reader.
          aria-label={`${link.label} of ${company.name}`}
        >
          {link.label}
          <ArrowUpRightIcon className="size-3" aria-hidden="true" />
        </a>
      ))}
    </span>
  );
}

const FOCUS: { value: Focus; label: string }[] = [
  { value: "less", label: "Less" },
  { value: "normal", label: "Normal" },
  { value: "more", label: "More" },
];

/** Every tag a company carries for this person: their own first, then the catalog's. */
function tagsOf(watch: Watch): string[] {
  return [...new Set([...watch.tags, ...watch.company.tags.map((tag) => tag.toLowerCase())])];
}

const NO_TAGS = "\u0000none";

function FocusControl({ watch }: { watch: Watch }) {
  const change = useChangeWatch();
  // Drawn as a segmented control: one of three, the chosen one raised.
  return (
    <div
      role="group"
      aria-label={`Focus on ${watch.company.name}`}
      className="inline-flex gap-0.5 rounded-lg bg-muted p-0.5"
    >
      {FOCUS.map((option) => {
        const pressed = watch.focus === option.value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={pressed}
            disabled={change.isPending}
            onClick={() => change.mutate({ id: watch.id, change: { focus: option.value } })}
            className={cn(
              "inline-flex h-7 items-center rounded-md px-3 text-xs font-medium text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50",
              pressed && "bg-card text-foreground shadow-xs dark:bg-background",
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

/** The person's own tags, edited as a list separated by commas. */
function TagEditor({ watch, onDone }: { watch: Watch; onDone: () => void }) {
  const change = useChangeWatch();
  const [text, setText] = useState(watch.tags.join(", "));

  function submit(event: FormEvent) {
    event.preventDefault();
    change.mutate({ id: watch.id, change: { tags: splitList(text) } }, { onSuccess: onDone });
  }

  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
      <Label htmlFor={`tags-${watch.id}`} className="sr-only">
        Tags for {watch.company.name}
      </Label>
      <Input
        id={`tags-${watch.id}`}
        className="max-w-xs flex-1 basis-48"
        placeholder="fintech, payments"
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <Button type="submit" disabled={change.isPending}>
        Save tags
      </Button>
      <Button type="button" variant="ghost" onClick={onDone}>
        Cancel
      </Button>
      {change.isError && <FormError className="w-full">{change.error.message}</FormError>}
    </form>
  );
}

/** What the model proposed, with the words it rested on. Nothing counts until accepted. */
function Suggestion({ watch }: { watch: Watch }) {
  const change = useChangeWatch();
  if (watch.suggested_tags.length === 0) return null;
  const accepted = [...new Set([...watch.tags, ...watch.suggested_tags])];
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-dashed bg-muted/40 p-3 text-xs dark:bg-muted/25">
      <span>
        Suggested tags: <span className="font-medium">{watch.suggested_tags.join(", ")}</span>
      </span>
      {/* The posting's own words: text, never markup. */}
      {watch.suggested_quote && (
        <span className="break-words text-muted-foreground">From its postings: “{watch.suggested_quote}”</span>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="outline"
          disabled={change.isPending}
          onClick={() => change.mutate({ id: watch.id, change: { tags: accepted } })}
        >
          Accept
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={change.isPending}
          onClick={() => change.mutate({ id: watch.id, change: { tags: watch.tags } })}
        >
          Not these
        </Button>
      </div>
    </div>
  );
}

function WatchRow({ watch }: { watch: Watch }) {
  const canWrite = useCanWrite();
  const unfollow = useUnfollow();
  const [editing, setEditing] = useState(false);
  const own = new Set(watch.tags);

  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-medium break-words">{watch.company.name}</span>
            {tagsOf(watch).map((tag) => (
              <Tag key={tag} tone={own.has(tag) ? "brand" : "neutral"}>
                {tag}
              </Tag>
            ))}
          </div>
          <span className="flex items-start gap-2 text-xs text-muted-foreground">
            <span
              className={cn("mt-[0.3rem] size-1.5 shrink-0 rounded-full", TONE_DOTS[boardTone(watch)])}
              aria-hidden="true"
            />
            <span className="min-w-0 tabular-nums">{boardState(watch)}</span>
          </span>
          <CompanyLinks company={watch.company} />
          {watch.note &&<span className="break-words text-muted-foreground">{watch.note}</span>}
        </div>
        {canWrite && (
          <Button
            size="sm"
            variant="ghost"
            className="text-muted-foreground"
            aria-label={`Stop following ${watch.company.name}`}
            onClick={() => unfollow.mutate(watch.id)}
          >
            Unfollow
          </Button>
        )}
      </div>
      {canWrite && (
        <>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <FocusControl watch={watch} />
            {!editing && (
              <Button size="sm" variant="link" className="px-0" onClick={() => setEditing(true)}>
                {watch.tags.length ? "Edit tags" : "Add tags"}
              </Button>
            )}
          </div>
          {editing && <TagEditor watch={watch} onDone={() => setEditing(false)} />}
          <Suggestion watch={watch} />
        </>
      )}
    </li>
  );
}

function WatchList({ watches, empty }: { watches: Watch[]; empty: string }) {
  if (watches.length === 0) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="flex flex-col divide-y text-sm">
      {watches.map((watch) => (
        <WatchRow key={watch.id} watch={watch} />
      ))}
    </ul>
  );
}

/** One tag to narrow both lists to, or none. */
function TagFilter({
  tags,
  chosen,
  onChoose,
}: {
  tags: string[];
  chosen: string | null;
  onChoose: (tag: string | null) => void;
}) {
  const options: { value: string | null; label: string }[] = [
    { value: null, label: "All" },
    ...tags.map((tag) => ({ value: tag, label: tag })),
    { value: NO_TAGS, label: "No tags" },
  ];
  return (
    <div className="flex items-start gap-2.5">
      <ListFilterIcon className="mt-1.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <div role="group" aria-label="Show companies tagged" className="flex flex-wrap gap-1.5">
        {options.map((option) => {
          const pressed = chosen === option.value;
          return (
            <button
              key={option.label}
              type="button"
              aria-pressed={pressed}
              onClick={() => onChoose(option.value)}
              className={cn(
                "inline-flex h-7 items-center rounded-full border bg-card px-3 text-xs font-medium text-muted-foreground transition-colors outline-none hover:border-primary/30 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50",
                pressed && "border-primary bg-primary text-primary-foreground hover:border-primary hover:text-primary-foreground",
              )}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function Following() {
  const watchlist = useWatchlist();
  const [tag, setTag] = useState<string | null>(null);

  if (watchlist.isPending) return <Loading />;
  if (watchlist.isError) return <ErrorAlert>{watchlist.error.message}</ErrorAlert>;
  const all = watchlist.data;
  const tags = [...new Set(all.flatMap(tagsOf))].sort();
  const shown = all.filter((watch) =>
    tag === null ? true : tag === NO_TAGS ? tagsOf(watch).length === 0 : tagsOf(watch).includes(tag),
  );
  const manual = shown.filter((watch) => watch.origin === "manual");
  const auto = shown.filter((watch) => watch.origin === "auto");

  return (
    <>
      {all.length > 0 && <TagFilter tags={tags} chosen={tag} onChoose={setTag} />}
      <Section title={`Added by you (${manual.length})`}>
        <WatchList
          watches={manual}
          empty={all.length === 0 ? "You follow no company yet." : "None here."}
        />
      </Section>
      <Section
        title={`Added automatically (${auto.length})`}
        description="When a saved search finds a company's job, the app looks for the company's own board on Greenhouse, Lever and Ashby, a few companies an hour, and follows it for you once the same job is there. Its postings are then read whole and judged. Unfollow one and it is not followed for you again."
      >
        <WatchList watches={auto} empty="No company was followed automatically yet." />
      </Section>
    </>
  );
}

function FindCompany() {
  const [q, setQ] = useState("");
  const found = useCompanySearch(q, true);
  const follow = useFollow();

  return (
    <div className="flex flex-col gap-4 text-sm">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="company-search">Find a company by name</Label>
        <div className="relative">
          <SearchIcon
            className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input id="company-search" className="pl-8" value={q} onChange={(event) => setQ(event.target.value)} />
        </div>
      </div>
      {found.isSuccess && found.data.length === 0 && (
        <p className="text-muted-foreground">
          No company of that name here yet. Add it below from its job board.
        </p>
      )}
      <ul className="flex flex-col divide-y rounded-lg border empty:hidden">
        {found.data?.map((company) => (
          <li key={company.id} className="flex min-h-11 items-center justify-between gap-2 px-3 py-1.5">
            <span className="min-w-0 font-medium break-words">{company.name}</span>
            {company.watched ? (
              <Tag tone="success" className="shrink-0">
                <CheckIcon aria-hidden="true" />
                Following
              </Tag>
            ) : (
              <Button
                size="sm"
                variant="outline"
                aria-label={`Follow ${company.name}`}
                onClick={() => follow.mutate(company.id)}
              >
                Follow
              </Button>
            )}
          </li>
        ))}
      </ul>
      {follow.isError && <FormError>{follow.error.message}</FormError>}
    </div>
  );
}

function AddFromBoard() {
  const add = useAddCompany();
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate(
      { url, name },
      {
        onSuccess: () => {
          setUrl("");
          setName("");
        },
      },
    );
  }

  // Laid out by the room the form has, not the screen's: it sits in a side column on wide
  // screens and full width below them.
  return (
    <form onSubmit={submit} className="@container text-sm">
      <div className="grid gap-4 @lg:grid-cols-3">
        <div className="flex flex-col gap-1.5 @lg:col-span-2">
          <Label htmlFor="company-url" className="leading-snug">
            Address of its job board, or of one of its postings
          </Label>
          <Input
            id="company-url"
            type="url"
            required
            maxLength={2000}
            placeholder="https://jobs.lever.co/…"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5 @lg:justify-end">
          <Label htmlFor="company-name" className="leading-snug">
            The company's name
          </Label>
          <Input
            id="company-name"
            maxLength={200}
            placeholder="As the company writes it"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </div>
        <p className="text-xs leading-relaxed text-muted-foreground @lg:col-span-3">
          Boards on Greenhouse, Lever and Ashby can be read. The company is added for everyone
          here, and followed by you.
        </p>
        {add.isError && <FormError className="@lg:col-span-3">{add.error.message}</FormError>}
        <div className="@lg:col-span-3">
          <Button type="submit" disabled={add.isPending}>
            Add and follow
          </Button>
        </div>
      </div>
    </form>
  );
}

export function CompaniesPage() {
  const canWrite = useCanWrite();
  return (
    <Page>
      <PageHeader
        title="Companies"
        description="Postings from the companies you follow reach your feed as their boards are read, every few hours. More focus puts a company's postings first in line to be judged and leans their score toward it; less does the opposite. Your own tags count, with the catalog's, toward the fields you prefer in Settings → Ranking."
      />
      {/* The lists and the ways to add to them side by side where there is room, the lists
          first below that. */}
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <Following />
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          {canWrite ? (
            <>
              <Section title="Follow a company">
                <FindCompany />
              </Section>
              <Section title="Add a company">
                <AddFromBoard />
              </Section>
            </>
          ) : (
            <Callout icon={EyeIcon}>
              <p>
                The demo follows no company, so that it never shows postings collected for real
                people.
              </p>
            </Callout>
          )}
        </div>
      </div>
    </Page>
  );
}
