import {
  CheckIcon,
  CircleAlertIcon,
  DownloadIcon,
  FileCheckIcon,
} from "lucide-react";
import { Fragment, useState } from "react";
import { useNavigate, useParams } from "react-router";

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
import { Tag } from "@/components/common/Tag";
import { DetailsForm } from "@/components/cv/DetailsForm";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { Callout, ErrorAlert, FormError, PageLoading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import {
  BUILD_STATUS,
  LANGUAGE_LABELS,
  LEVEL_LABELS,
  LINE_PROBLEMS,
  MODEL_OUTCOMES,
  RENDER_PROBLEMS,
} from "@/lib/cv";
import type { Tone } from "@/lib/tones";

const CHOICES: { decision: LineDecision; label: string }[] = [
  { decision: "rewrite", label: "Use the rewrite" },
  { decision: "original", label: "Keep my words" },
  { decision: "drop", label: "Leave out" },
];

/** The evidence a line inherits, from doing the work down to overseeing it; the word says it. */
const LEVEL_TONES: Record<string, Tone> = {
  hands_on: "success",
  led: "info",
  supervised: "neutral",
};

/** The source words against the proposal, word by word. Everything here is rendered as text. */
function Diff({ line }: { line: CvLine }) {
  return (
    <p aria-label="Changes" className="leading-7">
      {line.diff.map((part, index) => {
        const key = `${index}-${part.op}`;
        if (part.op === "removed") {
          return (
            <Fragment key={key}>
              <del className="rounded-sm bg-destructive/10 px-0.5 text-destructive line-through decoration-1 dark:bg-destructive/15">
                {part.text}
              </del>{" "}
            </Fragment>
          );
        }
        if (part.op === "added") {
          return (
            <Fragment key={key}>
              <ins className="rounded-sm bg-success/15 px-0.5 text-foreground no-underline dark:bg-success/20">
                {part.text}
              </ins>{" "}
            </Fragment>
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
    <li className="flex flex-col gap-3 rounded-xl border bg-card p-4 text-sm shadow-xs">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Tag tone={LEVEL_TONES[line.evidence_level] ?? "neutral"}>
          {LEVEL_LABELS[line.evidence_level] ?? line.evidence_level}
        </Tag>
        {line.sources.length > 1 && <span>From {line.sources.length} of your bullets</span>}
        {line.dropped && <Tag tone="warning">Left out to fit two pages</Tag>}
      </div>
      <div className="flex flex-col gap-1 border-l-2 pl-3 text-xs leading-relaxed text-muted-foreground">
        {line.sources.map((source) => (
          <p key={source.id} className="break-words">
            Your words: {source.text}
          </p>
        ))}
      </div>
      {line.proposed ? <Diff line={line} /> : <p className="text-muted-foreground">No rewrite proposed.</p>}
      {line.problems.length > 0 && (
        <ul className="flex flex-col gap-1 rounded-lg bg-destructive/5 px-3 py-2 text-xs text-destructive dark:bg-destructive/10">
          {line.problems.map((problem) => (
            <li key={problem} className="flex items-start gap-1.5">
              <CircleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
              {LINE_PROBLEMS[problem] ?? problem}
            </li>
          ))}
        </ul>
      )}
      {editable && (
        <div role="group" aria-label="Your choice" className="flex flex-wrap gap-1.5 border-t pt-3">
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
        <p className="flex items-center gap-1.5 border-t pt-3 text-xs text-muted-foreground">
          <CheckIcon className="size-3.5 shrink-0" aria-hidden="true" />
          {CHOICES.find((choice) => choice.decision === line.decision)?.label}
        </p>
      )}
      {decide.isError && <FormError className="text-xs">{decide.error.message}</FormError>}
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
      <Section title="Above the experience">
        <DetailsForm
          formId="build-header"
          details={header}
          pending={change.isPending}
          error={change.error}
          submitLabel="Use for this CV"
          onSubmit={(value) => change.mutate(value, { onSuccess: () => setEditing(false) })}
        />
      </Section>
    );
  }
  const contact = [header.location, header.email, header.phone, ...(header.links ?? [])].filter(Boolean);
  return (
    <Section
      title="Above the experience"
      actions={
        canWrite &&
        build.status === "review" && (
          <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
            Adjust for this CV
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-1 text-sm">
        <p className="font-heading text-base font-semibold">{header.name}</p>
        {header.headline && <p className="text-foreground/80">{header.headline}</p>}
        {contact.length > 0 && <p className="text-xs break-words text-muted-foreground">{contact.join(" | ")}</p>}
        {header.summary && <p className="mt-2 leading-relaxed whitespace-pre-wrap">{header.summary}</p>}
      </div>
    </Section>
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

  if (query.isPending) return <PageLoading />;
  if (query.isError) {
    return (
      <Page width="narrow">
        <ErrorAlert>{query.error.message}</ErrorAlert>
      </Page>
    );
  }
  const build = query.data;
  const roles = [...new Set(build.lines.map((line) => line.role))];

  return (
    <Page width="narrow">
      <PageHeader
        back={{ to: `/applications/${applicationId}`, label: "The application" }}
        title="Tailored CV"
        description={
          <p>
            {LANGUAGE_LABELS[build.language] ?? build.language} · {BUILD_STATUS[build.status]}
            {build.track_name && ` · from your ${build.track_name} bullets`}
          </p>
        }
      />
      {build.status === "drafting" && (
        <Callout role="status" tone="info" busy>The model is proposing a rewrite of each line. This takes up to a minute or two.</Callout>
      )}
      {build.rewrite_outcome && (
        <Callout role="status" tone="info">{MODEL_OUTCOMES[build.rewrite_outcome] ?? "No rewrite was proposed."}</Callout>
      )}
      {build.status === "rendering" && <Callout role="status" tone="info" busy>Making the PDF and checking it…</Callout>}
      {build.render_problems.length > 0 && (
        <ul
          role="alert"
          className="flex flex-col gap-1.5 rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2.5 text-sm text-destructive"
        >
          {build.render_problems.map((problem) => (
            <li key={problem} className="flex items-start gap-2">
              <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              {RENDER_PROBLEMS[problem] ?? problem}
            </li>
          ))}
        </ul>
      )}
      {build.status === "final" && build.document_id !== null && (
        <div className="flex items-start gap-3 rounded-xl border border-success/25 bg-success/5 p-4 text-sm sm:items-center dark:bg-success/10">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-success/10 text-success dark:bg-success/15">
            <FileCheckIcon className="size-4" aria-hidden="true" />
          </span>
          <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-center">
            <span className="min-w-0 flex-1 leading-relaxed">
              On file with the application: {build.pages} page(s), its text layer checked.
              {build.lines.some((line) => line.dropped) && " Some lines were left out to fit two pages; they are marked below."}
            </span>
            <Button asChild variant="outline" size="sm" className="w-fit">
              <a href={documentUrl(applicationId, build.document_id)}>
                <DownloadIcon aria-hidden="true" />
                Download the PDF
              </a>
            </Button>
          </div>
        </div>
      )}
      <Header build={build} applicationId={applicationId} />
      {roles.map((role) => (
        <section key={role} className="flex flex-col gap-3">
          <h2 className="font-heading text-base font-semibold tracking-tight break-words">{role}</h2>
          <ul className="flex flex-col gap-3">
            {build.lines
              .filter((line) => line.role === role)
              .map((line) => (
                <Line key={line.id} build={build} line={line} applicationId={applicationId} />
              ))}
          </ul>
        </section>
      ))}
      {canWrite && build.status === "review" && (
        // Kept in view from a tablet up, so the count left to decide stays beside the button.
        <div className="z-10 flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 shadow-xs sm:sticky sm:bottom-4 sm:shadow-md">
          <Button disabled={build.undecided > 0 || render.isPending} onClick={() => render.mutate()}>
            Make the PDF
          </Button>
          {build.undecided > 0 && (
            <span className="text-sm text-muted-foreground">{build.undecided} line(s) to decide first.</span>
          )}
          <Button
            variant="ghost"
            className="ml-auto text-destructive hover:bg-destructive/10 hover:text-destructive"
            disabled={discard.isPending}
            onClick={() =>
              discard.mutate(build.id, { onSuccess: () => void navigate(`/applications/${applicationId}`) })
            }
          >
            Discard this CV
          </Button>
          {/* In the bar, beside the button that failed: below the page it would be out of sight. */}
          {render.isError && <FormError className="w-full">{render.error.message}</FormError>}
        </div>
      )}
      {render.isError && !(canWrite && build.status === "review") && (
        <ErrorAlert>{render.error.message}</ErrorAlert>
      )}
    </Page>
  );
}
