import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router";

import { useApplications } from "@/api/applications";
import {
  type ProposalDetail,
  useApproveProposal,
  useDismissProposal,
  useProposal,
} from "@/api/mail";
import { useCanWrite } from "@/auth/user";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { formatDay, formatInstant } from "@/lib/dates";
import { ADMITTED, authSummary, changeFor, changeText, linkText, proposalTitle, WHY } from "@/lib/mail";
import { isStage, STAGE_LABELS } from "@/lib/stages";

const NEW_CARD = "new";
const WHAT: Record<string, string> = {
  interview: "Interview",
  deadline: "Deadline",
  start: "Start",
  other: "Date",
};

function Quote({ text }: { text: string }) {
  if (!text) return null;
  return <blockquote className="border-l-2 pl-3 text-muted-foreground">“{text}”</blockquote>;
}

/** What the model read, with the email's own words for each finding. */
function Reading({ proposal }: { proposal: ProposalDetail }) {
  const reading = proposal.reading;
  if (!reading || reading.status !== "read") {
    const why =
      reading?.not_evaluated === "too_large"
        ? "It is too large to fetch, so only its sender, subject and date are known."
        : "The model could not read it. Decide from the text below.";
    return <p className="text-sm text-muted-foreground">{why}</p>;
  }
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p>
        <span className="font-medium">{reading.kind_label}</span>
        {reading.confidence && <span className="text-muted-foreground"> · {reading.confidence} confidence</span>}
      </p>
      <Quote text={reading.kind_quote} />
      {reading.company && (
        <p>
          Employer: {reading.company} <Quote text={reading.company_quote} />
        </p>
      )}
      {reading.role && (
        <p>
          Role: {reading.role} <Quote text={reading.role_quote} />
        </p>
      )}
      {reading.dates.length > 0 && (
        <ul className="flex flex-col gap-1">
          {reading.dates.map((entry) => (
            <li key={`${entry.what}-${entry.date}-${entry.time ?? ""}`}>
              {WHAT[entry.what] ?? "Date"}:{" "}
              {formatDay(entry.date)}
              {entry.time && ` ${entry.time}`}
              {entry.timezone && ` ${entry.timezone}`} <Quote text={entry.quote} />
            </li>
          ))}
        </ul>
      )}
      {reading.issues.length > 0 && (
        <p className="text-muted-foreground">
          Left out, because the email does not say it in so many words: {reading.issues.join(", ")}.
        </p>
      )}
    </div>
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
    <form onSubmit={submit} className="flex flex-col gap-3 rounded-lg border p-3 text-sm">
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium">Which application is it about?</legend>
        {known.map((application) => {
          const candidate = proposal.candidates.find((entry) => entry.application.id === application.id);
          return (
            <label key={application.id} className="flex items-start gap-2">
              <input
                type="radio"
                name="application"
                value={application.id}
                checked={choice === String(application.id)}
                onChange={() => setChoice(String(application.id))}
              />
              <span>
                {application.company_name}, {application.role_title}
                {isStage(application.stage) && ` (${STAGE_LABELS[application.stage]}${application.outcome ? ", closed" : ""})`}
                {candidate && candidate.why.length > 0 && (
                  <span className="text-muted-foreground"> · {candidate.why.map((why) => WHY[why] ?? why).join(", ")}</span>
                )}
              </span>
            </label>
          );
        })}
        <label className="flex items-start gap-2">
          <input
            type="radio"
            name="application"
            value={NEW_CARD}
            checked={choice === NEW_CARD}
            onChange={() => setChoice(NEW_CARD)}
          />
          <span>A new card, for an application made elsewhere</span>
        </label>
        {choice === NEW_CARD && (
          <div className="grid gap-2 pl-6 sm:grid-cols-2">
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
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="proposal-other">Another application</Label>
            <NativeSelect
              id="proposal-other"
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
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={applyChange} onChange={(event) => setApplyChange(event.target.checked)} />
          {changeText(change)}
        </label>
      )}
      {choice !== "" && choice !== NEW_CARD && !changeText(change) && (
        <p className="text-muted-foreground">The email is attached to the card; nothing else changes.</p>
      )}
      {asksForInterview && (
        <div className="flex flex-col gap-1.5">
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
          <p className="text-muted-foreground">
            Only a date you enter or pick here is recorded. It starts the 45-day clock.
          </p>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={!choice || approve.isPending}>
          Approve
        </Button>
        <Button type="button" variant="ghost" size="sm" disabled={dismiss.isPending} onClick={() => dismiss.mutate()}>
          Dismiss
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-destructive">
          {error.message}
        </p>
      )}
    </form>
  );
}

function Outcome({ proposal }: { proposal: ProposalDetail }) {
  if (proposal.status === "dismissed") return <p className="text-sm text-muted-foreground">You dismissed this.</p>;
  const id = proposal.result.application_id;
  return (
    <p className="text-sm">
      Approved.{" "}
      {typeof id === "number" && (
        <Link className="underline" to={`/applications/${id}`}>
          Open the card
        </Link>
      )}
    </p>
  );
}

export function ProposalPage() {
  const { id } = useParams();
  const proposal = useProposal(Number(id));
  const canWrite = useCanWrite();

  if (proposal.isPending) return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  if (proposal.isError) {
    return (
      <p role="alert" className="p-4 text-sm">
        {proposal.error.message}
      </p>
    );
  }
  const data = proposal.data;
  const auth = authSummary(data.message.authentication);
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <Link to="/inbox" className="text-sm underline">
        Back to the inbox
      </Link>
      <div className="flex flex-col gap-1">
        <h1 className="font-heading text-lg font-semibold">{proposalTitle(data)}</h1>
        <p className="text-sm">{linkText(data)}</p>
      </div>
      <div className="flex flex-col gap-1 text-sm">
        <p>
          From {data.message.from_name ? `${data.message.from_name} <${data.message.from_address}>` : data.message.from_address}
          {data.message.sent_at && `, ${formatInstant(data.message.sent_at)}`}
        </p>
        <p>Subject: {data.message.subject || "(no subject)"}</p>
        <p className="flex flex-wrap items-center gap-2">
          <Badge variant={auth.trusted ? "secondary" : "outline"}>{auth.text}</Badge>
          {data.message.authentication.by && (
            <span className="text-muted-foreground">as checked by {data.message.authentication.by}</span>
          )}
        </p>
        <p className="text-muted-foreground">
          Read because it comes from {ADMITTED[data.message.admitted_because] ?? "a sender on your list"}.
        </p>
      </div>
      <Reading proposal={data} />
      {data.status === "pending" ? canWrite && <Decision proposal={data} /> : <Outcome proposal={data} />}
      <section className="flex flex-col gap-1">
        <h2 className="text-sm font-medium">The email</h2>
        {/* Untrusted text, rendered as text: nothing in it is a link or markup here. */}
        <div className="whitespace-pre-wrap break-words rounded-md border p-3 text-sm">
          {data.text || "(no text)"}
        </div>
        {data.truncated && <p className="text-xs text-muted-foreground">The rest of this email was cut.</p>}
      </section>
    </div>
  );
}
