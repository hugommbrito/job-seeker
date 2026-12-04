import {
  ArchiveIcon,
  CheckIcon,
  CircleCheckIcon,
  EyeOffIcon,
  SparklesIcon,
} from "lucide-react";
import { Fragment, type FormEvent, type ReactNode, useState } from "react";
import { Link, useParams } from "react-router";

import { useApplications } from "@/api/applications";
import {
  type ProposalDetail,
  useApproveProposal,
  useDismissProposal,
  useProposal,
} from "@/api/mail";
import { useCanWrite } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { AuthTag } from "@/components/mail/AuthTag";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { ErrorAlert, FormError, PageLoading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { formatDay, formatInstant } from "@/lib/dates";
import { ADMITTED, changeFor, changeText, linkText, proposalTitle, WHY } from "@/lib/mail";
import { isStage, STAGE_LABELS } from "@/lib/stages";
import { cn } from "@/lib/utils";

const NEW_CARD = "new";
/** One option of the decision: the whole row is the target, and the chosen one is tinted. */
const CHOICE =
  "flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors hover:bg-muted/50 has-checked:border-primary/40 has-checked:bg-accent/60 has-focus-visible:ring-3 has-focus-visible:ring-ring/50";
const RADIO = "mt-0.5 size-4 shrink-0 accent-primary outline-none";
const WHAT: Record<string, string> = {
  interview: "Interview",
  deadline: "Deadline",
  start: "Start",
  other: "Date",
};

/** A raised block of the page: the email's facts, the model's reading, the decision. */
function Panel({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("rounded-xl border bg-card p-4 text-sm shadow-xs", className)}>{children}</div>;
}

function Quote({ text }: { text: string }) {
  if (!text) return null;
  return (
    <blockquote className="border-l-2 border-primary/30 pl-3 leading-relaxed break-words text-muted-foreground">
      “{text}”
    </blockquote>
  );
}

/** Who sent it, when, and why it was read at all: the facts to weigh before deciding. */
function Envelope({ proposal }: { proposal: ProposalDetail }) {
  const message = proposal.message;
  return (
    <Panel className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <dl className="grid min-w-0 flex-1 basis-80 grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5">
          <dt className="text-muted-foreground">From</dt>
          <dd className="[overflow-wrap:anywhere]">
            {message.from_name ? `${message.from_name} <${message.from_address}>` : message.from_address}
          </dd>
          <dt className="text-muted-foreground">Subject</dt>
          <dd className="font-medium break-words">{message.subject || "(no subject)"}</dd>
        </dl>
        {message.sent_at && (
          <time dateTime={message.sent_at} className="text-xs text-muted-foreground tabular-nums">
            {formatInstant(message.sent_at)}
          </time>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t pt-4 text-xs text-muted-foreground">
        <AuthTag authentication={message.authentication} />
        {message.authentication.by && <span>as checked by {message.authentication.by}</span>}
        <span>Read because it comes from {ADMITTED[message.admitted_because] ?? "a sender on your list"}.</span>
      </div>
    </Panel>
  );
}

/** What the model read, with the email's own words for each finding. */
function Reading({ proposal }: { proposal: ProposalDetail }) {
  const reading = proposal.reading;
  if (!reading || reading.status !== "read") {
    const why =
      reading?.not_evaluated === "too_large"
        ? "It is too large to fetch, so only its sender, subject and date are known."
        : "The model could not read it. Decide from the text below.";
    return (
      <Panel className="flex items-start gap-3">
        <EyeOffIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <p className="text-muted-foreground">{why}</p>
      </Panel>
    );
  }
  return (
    <Panel className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <p className="flex flex-wrap items-center gap-2">
          <SparklesIcon className="size-4 text-primary" aria-hidden="true" />
          <span className="font-heading text-base font-semibold tracking-tight">{reading.kind_label}</span>
          {reading.confidence && <Tag>{reading.confidence} confidence</Tag>}
        </p>
        <Quote text={reading.kind_quote} />
      </div>
      {(reading.company || reading.role || reading.dates.length > 0) && (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-3 border-t pt-4">
          {reading.company && (
            <>
              <dt className="text-muted-foreground">Employer</dt>
              <dd className="flex flex-col gap-1">
                <span className="font-medium">{reading.company}</span>
                <Quote text={reading.company_quote} />
              </dd>
            </>
          )}
          {reading.role && (
            <>
              <dt className="text-muted-foreground">Role</dt>
              <dd className="flex flex-col gap-1">
                <span className="font-medium">{reading.role}</span>
                <Quote text={reading.role_quote} />
              </dd>
            </>
          )}
          {reading.dates.map((entry) => (
            <Fragment key={`${entry.what}-${entry.date}-${entry.time ?? ""}`}>
              <dt className="text-muted-foreground">{WHAT[entry.what] ?? "Date"}</dt>
              <dd className="flex flex-col gap-1">
                <span className="font-medium tabular-nums">
                  {formatDay(entry.date)}
                  {entry.time && ` ${entry.time}`}
                  {entry.timezone && ` ${entry.timezone}`}
                </span>
                <Quote text={entry.quote} />
              </dd>
            </Fragment>
          ))}
        </dl>
      )}
      {reading.issues.length > 0 && (
        <p className="text-xs leading-relaxed text-muted-foreground">
          Left out, because the email does not say it in so many words: {reading.issues.join(", ")}.
        </p>
      )}
    </Panel>
  );
}

function Decision({ proposal }: { proposal: ProposalDetail }) {
  const approve = useApproveProposal(proposal.id);
  const dismiss = useDismissProposal(proposal.id);
  const applications = useApplications();
  const reading = proposal.reading;
  const startingChoice = proposal.application
    ? String(proposal.application.id)
    : proposal.link === "none" && reading?.kind && reading.kind !== "other"
      ? NEW_CARD
      : "";
  const [choice, setChoice] = useState(startingChoice);
  const [applyChange, setApplyChange] = useState(true);
  const [interviewOn, setInterviewOn] = useState("");
  const [company, setCompany] = useState(reading?.company ?? "");
  const [role, setRole] = useState(reading?.role ?? "");

  const known = [
    ...(proposal.application ? [proposal.application] : []),
    ...proposal.candidates
      .map((candidate) => candidate.application)
      .filter((application) => application.id !== proposal.application?.id),
  ];
  const others = (applications.data ?? []).filter(
    (application) => !known.some((entry) => entry.id === application.id),
  );
  const selected =
    known.find((entry) => String(entry.id) === choice) ??
    others.find((entry) => String(entry.id) === choice);
  const change = selected ? changeFor(selected, proposal.target_stage, proposal.target_outcome) : {};
  const proposedInterviews = reading?.dates.filter((entry) => entry.what === "interview") ?? [];
  const asksForInterview = proposal.target_stage === "interviews" || proposedInterviews.length > 0;
  const error = approve.error ?? dismiss.error;

  function submit(event: FormEvent) {
    event.preventDefault();
    approve.mutate({
      application_id: choice && choice !== NEW_CARD ? Number(choice) : null,
      create: choice === NEW_CARD,
      apply_change: applyChange,
      interview_on: interviewOn || null,
      company_name: choice === NEW_CARD ? company : "",
      role_title: choice === NEW_CARD ? role : "",
    });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5 rounded-xl border bg-card p-4 text-sm shadow-xs">
      <fieldset className="flex min-w-0 flex-col gap-2">
        <legend className="mb-3 font-heading text-base font-semibold tracking-tight">
          Which application is it about?
        </legend>
        {known.map((application) => {
          const candidate = proposal.candidates.find((entry) => entry.application.id === application.id);
          return (
            <label key={application.id} className={CHOICE}>
              <input
                type="radio"
                name="application"
                className={RADIO}
                value={application.id}
                checked={choice === String(application.id)}
                onChange={() => setChoice(String(application.id))}
              />
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="font-medium">
                  {application.company_name}, {application.role_title}
                  {isStage(application.stage) && (
                    <span className="font-normal text-muted-foreground">
                      {` (${STAGE_LABELS[application.stage]}${application.outcome ? ", closed" : ""})`}
                    </span>
                  )}
                </span>
                {candidate && candidate.why.length > 0 && (
                  <span className="text-xs text-muted-foreground">
                    {candidate.why.map((why) => WHY[why] ?? why).join(", ")}
                  </span>
                )}
              </span>
            </label>
          );
        })}
        <label className={CHOICE}>
          <input
            type="radio"
            name="application"
            className={RADIO}
            value={NEW_CARD}
            checked={choice === NEW_CARD}
            onChange={() => setChoice(NEW_CARD)}
          />
          <span className="font-medium">A new card, for an application made elsewhere</span>
        </label>
        {choice === NEW_CARD && (
          <div className="grid gap-4 py-2 pl-7 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="proposal-company">Company</Label>
              <Input id="proposal-company" value={company} onChange={(event) => setCompany(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="proposal-role">Role</Label>
              <Input id="proposal-role" value={role} onChange={(event) => setRole(event.target.value)} />
            </div>
          </div>
        )}
        {others.length > 0 && (
          <div className="flex flex-col gap-1.5 pt-2">
            <Label htmlFor="proposal-other">Another application</Label>
            <NativeSelect
              id="proposal-other"
              className="w-full sm:max-w-sm"
              value={others.some((entry) => String(entry.id) === choice) ? choice : ""}
              onChange={(event) => setChoice(event.target.value)}
            >
              <NativeSelectOption value="">Pick one…</NativeSelectOption>
              {others.map((application) => (
                <NativeSelectOption key={application.id} value={String(application.id)}>
                  {application.company_name}, {application.role_title}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
        )}
      </fieldset>
      {choice !== NEW_CARD && changeText(change) && (
        <label className={cn(CHOICE, "items-center font-medium")}>
          <input
            type="checkbox"
            className="size-4 shrink-0 accent-primary"
            checked={applyChange}
            onChange={(event) => setApplyChange(event.target.checked)}
          />
          {changeText(change)}
        </label>
      )}
      {choice !== "" && choice !== NEW_CARD && !changeText(change) && (
        <p className="text-muted-foreground">The email is attached to the card; nothing else changes.</p>
      )}
      {asksForInterview && (
        <div className="flex flex-col gap-2">
          <Label htmlFor="proposal-interview">Interview date, if you have one</Label>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              id="proposal-interview"
              type="date"
              className="w-auto"
              value={interviewOn}
              onChange={(event) => setInterviewOn(event.target.value)}
            />
            {proposedInterviews.map((entry) => (
              <Button key={entry.date} type="button" variant="outline" size="sm" onClick={() => setInterviewOn(entry.date)}>
                Use {formatDay(entry.date)}
              </Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            Only a date you enter or pick here is recorded. It starts the 45-day clock.
          </p>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2 border-t pt-4">
        <Button type="submit" size="lg" className="px-4" disabled={!choice || approve.isPending}>
          <CheckIcon aria-hidden="true" />
          Approve
        </Button>
        <Button type="button" variant="ghost" size="lg" disabled={dismiss.isPending} onClick={() => dismiss.mutate()}>
          Dismiss
        </Button>
      </div>
      {error && <FormError>{error.message}</FormError>}
    </form>
  );
}

function Outcome({ proposal }: { proposal: ProposalDetail }) {
  if (proposal.status === "dismissed") {
    return (
      <Panel className="flex items-center gap-3">
        <ArchiveIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <p className="text-muted-foreground">You dismissed this.</p>
      </Panel>
    );
  }
  const id = proposal.result.application_id;
  return (
    <Panel className="flex items-center gap-3 border-success/25 bg-success/5 dark:bg-success/10">
      <CircleCheckIcon className="size-4 shrink-0 text-success" aria-hidden="true" />
      <p>
        Approved.{" "}
        {typeof id === "number" && (
          <Link className="link" to={`/applications/${id}`}>
            Open the card
          </Link>
        )}
      </p>
    </Panel>
  );
}

export function ProposalPage() {
  const { id } = useParams();
  const proposal = useProposal(Number(id));
  const canWrite = useCanWrite();

  if (proposal.isPending) return <PageLoading />;
  if (proposal.isError) {
    return (
      <Page width="narrow">
        <ErrorAlert>{proposal.error.message}</ErrorAlert>
      </Page>
    );
  }
  const data = proposal.data;
  return (
    <Page width="narrow">
      <PageHeader
        back={{ to: "/inbox", label: "Back to the inbox" }}
        title={proposalTitle(data)}
        description={<p className="text-foreground">{linkText(data)}</p>}
      />
      <Envelope proposal={data} />
      <Reading proposal={data} />
      {data.status === "pending" ? canWrite && <Decision proposal={data} /> : <Outcome proposal={data} />}
      <Section title="The email" contentClassName="flex flex-col gap-2">
        {/* Untrusted text, rendered as text: nothing in it is a link or markup here. */}
        <div className="rounded-lg border bg-muted/40 p-4 text-sm leading-relaxed break-words whitespace-pre-wrap dark:bg-muted/20">
          {data.text || "(no text)"}
        </div>
        {data.truncated && <p className="text-xs text-muted-foreground">The rest of this email was cut.</p>}
      </Section>
    </Page>
  );
}
