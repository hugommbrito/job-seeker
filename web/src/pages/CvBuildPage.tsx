import { ArrowLeftIcon } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { documentUrl } from "@/api/applications";
import {
  type CvBuild,
  type CvLine,
  type LineDecision,
  useChangeBuildHeader,
  useCvBuild,
  useDecideLine,
  useDiscardBuild,
  useRenderBuild,
} from "@/api/help";
import { useCanWrite } from "@/auth/user";
import { DetailsForm } from "@/components/cv/DetailsForm";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  BUILD_STATUS,
  LANGUAGE_LABELS,
  LEVEL_LABELS,
  LINE_PROBLEMS,
  MODEL_OUTCOMES,
  RENDER_PROBLEMS,
} from "@/lib/cv";

const CHOICES: { decision: LineDecision; label: string }[] = [
  { decision: "rewrite", label: "Use the rewrite" },
  { decision: "original", label: "Keep my words" },
  { decision: "drop", label: "Leave out" },
];

/** The source words against the proposal, word by word. Everything here is rendered as text. */
function Diff({ line }: { line: CvLine }) {
  return (
    <p aria-label="Changes" className="leading-relaxed">
      {line.diff.map((part, index) => {
        const key = `${index}-${part.op}`;
        if (part.op === "removed") {
          return (
            <del key={key} className="text-destructive line-through decoration-1">
              {part.text}{" "}
            </del>
          );
        }
        if (part.op === "added") {
          return (
            <ins key={key} className="rounded-sm bg-emerald-100 no-underline dark:bg-emerald-900/40">
              {part.text}{" "}
            </ins>
          );
        }
        return <span key={key}>{part.text} </span>;
      })}
    </p>
  );
}

function Line({ build, line, applicationId }: { build: CvBuild; line: CvLine; applicationId: number }) {
  const decide = useDecideLine(applicationId, build.id);
  const canWrite = useCanWrite();
  const editable = canWrite && build.status === "review";

  return (
    <li className="flex flex-col gap-2 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="secondary">{LEVEL_LABELS[line.evidence_level] ?? line.evidence_level}</Badge>
        {line.sources.length > 1 && <span>From {line.sources.length} of your bullets</span>}
        {line.dropped && <Badge variant="outline">Left out to fit two pages</Badge>}
      </div>
      <div className="flex flex-col gap-1 text-xs text-muted-foreground">
        {line.sources.map((source) => (
          <p key={source.id}>Your words: {source.text}</p>
        ))}
      </div>
      {line.proposed ? <Diff line={line} /> : <p className="text-muted-foreground">No rewrite proposed.</p>}
      {line.problems.length > 0 && (
        <ul className="flex flex-col gap-0.5 text-xs text-destructive">
          {line.problems.map((problem) => (
            <li key={problem}>{LINE_PROBLEMS[problem] ?? problem}</li>
          ))}
        </ul>
      )}
      {editable && (
        <div role="group" aria-label="Your choice" className="flex flex-wrap gap-1">
          {CHOICES.map(({ decision, label }) => (
            <Button
              key={decision}
              size="sm"
              variant={line.decision === decision ? "default" : "outline"}
              aria-pressed={line.decision === decision}
              disabled={decide.isPending || (decision === "rewrite" && !line.may_rewrite)}
              onClick={() => decide.mutate({ lineId: line.id, decision })}
            >
              {label}
            </Button>
          ))}
        </div>
      )}
      {!editable && line.decision !== "pending" && (
        <p className="text-xs">{CHOICES.find((choice) => choice.decision === line.decision)?.label}</p>
      )}
      {decide.isError && (
        <p role="alert" className="text-xs text-destructive">
          {decide.error.message}
        </p>
      )}
    </li>
  );
}

