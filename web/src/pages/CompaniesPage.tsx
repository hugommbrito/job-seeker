import { type FormEvent, useState } from "react";

import {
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
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatInstant } from "@/lib/dates";
import { splitList } from "@/lib/lists";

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
  return (
    <div role="group" aria-label={`Focus on ${watch.company.name}`} className="flex gap-1">
      {FOCUS.map((option) => (
        <Button
          key={option.value}
          size="sm"
          variant={watch.focus === option.value ? "default" : "outline"}
          aria-pressed={watch.focus === option.value}
          disabled={change.isPending}
          onClick={() => change.mutate({ id: watch.id, change: { focus: option.value } })}
        >
          {option.label}
        </Button>
      ))}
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
        className="h-8 max-w-xs"
        placeholder="fintech, payments"
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <Button type="submit" size="sm" disabled={change.isPending}>
        Save tags
      </Button>
      <Button type="button" size="sm" variant="ghost" onClick={onDone}>
        Cancel
      </Button>
      {change.isError && (
        <p role="alert" className="w-full text-destructive">
          {change.error.message}
        </p>
      )}
    </form>
  );
}

/** What the model proposed, with the words it rested on. Nothing counts until accepted. */
function Suggestion({ watch }: { watch: Watch }) {
  const change = useChangeWatch();
  if (watch.suggested_tags.length === 0) return null;
  const accepted = [...new Set([...watch.tags, ...watch.suggested_tags])];
  return (
    <div className="flex flex-col gap-1 rounded-md bg-muted p-2 text-xs">
      <span>
        Suggested tags: <span className="font-medium">{watch.suggested_tags.join(", ")}</span>
      </span>
      {/* The posting's own words: text, never markup. */}
      {watch.suggested_quote && (
        <span className="text-muted-foreground">From its postings: “{watch.suggested_quote}”</span>
      )}
      <div className="flex gap-2">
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
    <li className="flex flex-col gap-2 rounded-lg border p-2">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="font-medium">
            {watch.company.name}{" "}
            {tagsOf(watch).map((tag) => (
              <Badge key={tag} variant={own.has(tag) ? "secondary" : "outline"} className="ml-1">
                {tag}
              </Badge>
            ))}
          </span>
          <span className="text-muted-foreground">{boardState(watch)}</span>
          {watch.note && <span className="text-xs text-muted-foreground">{watch.note}</span>}
        </div>
        {canWrite && (
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Stop following ${watch.company.name}`}
            onClick={() => unfollow.mutate(watch.id)}
          >
            Unfollow
          </Button>
        )}
      </div>
      {canWrite && (
        <>
          <div className="flex flex-wrap items-center gap-2">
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
    <ul className="flex flex-col gap-2 text-sm">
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
    <div role="group" aria-label="Show companies tagged" className="flex flex-wrap gap-1">
      {options.map((option) => (
        <Button
          key={option.label}
          size="sm"
          variant={chosen === option.value ? "default" : "outline"}
          aria-pressed={chosen === option.value}
          onClick={() => onChoose(option.value)}
        >
          {option.label}
        </Button>
      ))}
    </div>
  );
}

function Following() {
  const watchlist = useWatchlist();
  const [tag, setTag] = useState<string | null>(null);

  if (watchlist.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {watchlist.error.message}
      </p>
    );
  }
  if (!watchlist.data) return null;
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
      <Card>
        <CardHeader>
          <CardTitle>Added by you ({manual.length})</CardTitle>
        </CardHeader>
        <CardContent>
          <WatchList
            watches={manual}
            empty={all.length === 0 ? "You follow no company yet." : "None here."}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Added automatically ({auto.length})</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">
            When a saved search finds a company's job, the app looks for the company's own board
            on Greenhouse, Lever and Ashby, a few companies an hour, and follows it for you once
            the same job is there. Its postings are then read whole and judged. Unfollow one and
            it is not followed for you again.
          </p>
          <WatchList watches={auto} empty="No company was followed automatically yet." />
        </CardContent>
      </Card>
    </>
  );
}

function FindCompany() {
  const [q, setQ] = useState("");
  const found = useCompanySearch(q, true);
  const follow = useFollow();

  return (
    <div className="flex flex-col gap-3 text-sm">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="company-search">Find a company by name</Label>
        <Input id="company-search" value={q} onChange={(event) => setQ(event.target.value)} />
      </div>
      {found.isSuccess && found.data.length === 0 && (
        <p className="text-muted-foreground">
          No company of that name here yet. Add it below from its job board.
        </p>
      )}
      <ul className="flex flex-col gap-2">
        {found.data?.map((company) => (
          <li key={company.id} className="flex items-center justify-between gap-2 rounded-lg border p-2">
            <span>{company.name}</span>
            {company.watched ? (
              <span className="text-muted-foreground">Following</span>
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
      {follow.isError && (
        <p role="alert" className="text-destructive">
          {follow.error.message}
        </p>
      )}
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

  return (
    <form onSubmit={submit} className="grid gap-3 text-sm sm:grid-cols-3">
      <div className="flex flex-col gap-1.5 sm:col-span-2">
        <Label htmlFor="company-url">Address of its job board, or of one of its postings</Label>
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
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="company-name">The company's name</Label>
        <Input
          id="company-name"
          maxLength={200}
          placeholder="As the company writes it"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <p className="text-xs text-muted-foreground sm:col-span-3">
        Boards on Greenhouse, Lever and Ashby can be read. The company is added for everyone here,
        and followed by you.
      </p>
      {add.isError && (
        <p role="alert" className="text-destructive sm:col-span-3">
          {add.error.message}
        </p>
      )}
      <div className="sm:col-span-3">
        <Button type="submit" variant="outline" disabled={add.isPending}>
          Add and follow
        </Button>
      </div>
    </form>
  );
}

export function CompaniesPage() {
  const canWrite = useCanWrite();
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <h1 className="font-heading text-lg font-semibold">Companies</h1>
      <p className="text-sm text-muted-foreground">
        Postings from the companies you follow reach your feed as their boards are read, every
        few hours. More focus puts a company's postings first in line to be judged and leans
        their score toward it; less does the opposite. Your own tags count, with the catalog's,
        toward the fields you prefer in Settings → Ranking.
      </p>
      <Following />
      {canWrite ? (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Follow a company</CardTitle>
            </CardHeader>
            <CardContent>
              <FindCompany />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Add a company</CardTitle>
            </CardHeader>
            <CardContent>
              <AddFromBoard />
            </CardContent>
          </Card>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">
          The demo follows no company, so that it never shows postings collected for real people.
        </p>
      )}
    </div>
  );
}
