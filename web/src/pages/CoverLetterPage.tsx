import { CircleAlertIcon, DownloadIcon, FileCheckIcon } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";

import { documentUrl } from "@/api/applications";
import {
  type CoverLetter,
  useCoverLetter,
  useEditCoverLetter,
  useRenderCoverLetter,
} from "@/api/help";
import { useCanWrite } from "@/auth/user";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { Callout, ErrorAlert, FormError, PageLoading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  BUILD_STATUS,
  LANGUAGE_LABELS,
  LEVEL_LABELS,
  LINE_PROBLEMS,
  RENDER_PROBLEMS,
} from "@/lib/cv";

const LETTER_OUTCOMES: Record<string, string> = {
  unavailable: "The model is not set up on this instance: write the letter here.",
  over_budget: "Today's model calls are used up: write the letter here, or try tomorrow.",
  paused: "The owner has paused the writer: write the letter here, or try once it is resumed.",
  refused: "The model declined: write the letter here.",
  error: "The model could not be reached: write the letter here.",
  stalled: "The model did not answer in time: write the letter here.",
};

function Editor({ letter, applicationId }: { letter: CoverLetter; applicationId: number }) {
  const edit = useEditCoverLetter(applicationId, letter.id);
  const render = useRenderCoverLetter(applicationId, letter.id);
  const [body, setBody] = useState(letter.body);
  const [acknowledged, setAcknowledged] = useState(false);
  const unsaved = body !== letter.body;

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 text-sm">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="letter-body">The letter, between the greeting and the sign-off</Label>
          <Textarea
            id="letter-body"
            rows={14}
            className="leading-relaxed"
            value={body}
            onChange={(event) => setBody(event.target.value)}
          />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm" variant="outline" disabled={!unsaved || edit.isPending} onClick={() => edit.mutate(body)}>
            Save and check again
          </Button>
          {unsaved && <span className="text-xs text-muted-foreground">Save to check your changes.</span>}
        </div>
        {letter.flags.length > 0 && !unsaved && (
          <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning/5 p-3 dark:bg-warning/10">
            <Checkbox
              id="letter-acknowledged"
              className="mt-0.5 bg-card"
              checked={acknowledged}
              onCheckedChange={(value) => setAcknowledged(value === true)}
            />
            <Label htmlFor="letter-acknowledged" className="leading-snug font-normal">
              I have read each flagged sentence and stand by it as written.
            </Label>
          </div>
        )}
        <div className="border-t pt-4">
          <Button
            disabled={unsaved || render.isPending || !letter.body.trim() || (letter.flags.length > 0 && !acknowledged)}
            onClick={() => render.mutate(acknowledged)}
          >
            Make the PDF
          </Button>
        </div>
        {(edit.isError || render.isError) && <FormError>{(edit.error ?? render.error)?.message}</FormError>}
      </CardContent>
    </Card>
  );
}

export function CoverLetterPage() {
  const params = useParams();
  const applicationId = Number(params.id);
  const letterId = Number(params.letterId);
  const query = useCoverLetter(applicationId, letterId);
  const canWrite = useCanWrite();

  if (query.isPending) return <PageLoading />;
  if (query.isError) {
    return (
      <Page width="narrow">
        <ErrorAlert>{query.error.message}</ErrorAlert>
      </Page>
    );
  }
  const letter = query.data;

  return (
    <Page width="narrow">
      <PageHeader
        back={{ to: `/applications/${applicationId}`, label: "The application" }}
        title="Cover letter"
        description={
          <p>
            {LANGUAGE_LABELS[letter.language] ?? letter.language} · {BUILD_STATUS[letter.status]}
          </p>
        }
      />
      {letter.status === "drafting" && (
        <Callout role="status" tone="info" busy>The model is drafting the letter. This takes up to a minute or two.</Callout>
      )}
      {letter.outcome && (
        <Callout role="status" tone="info">{LETTER_OUTCOMES[letter.outcome] ?? "No draft was made: write the letter here."}</Callout>
      )}
      {letter.status === "rendering" && <Callout role="status" tone="info" busy>Making the PDF and checking it…</Callout>}
      {letter.render_problems.length > 0 && (
        <ul
          role="alert"
          className="flex flex-col gap-1.5 rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2.5 text-sm text-destructive"
        >
          {letter.render_problems.map((problem) => (
            <li key={problem} className="flex items-start gap-2">
              <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              {problem === "too_long"
                ? "The letter runs past one page. Shorten it."
                : (RENDER_PROBLEMS[problem] ?? problem)}
            </li>
          ))}
        </ul>
      )}
      {letter.status === "final" && letter.document_id !== null && (
        <div className="flex items-start gap-3 rounded-xl border border-success/25 bg-success/5 p-4 text-sm sm:items-center dark:bg-success/10">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-success/10 text-success dark:bg-success/15">
            <FileCheckIcon className="size-4" aria-hidden="true" />
          </span>
          <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-center">
            <span className="min-w-0 flex-1 leading-relaxed">
              On file with the application, one page, its text layer checked.
            </span>
            <Button asChild variant="outline" size="sm" className="w-fit">
              <a href={documentUrl(applicationId, letter.document_id)}>
                <DownloadIcon aria-hidden="true" />
                Download the PDF
              </a>
            </Button>
          </div>
        </div>
      )}
      {letter.flags.length > 0 && (
        <Section title="Sentences to look at">
          <ul className="flex flex-col divide-y text-sm">
            {letter.flags.map((flag) => (
              <li key={flag.sentence} className="flex flex-col gap-1.5 py-3 first:pt-0 last:pb-0">
                {/* The draft's words: rendered as text. */}
                <p className="border-l-2 border-warning/60 pl-3 leading-relaxed break-words">“{flag.sentence}”</p>
                <p className="flex items-start gap-1.5 pl-3.5 text-xs text-destructive">
                  <CircleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
                  {flag.problems.map((problem) => LINE_PROBLEMS[problem] ?? problem).join(" ")}
                </p>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {canWrite && letter.status === "review" ? (
        <Editor key={letter.body} letter={letter} applicationId={applicationId} />
      ) : (
        letter.body && (
          <Card>
            <CardContent>
              <p className="max-w-prose text-sm leading-relaxed break-words whitespace-pre-wrap">{letter.body}</p>
            </CardContent>
          </Card>
        )
      )}
      <Section title="What the letter may rest on">
        <ul className="flex flex-col divide-y text-xs leading-relaxed text-muted-foreground">
          {letter.sources.map((source) => (
            <li key={source.id} className="py-2 break-words first:pt-0 last:pb-0">
              {LEVEL_LABELS[source.evidence_level] ?? source.evidence_level}: {source.text}
            </li>
          ))}
        </ul>
      </Section>
    </Page>
  );
}