function Header({ build, applicationId }: { build: CvBuild; applicationId: number }) {
  const change = useChangeBuildHeader(applicationId, build.id);
  const [editing, setEditing] = useState(false);
  const canWrite = useCanWrite();
  const header = build.header;
  if (editing) {
    return (
      <DetailsForm
        formId="build-header"
        details={header}
        pending={change.isPending}
        error={change.error}
        submitLabel="Use for this CV"
        onSubmit={(value) => change.mutate(value, { onSuccess: () => setEditing(false) })}
      />
    );
  }
  const contact = [header.location, header.email, header.phone, ...(header.links ?? [])].filter(Boolean);
  return (
    <div className="flex flex-col gap-1 text-sm">
      <p className="font-medium">{header.name}</p>
      {header.headline && <p>{header.headline}</p>}
      {contact.length > 0 && <p className="text-muted-foreground">{contact.join(" | ")}</p>}
      {header.summary && <p className="whitespace-pre-wrap">{header.summary}</p>}
      {canWrite && build.status === "review" && (
        <div>
          <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
            Adjust for this CV
          </Button>
        </div>
      )}
    </div>
  );
}

export function CvBuildPage() {
  const params = useParams();
  const applicationId = Number(params.id);
  const buildId = Number(params.buildId);
  const query = useCvBuild(applicationId, buildId);
  const render = useRenderBuild(applicationId, buildId);
  const discard = useDiscardBuild(applicationId);
  const canWrite = useCanWrite();
  const navigate = useNavigate();

  if (query.isPending) return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  if (query.isError) {
    return (
      <p role="alert" className="p-4 text-sm">
        {query.error.message}
      </p>
    );
  }
  const build = query.data;
  const roles = [...new Set(build.lines.map((line) => line.role))];

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <Link
        to={`/applications/${applicationId}`}
        className="inline-flex items-center gap-1 text-sm text-muted-foreground"
      >
        <ArrowLeftIcon className="size-4" /> The application
      </Link>
      <div className="flex flex-col gap-1">
        <h1 className="font-heading text-xl font-semibold">Tailored CV</h1>
        <p className="text-sm text-muted-foreground">
          {LANGUAGE_LABELS[build.language] ?? build.language} · {BUILD_STATUS[build.status]}
          {build.track_name && ` · from your ${build.track_name} bullets`}
        </p>
      </div>
      {build.status === "drafting" && (
        <p role="status" className="text-sm">
          The model is proposing a rewrite of each line. This takes up to a minute or two.
        </p>
      )}
      {build.rewrite_outcome && (
        <p role="status" className="text-sm">
          {MODEL_OUTCOMES[build.rewrite_outcome] ?? "No rewrite was proposed."}
        </p>
      )}
      {build.status === "rendering" && (
        <p role="status" className="text-sm">
          Making the PDF and checking it…
        </p>
      )}
      {build.render_problems.length > 0 && (
        <ul role="alert" className="flex flex-col gap-1 text-sm text-destructive">
          {build.render_problems.map((problem) => (
            <li key={problem}>{RENDER_PROBLEMS[problem] ?? problem}</li>
          ))}
        </ul>
      )}
      {build.status === "final" && build.document_id !== null && (
        <Card>
          <CardContent className="flex flex-wrap items-center gap-2 pt-4 text-sm">
            <span>
              On file with the application: {build.pages} page(s), its text layer checked.
              {build.lines.some((line) => line.dropped) && " Some lines were left out to fit two pages; they are marked below."}
            </span>
            <a className="underline" href={documentUrl(applicationId, build.document_id)}>
              Download the PDF
            </a>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Above the experience</CardTitle>
        </CardHeader>
        <CardContent>
          <Header build={build} applicationId={applicationId} />
        </CardContent>
      </Card>
      {roles.map((role) => (
        <Card key={role}>
          <CardHeader>
            <CardTitle>{role}</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="flex flex-col gap-3">
              {build.lines
                .filter((line) => line.role === role)
                .map((line) => (
                  <Line key={line.id} build={build} line={line} applicationId={applicationId} />
                ))}
            </ul>
          </CardContent>
        </Card>
      ))}
      {canWrite && build.status === "review" && (
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={build.undecided > 0 || render.isPending} onClick={() => render.mutate()}>
            Make the PDF
          </Button>
          {build.undecided > 0 && (
            <span className="text-sm text-muted-foreground">{build.undecided} line(s) to decide first.</span>
          )}
          <Button
            variant="ghost"
            disabled={discard.isPending}
            onClick={() =>
              discard.mutate(build.id, { onSuccess: () => void navigate(`/applications/${applicationId}`) })
            }
          >
            Discard this CV
          </Button>
        </div>
      )}
      {render.isError && (
        <p role="alert" className="text-sm text-destructive">
          {render.error.message}
        </p>
      )}
    </div>
  );
}
