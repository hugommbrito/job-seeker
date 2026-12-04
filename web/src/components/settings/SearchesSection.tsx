import { InfoIcon, Trash2Icon } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  type SavedSearch,
  useCreateSearch,
  useDeleteSearch,
  useSavedSearches,
  useUpdateSearch,
} from "@/api/searches";
import { FormError } from "@/components/layout/States";
import { INSET } from "@/components/settings/Sections";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatInstant } from "@/lib/dates";
import { cn } from "@/lib/utils";

/** Why a search's last run found nothing, in words a person can act on. */
function lastRun(search: SavedSearch): string {
  if (search.last_error === "http_429" || search.last_error === "http_403") {
    return "Adzuna asked to be left alone for a while; it will be tried again.";
  }
  if (search.last_error) return "The last run failed; it will be tried again tomorrow.";
  if (!search.last_run_at) return "Not run yet.";
  return `${search.matches} posting(s) so far · last run ${formatInstant(search.last_run_at)}`;
}

export function SearchesSection() {
  const searches = useSavedSearches();
  const create = useCreateSearch();
  const update = useUpdateSearch();
  const remove = useDeleteSearch();
  const [name, setName] = useState("");
  const [what, setWhat] = useState("");
  const [where, setWhere] = useState("");

  function add(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      { name, what, where, max_days_old: 14, active: true },
      {
        onSuccess: () => {
          setName("");
          setWhat("");
          setWhere("");
        },
      },
    );
  }

  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="text-muted-foreground">
        A saved search is repeated once a day, and what it finds joins your feed. Results come
        from{" "}
        <a className="link" href="https://www.adzuna.ca" target="_blank" rel="noopener noreferrer">
          Adzuna
        </a>
        , which sends only the first lines of each posting: enough to find one, not to judge it.
      </p>
      {searches.data && !searches.data.available && (
        <p role="status" className="flex items-start gap-2 rounded-lg border border-info/25 bg-info/5 px-3 py-2.5">
          <InfoIcon className="mt-0.5 size-4 shrink-0 text-info" aria-hidden="true" />
          This server is not set up to run searches yet. They are kept, and will run once it is.
        </p>
      )}
      <ul className="flex flex-col gap-2 empty:hidden">
        {searches.data?.searches.map((search) => (
          <li
            key={search.id}
            className={cn("flex flex-col gap-2 px-3 py-2.5 sm:flex-row sm:items-start sm:justify-between sm:gap-3", INSET)}
          >
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="font-medium break-words">{search.name}</span>
              <span className="break-words text-muted-foreground">
                {search.what}
                {search.where && ` · ${search.where}`}
              </span>
              <span className="text-xs text-muted-foreground">{lastRun(search)}</span>
            </div>
            <div className="flex shrink-0 items-center gap-2 sm:pt-0.5">
              <Checkbox
                id={`search-active-${search.id}`}
                checked={search.active}
                onCheckedChange={(on) =>
                  update.mutate({ id: search.id, changes: { active: on === true } })
                }
              />
              <Label htmlFor={`search-active-${search.id}`} className="font-normal">
                Running
              </Label>
              <Button
                variant="ghost"
                size="icon-xs"
                className="ml-1 text-muted-foreground hover:text-destructive"
                aria-label={`Remove ${search.name}`}
                onClick={() => remove.mutate(search.id)}
              >
                <Trash2Icon />
              </Button>
            </div>
          </li>
        ))}
      </ul>
      <form onSubmit={add} className="grid gap-4 rounded-lg border border-dashed p-4 sm:grid-cols-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="search-name">Name</Label>
          <Input id="search-name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="search-what">Keywords</Label>
          <Input id="search-what" required minLength={2} maxLength={200} placeholder="data analyst" value={what} onChange={(e) => setWhat(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="search-where">Where</Label>
          <Input id="search-where" maxLength={100} placeholder="Toronto" value={where} onChange={(e) => setWhere(e.target.value)} />
        </div>
        {create.isError && <FormError className="sm:col-span-3">{create.error.message}</FormError>}
        <div className="sm:col-span-3">
          <Button type="submit" variant="outline" disabled={create.isPending}>
            Save search
          </Button>
        </div>
      </form>
    </div>
  );
}
