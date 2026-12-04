import { ChevronRightIcon, ClipboardPasteIcon, FileTextIcon, LinkIcon, LoaderCircleIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";

import { useCreateCapture, useDrafts } from "@/api/captures";
import { useCanWrite } from "@/auth/user";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { EmptyState, FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { formatInstant } from "@/lib/dates";

// Matches the server's limit: a longer paste is almost always a whole page, not a posting.
const MAX_CHARS = 50_000;

function Drafts() {
  const drafts = useDrafts();
  if (!drafts.data || drafts.data.length === 0) return null;
  return (
    <Section title="Not saved yet" description="Postings you pasted and have not reviewed.">
      <ul className="-mx-2 flex flex-col text-sm">
        {drafts.data.map((draft) => (
          // The whole row opens the draft; the link's name stays the draft's title alone.
          <li
            key={draft.id}
            className="relative flex items-center gap-3 rounded-lg px-2 py-2.5 transition-colors hover:bg-muted/60"
          >
            <FileTextIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <div className="flex min-w-0 flex-1 flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4">
              <Link
                to={`/capture/${draft.id}`}
                className="line-clamp-2 min-w-0 font-medium break-words outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-3 focus-visible:after:ring-ring/50"
              >
                {draft.proposal?.title || draft.description_text.slice(0, 80) || "Untitled"}
              </Link>
              <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                {formatInstant(draft.created_at)}
              </span>
            </div>
            <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          </li>
        ))}
      </ul>
    </Section>
  );
}

export function CapturePage() {
  const create = useCreateCapture();
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      { text, url },
      { onSuccess: (capture) => void navigate(`/capture/${capture.id}`) },
    );
  }

  return (
    <Page width="narrow">
      <PageHeader title="Add a posting" />
      {canWrite ? (
        <Section
          title="Give its address, or paste it"
          description="An address alone is enough for most sites: the posting is fetched and read in the background. LinkedIn and Indeed cannot be fetched, so copy the whole posting from the page and paste it. You review every field before anything is saved."
        >
          <form onSubmit={submit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="capture-url">The posting's address</Label>
              <div className="relative">
                <LinkIcon
                  className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
                  aria-hidden="true"
                />
                <Input
                  id="capture-url"
                  type="url"
                  className="pl-8"
                  placeholder="https://"
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                />
              </div>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="capture-text">Or its text</Label>
              <Textarea
                id="capture-text"
                rows={12}
                className="max-h-[32rem] min-h-48 leading-relaxed"
                maxLength={MAX_CHARS}
                value={text}
                onChange={(event) => setText(event.target.value)}
              />
            </div>
            {create.isError && <FormError>{create.error.message}</FormError>}
            <div>
              <Button type="submit" disabled={create.isPending || (!text.trim() && !url.trim())}>
                {create.isPending && <LoaderCircleIcon className="animate-spin" aria-hidden="true" />}
                {create.isPending ? "Keeping it…" : "Read the posting"}
              </Button>
            </div>
          </form>
        </Section>
      ) : (
        <EmptyState icon={ClipboardPasteIcon} title="Adding postings is not part of the demo." />
      )}
      <Drafts />
    </Page>
  );
}
