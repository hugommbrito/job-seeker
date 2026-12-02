import { ArrowLeftIcon } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { documentUrl } from "@/api/applications";
import {
  type CoverLetter,
  useCoverLetter,
  useEditCoverLetter,
  useRenderCoverLetter,
} from "@/api/help";
import { useCanWrite } from "@/auth/user";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
    <div className="flex flex-col gap-3 text-sm">
      <Label htmlFor="letter-body">The letter, between the greeting and the sign-off</Label>
      <Textarea id="letter-body" rows={14} value={body} onChange={(event) => setBody(event.target.value)} />
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" disabled={!unsaved || edit.isPending} onClick={() => edit.mutate(body)}>
          Save and check again
        </Button>
        {unsaved && <span className="text-muted-foreground">Save to check your changes.</span>}
      </div>
      {letter.flags.length > 0 && !unsaved && (
        <div className="flex items-start gap-2">
          <Checkbox
            id="letter-acknowledged"
            checked={acknowledged}
            onCheckedChange={(value) => setAcknowledged(value === true)}
          />
          <Label htmlFor="letter-acknowledged" className="font-normal">
            I have read each flagged sentence and stand by it as written.
          </Label>
        </div>
      )}
      <div>
        <Button
          disabled={unsaved || render.isPending || !letter.body.trim() || (letter.flags.length > 0 && !acknowledged)}
          onClick={() => render.mutate(acknowledged)}
        >
          Make the PDF
        </Button>
      </div>
      {(edit.isError || render.isError) && (
        <p role="alert" className="text-destructive">
          {(edit.error ?? render.error)?.message}
        </p>
      )}
    </div>
  );
}

export function CoverLetterPage() {
  const params = useParams();
  const applicationId = Number(params.id);
  const letterId = Number(params.letterId);
  const query = useCoverLetter(applicationId, letterId);
  const canWrite = useCanWrite();

  if (query.isPending) return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  if (query.isError) {
    return (
      <p role="alert" className="p-4 text-sm">
        {query.error.message}
      </p>
    );
  }
  const letter = query.data;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <Link to={`/applications/${applicationId}`} className="inline-flex items-center gap-1 text-sm text-muted-foreground">
        <ArrowLeftIcon className="size-4" /> The application
      </Link>
      <div className="flex flex-col gap-1">
        <h1 className="font-heading text-xl font-semibold">Cover letter</h1>
        <p className="text-sm text-muted-foreground">
          {LANGUAGE_LABELS[letter.language] ?? letter.language} · {BUILD_STATUS[letter.status]}
        </p>
      </div>
      {letter.status === "drafting" && (
        <p role="status" className="text-sm">
          The model is drafting the letter. This takes up to a minute or two.
        </p>
      )}
      {letter.outcome && (
        <p role="status" className="text-sm">
          {LETTER_OUTCOMES[letter.outcome] ?? "No draft was made: write the letter here."}
        </p>
      )}
      {letter.status === "rendering" && (
        <p role="status" className="text-sm">
          Making the PDF and checking it…
        </p>
      )}
      {letter.render_problems.length > 0 && (
        <ul role="alert" className="flex flex-col gap-1 text-sm text-destructive">
          {letter.render_problems.map((problem) => (
            <li key={problem}>
              {problem === "too_long"
                ? "The letter runs past one page. Shorten it."
                : (RENDER_PROBLEMS[problem] ?? problem)}
            </li>
          ))}
        </ul>
      )}
      {letter.status === "final" && letter.document_id !== null && (
        <Card>
          <CardContent className="flex flex-wrap items-center gap-2 pt-4 text-sm">
            <span>On file with the application, one page, its text layer checked.</span>
            <a className="underline" href={documentUrl(applicationId, letter.document_id)}>
              Download the PDF
            </a>
          </CardContent>
        </Card>
      )}
      {letter.flags.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Sentences to look at</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="flex flex-col gap-2 text-sm">
              {letter.flags.map((flag) => (
                <li key={flag.sentence}>
                  {/* The draft's words: rendered as text. */}
                  <p>“{flag.sentence}”</p>
                  <p className="text-xs text-destructive">
                    {flag.problems.map((problem) => LINE_PROBLEMS[problem] ?? problem).join(" ")}
                  </p>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
      {canWrite && letter.status === "review" ? (
        <Editor key={letter.body} letter={letter} applicationId={applicationId} />
      ) : (
        letter.body && <p className="whitespace-pre-wrap text-sm">{letter.body}</p>
      )}
      <Card>
        <CardHeader>
          <CardTitle>What the letter may rest on</CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="flex flex-col gap-1 text-xs text-muted-foreground">
            {letter.sources.map((source) => (
              <li key={source.id}>
                {LEVEL_LABELS[source.evidence_level] ?? source.evidence_level}: {source.text}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
