import { type FormEvent, useState } from "react";

import {
  useAddCompany,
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

function Following() {
  const canWrite = useCanWrite();
  const watchlist = useWatchlist();
  const unfollow = useUnfollow();

  if (watchlist.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {watchlist.error.message}
      </p>
    );
  }
  if (watchlist.isSuccess && watchlist.data.length === 0) {
    return <p className="text-sm text-muted-foreground">You follow no company yet.</p>;
  }
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {watchlist.data?.map((watch) => (
        <li key={watch.id} className="flex items-start justify-between gap-2 rounded-lg border p-2">
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="font-medium">
              {watch.company.name}{" "}
              {watch.company.tags.map((tag) => (
                <Badge key={tag} variant="secondary" className="ml-1">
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
        </li>
      ))}
    </ul>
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
        few hours.
      </p>
      <Card>
        <CardHeader>
          <CardTitle>Following</CardTitle>
        </CardHeader>
        <CardContent>
          <Following />
        </CardContent>
      </Card>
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
