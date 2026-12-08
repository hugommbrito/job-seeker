import {
  CheckIcon,
  CircleAlertIcon,
  DownloadIcon,
  FileCheckIcon,
  PlusIcon,
  XIcon,
} from "lucide-react";
import { Fragment, useState } from "react";
import { useNavigate, useParams } from "react-router";

import { documentUrl } from "@/api/applications";
import {
  type CvBuild,
  type CvDiffPart,
  type CvLine,
  type LineDecision,
  useChangeBuildHeader,
  useChangeBuildSkills,
  useCvBuild,
  useDecideLine,
  useDecideSummary,
  useDiscardBuild,
  useRenderBuild,
} from "@/api/help";
import { useCanWrite } from "@/auth/user";
import { Evidence } from "@/components/common/Evidence";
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
  SUMMARY_PROBLEMS,
} from "@/lib/cv";
import { LEVEL_FILLS } from "@/lib/evidence";

const CHOICES: { decision: LineDecision; label: string }[] = [
  { decision: "rewrite", label: "Use the rewrite" },
  { decision: "original", label: "Keep my words" },
  { decision: "drop", label: "Leave out" },
];

/** The person's words against the proposal, word by word. Everything here is rendered as text. */
function Diff({ parts }: { parts: CvDiffPart[] }) {
  return (
    <p aria-label="Changes" className="leading-7">
      {parts.map((part, index) => {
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

function Problems({ problems, words }: { problems: string[]; words: Record<string, string> }) {
  if (problems.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1 rounded-lg bg-destructive/5 px-3 py-2 text-xs text-destructive dark:bg-destructive/10">
      {problems.map((problem) => (
        <li key={problem} className="flex items-start gap-1.5">
          <CircleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
          {words[problem] ?? problem}
        </li>
      ))}
    </ul>
  );
}

/** The three choices on a proposal, or the one made once the CV is no longer in review. */
function Choices({
  current,
  editable,
  mayRewrite,
  pending,
  withOwnWords = true,
  onDecide,
}: {
  current: string;
  editable: boolean;
  mayRewrite: boolean;
  pending: boolean;
  // Without words of the person's own, keeping them would be the same as leaving it out.
  withOwnWords?: boolean;
  onDecide: (decision: LineDecision) => void;
}) {
  if (!editable) {
    if (current === "pending") return null;
    return (
      <p className="flex items-center gap-1.5 border-t pt-3 text-xs text-muted-foreground">
        <CheckIcon className="size-3.5 shrink-0" aria-hidden="true" />
        {CHOICES.find((choice) => choice.decision === current)?.label}
      </p>
    );
  }
  return (
    <div role="group" aria-label="Your choice" className="flex flex-wrap gap-1.5 border-t pt-3">
      {CHOICES.filter(({ decision }) => withOwnWords || decision !== "original").map(({ decision, label }) => (
        <Button
          key={decision}
          size="sm"
          variant={current === decision ? "default" : "outline"}
          aria-pressed={current === decision}
          disabled={pending || (decision === "rewrite" && !mayRewrite)}
          onClick={() => onDecide(decision)}
        >
          {label}
        </Button>
      ))}
    </div>
  );
}

function Line({ build, line, applicationId }: { build: CvBuild; line: CvLine; applicationId: number }) {
  const decide = useDecideLine(applicationId, build.id);
  const canWrite = useCanWrite();
  const editable = canWrite && build.status === "review";

  return (
    <li className="flex flex-col gap-3 rounded-xl border bg-card p-4 text-sm shadow-xs">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {/* The evidence a line inherits, from doing the work down to overseeing it. */}
        <Evidence fill={LEVEL_FILLS[line.evidence_level] ?? "unknown"}>
          {LEVEL_LABELS[line.evidence_level] ?? line.evidence_level}
        </Evidence>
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
      {line.proposed ? <Diff parts={line.diff} /> : <p className="text-muted-foreground">No rewrite proposed.</p>}
      <Problems problems={line.problems} words={LINE_PROBLEMS} />
      <Choices
        current={line.decision}
        editable={editable}
        mayRewrite={line.may_rewrite}
        pending={decide.isPending}
        onDecide={(decision) => decide.mutate({ lineId: line.id, decision })}
      />
      {decide.isError && <FormError className="text-xs">{decide.error.message}</FormError>}
    </li>
  );
}

/** The writer's summary against the person's own: chosen like a line. */
function SummaryProposal({ build, applicationId }: { build: CvBuild; applicationId: number }) {
  const decide = useDecideSummary(applicationId, build.id);
  const canWrite = useCanWrite();
  const editable = canWrite && build.status === "review";
  const summary = build.summary;
  const own = build.header.summary ?? "";
  const bullets = [
    ...new Map(summary.sentences.flatMap((sentence) => sentence.sources).map((source) => [source.id, source])).values(),
  ];
  return (
    <Section
      title="Summary"
      description="Proposed for this posting from your own words above the experience and the bullets it names."
    >
      <div className="flex flex-col gap-3 text-sm">
        <div className="flex flex-col gap-1 border-l-2 pl-3 text-xs leading-relaxed text-muted-foreground">
          <p className="break-words">
            {own ? `Your words: ${own}` : "You have no summary of your own; Adjust for this CV adds one."}
          </p>
          {bullets.length > 0 && (
            <details>
              <summary className="cursor-pointer">Rests on {bullets.length} of your bullets</summary>
              <ul className="mt-1 flex flex-col gap-1">
                {bullets.map((source) => (
                  <li key={source.id} className="break-words">
                    {source.text}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
        <Diff parts={summary.diff} />
        <Problems problems={summary.problems} words={SUMMARY_PROBLEMS} />
        <Choices
          current={summary.decision}
          editable={editable}
          mayRewrite={summary.may_rewrite}
          pending={decide.isPending}
          withOwnWords={Boolean(own)}
          onDecide={(decision) => decide.mutate(decision)}
        />
        {decide.isError && <FormError className="text-xs">{decide.error.message}</FormError>}
      </div>
    </Section>
  );
}

/** The skills line: the writer's pick, in its order, each removable; the rest can be added. */
function SkillsLine({ build, applicationId }: { build: CvBuild; applicationId: number }) {
  const change = useChangeBuildSkills(applicationId, build.id);
  const canWrite = useCanWrite();
  const editable = canWrite && build.status === "review";
  const chosen = build.skills.filter((skill) => skill.chosen);
  const others = build.skills.filter((skill) => !skill.chosen);
  const names = chosen.map((skill) => skill.name);
  return (
    <Section title="Skills" description="Only skills your bullets are tagged with, the ones this posting looks for first.">
      <div className="flex flex-col gap-4 text-sm">
        {chosen.length === 0 && <p className="text-muted-foreground">No skill on the line.</p>}
        {chosen.length > 0 && (
          <ul aria-label="On the skills line" className="flex flex-wrap gap-1.5">
            {chosen.map((skill) => (
              <li key={skill.name}>
                {editable ? (
                  <Button
                    size="xs"
                    variant="secondary"
                    className={skill.on_kept_line ? undefined : "text-muted-foreground line-through"}
                    aria-label={`Remove ${skill.name}`}
                    disabled={change.isPending}
                    onClick={() => change.mutate(names.filter((name) => name !== skill.name))}
                  >
                    {skill.name}
                    <XIcon data-icon="inline-end" aria-hidden="true" />
                  </Button>
                ) : (
                  <Tag className={skill.on_kept_line ? undefined : "line-through"}>{skill.name}</Tag>
                )}
              </li>
            ))}
          </ul>
        )}
        {chosen.some((skill) => !skill.on_kept_line) && (
          <p className="text-xs text-muted-foreground">
            A skill struck through is only on lines you left out, so the PDF will not list it.
          </p>
        )}
        {editable && others.length > 0 && (
          <div className="flex flex-col gap-2 border-t pt-3">
            <p className="text-xs text-muted-foreground">Also on your bullets</p>
            <ul aria-label="Also on your bullets" className="flex flex-wrap gap-1.5">
              {others.map((skill) => (
                <li key={skill.name}>
                  <Button
                    size="xs"
                    variant="outline"
                    aria-label={`Add ${skill.name}`}
                    disabled={change.isPending}
                    onClick={() => change.mutate([...names, skill.name])}
                  >
                    <PlusIcon data-icon="inline-start" aria-hidden="true" />
                    {skill.name}
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {change.isError && <FormError className="text-xs">{change.error.message}</FormError>}
      </div>
    </Section>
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
        {/* With a proposal, the person's summary is shown beside it instead. */}
        {header.summary && !build.summary.proposed && <p className="mt-2 leading-relaxed">{header.summary}</p>}
      </div>
    </Section>
  );
}

function leftToDecide(build: CvBuild): string {
  const lines = build.lines.filter((line) => line.decision === "pending").length;
  if (build.summary.decision !== "pending") return `${lines} line(s) to decide first.`;
  return lines > 0 ? `The summary and ${lines} line(s) to decide first.` : "The summary to choose first.";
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
      {build.summary.proposed && <SummaryProposal build={build} applicationId={applicationId} />}
      {roles.map((role) => (
        <section key={role} className="flex flex-col gap-3">
          <h2 className="font-heading text-base font-semibold break-words">{role}</h2>
          <ul className="flex flex-col gap-3">
            {build.lines
              .filter((line) => line.role === role)
              .map((line) => (
                <Line key={line.id} build={build} line={line} applicationId={applicationId} />
              ))}
          </ul>
        </section>
      ))}
      {build.skills.length > 0 && <SkillsLine build={build} applicationId={applicationId} />}
      {canWrite && build.status === "review" && (
        // Kept in view from a tablet up, so the count left to decide stays beside the button.
        <div className="z-10 flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 shadow-xs sm:sticky sm:bottom-4 sm:shadow-md">
          <Button disabled={build.undecided > 0 || render.isPending} onClick={() => render.mutate()}>
            Make the PDF
          </Button>
          {build.undecided > 0 && <span className="text-sm text-muted-foreground">{leftToDecide(build)}</span>}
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
