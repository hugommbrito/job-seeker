import {
  ArchiveIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CircleCheckIcon,
  EyeOffIcon,
  type LucideIcon,
  ScanTextIcon,
} from "lucide-react";
import { Fragment, type FormEvent, type ReactNode, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import { useApplications } from "@/api/applications";
import {
  type Proposal,
  type ProposalDetail,
  useApproveProposal,
  useDismissProposal,
  useProposal,
  useProposals,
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
import {
  ADMITTED,
  changeFor,
  changeText,
  inboxList,
  inboxQuery,
  linkText,
  proposalTitle,
  WHY,
} from "@/lib/mail";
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
          <ScanTextIcon className="size-4 text-muted-foreground" aria-hidden="true" />
          <span className="font-heading text-base font-semibold">{reading.kind_label}</span>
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

function Decision({
  proposal,
  onDecided,
}: {
  proposal: ProposalDetail;
  /** Called once the server has recorded the decision, with the email as it now stands. */
  onDecided: (decided: Proposal) => void;
}) {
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
    approve.mutate(
      {
        application_id: choice && choice !== NEW_CARD ? Number(choice) : null,
        create: choice === NEW_CARD,
        apply_change: applyChange,
        interview_on: interviewOn || null,
        company_name: choice === NEW_CARD ? company : "",
        role_title: choice === NEW_CARD ? role : "",
      },
      { onSuccess: onDecided },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5 rounded-xl border bg-card p-4 text-sm shadow-xs">
      <fieldset className="flex min-w-0 flex-col gap-2">
        <legend className="mb-3 font-heading text-base font-semibold">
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
        <Button type="button" variant="ghost" size="lg" disabled={dismiss.isPending} onClick={() => dismiss.mutate(undefined, { onSuccess: onDecided })}>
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

/** The decision just made on the email before this one, carried here in the history entry. */
type Decided = { title: string; status: Proposal["status"]; applicationId: number | null };

function DecidedNote({ decided }: { decided: Decided }) {
  const approved = decided.status === "approved";
  const Icon = approved ? CircleCheckIcon : ArchiveIcon;
  return (
    <p
      role="status"
      className={cn(
        "flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border px-3 py-2 text-sm",
        approved ? "border-success/25 bg-success/5 dark:bg-success/10" : "bg-muted/40",
      )}
    >
      <Icon className={cn("size-4 shrink-0", approved ? "text-success" : "text-muted-foreground")} aria-hidden="true" />
      <span className="min-w-0 break-words">
        {approved ? "Approved" : "Dismissed"}: {decided.title}.
      </span>
      {approved && decided.applicationId !== null && (
        <Link className="link" to={`/applications/${decided.applicationId}`}>
          Open the card
        </Link>
      )}
    </p>
  );
}

function Step({ to, label, icon: Icon }: { to: string | null; label: string; icon: LucideIcon }) {
  const icon = <Icon aria-hidden="true" />;
  if (to === null) {
    return (
      <Button variant="outline" size="icon-sm" disabled aria-label={label}>
        {icon}
      </Button>
    );
  }
  return (
    <Button asChild variant="outline" size="icon-sm">
      <Link to={to} aria-label={label}>
        {icon}
      </Link>
    </Button>
  );
}

/** Steps to the email before or after this one in the list it was opened from. */
function Pager({ ids, index, query }: { ids: number[]; index: number; query: string }) {
  const at = (position: number) => (position >= 0 && position < ids.length ? `/inbox/${ids[position]}${query}` : null);
  return (
    <nav aria-label="Emails in this list" className="flex items-center gap-1">
      <Step to={at(index - 1)} label="Previous email" icon={ChevronLeftIcon} />
      <span className="px-1.5 text-xs text-muted-foreground tabular-nums">
        {index + 1} of {ids.length}
      </span>
      <Step to={at(index + 1)} label="Next email" icon={ChevronRightIcon} />
    </nav>
  );
}

export function ProposalPage() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const list = inboxList(params.get("status"));
  const query = inboxQuery(list);
  const proposal = useProposal(Number(id));
  const queue = useProposals(list);
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const decided = (useLocation().state as { decided?: Decided } | null)?.decided;

  const ids = queue.data?.map((entry) => entry.id) ?? [];
  const index = ids.indexOf(Number(id));

  // Straight on to the next email that waits, so a run of them is decided without going back
  // to the list. `ids` is the list as it was when the button was pressed, still holding this
  // one; at its end, the one before it is next. With none left, the page stays and shows the
  // outcome.
  function onDecided(result: Proposal) {
    const after = index >= 0 ? (ids[index + 1] ?? ids[index - 1]) : undefined;
    if (after === undefined) return;
    const applicationId = result.result.application_id;
    navigate(`/inbox/${after}${query}`, {
      state: {
        decided: {
          title: proposalTitle(result),
          status: result.status,
          applicationId: typeof applicationId === "number" ? applicationId : null,
        } satisfies Decided,
      },
    });
  }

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
      {decided && <DecidedNote decided={decided} />}
      <PageHeader
        back={{ to: `/inbox${query}`, label: "Back to the inbox" }}
        title={proposalTitle(data)}
        description={<p className="text-foreground">{linkText(data)}</p>}
        actions={index >= 0 && <Pager ids={ids} index={index} query={query} />}
      />
      <Envelope proposal={data} />
      <Reading proposal={data} />
      {data.status === "pending" ? (
        // Keyed, so the next email starts its own choices rather than this one's.
        canWrite && <Decision key={data.id} proposal={data} onDecided={onDecided} />
      ) : (
        <Outcome proposal={data} />
      )}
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
