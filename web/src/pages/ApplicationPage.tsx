import { ChevronDownIcon, ExternalLinkIcon, FileTextIcon, ScaleIcon, Trash2Icon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  type ApplicationDetail,
  type TimelineEvent,
  useAddEvent,
  useApplication,
  useDeleteApplication,
  useDeleteEvent,
  useUpdateApplication,
} from "@/api/applications";
import { AnalysisSection } from "@/components/applications/AnalysisSection";
import { AnswersCard } from "@/components/applications/AnswersCard";
import { CvSection } from "@/components/applications/CvSection";
import { LetterSection } from "@/components/applications/LetterSection";
import { QuestionsSection } from "@/components/applications/QuestionsSection";
import { ApplicationFields } from "@/components/applications/ApplicationFields";
import { ContactsSection } from "@/components/applications/ContactsSection";
import { DocumentsSection } from "@/components/applications/DocumentsSection";
import { MoveMenu } from "@/components/applications/MoveMenu";
import { StatusBadge } from "@/components/applications/StatusBadge";
import { useCanWrite } from "@/auth/user";
import { BackLink, Page, PageHeader, Section } from "@/components/layout/Page";
import { ErrorAlert, FormError, PageLoading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { daysUntil, formatDay, todayIso } from "@/lib/dates";
import { type ApplicationDraft, EMPTY_DRAFT } from "@/lib/draft";
import {
  isOutcome,
  isStage,
  OUTCOME_LABELS,
  STAGE_LABELS,
  WAITING_ON_EMPLOYER,
} from "@/lib/stages";
import { type Tone, TONE_DOTS } from "@/lib/tones";
import { cn } from "@/lib/utils";


/** The dot each kind of event gets on the timeline; its words say the same. */
const EVENT_TONES: Record<TimelineEvent["kind"], Tone> = {
  created: "neutral",
  stage_changed: "brand",
  closed: "neutral",
  reopened: "brand",
  interview: "info",
  note: "neutral",
};

function describe(event: TimelineEvent): string {
  const payload = event.payload as Record<string, string | undefined>;
  // A change written by approving an email's proposal says so.
  const via = payload.via === "email" ? ", from an email you approved" : "";
  switch (event.kind) {
    case "created":
      return `Added${payload.stage && isStage(payload.stage) ? ` as ${STAGE_LABELS[payload.stage]}` : ""}`;
    case "stage_changed":
      return payload.to && isStage(payload.to) ? `Moved to ${STAGE_LABELS[payload.to]}${via}` : "Moved";
    case "closed":
      return payload.outcome && isOutcome(payload.outcome)
        ? `Closed as ${OUTCOME_LABELS[payload.outcome]}${via}`
        : "Closed";
    case "reopened":
      return "Reopened";
    case "interview":
      return "Interview";
    case "note":
      return "Note";
  }
}

function DecisionClock({ application }: { application: ApplicationDetail }) {
  if (!application.last_interview_at || !application.decision_due_at) return null;
  const waiting = application.outcome === null && WAITING_ON_EMPLOYER.has(application.stage);
  const days = daysUntil(application.decision_due_at);
  const overdue = waiting && days < 0;
  return (
    <div
      className={cn(
        "flex gap-3 rounded-xl border bg-card p-4 text-sm shadow-xs",
        overdue && "border-destructive/25 bg-destructive/5",
      )}
    >
      <span
        className={cn(
          "flex size-8 shrink-0 items-center justify-center rounded-lg bg-info/10 text-info dark:bg-info/15",
          overdue && "bg-destructive/10 text-destructive dark:bg-destructive/15",
        )}
      >
        <ScaleIcon className="size-4" aria-hidden="true" />
      </span>
      <div className="flex min-w-0 flex-col gap-1 leading-relaxed">
        <p>
          Last interview on {formatDay(application.last_interview_at)}. In Ontario, an employer with
          25 or more employees must say whether a decision has been made by{" "}
          <strong className="font-semibold">{formatDay(application.decision_due_at)}</strong>.
        </p>
        {waiting && (
          <p className={days < 0 ? "font-medium text-destructive" : "text-muted-foreground"}>
            {days < 0
              ? `${-days} day${days === -1 ? "" : "s"} past that date.`
              : days === 0
                ? "That is today."
                : `${days} day${days === 1 ? "" : "s"} left.`}
          </p>
        )}
      </div>
    </div>
  );
}

function toDraft(application: ApplicationDetail): ApplicationDraft {
  return {
    ...EMPTY_DRAFT,
    company_name: application.company_name,
    role_title: application.role_title,
    stage: application.stage,
    posting_url: application.posting_url,
    location: application.location,
    source: application.source,
    applied_at: application.applied_at ?? "",
    next_action: application.next_action,
    next_action_due: application.next_action_due ?? "",
    notes: application.notes,
  };
}

function Details({ application }: { application: ApplicationDetail }) {
  const canWrite = useCanWrite();
  const update = useUpdateApplication(application.id);
  const [draft, setDraft] = useState<ApplicationDraft | null>(null);

  function save(event: FormEvent) {
    event.preventDefault();
    if (!draft) return;
    update.mutate(
      {
        company_name: draft.company_name,
        role_title: draft.role_title,
        posting_url: draft.posting_url,
        location: draft.location,
        source: draft.source,
        notes: draft.notes,
        applied_at: draft.applied_at || null,
        next_action: draft.next_action,
        next_action_due: draft.next_action_due || null,
      },
      { onSuccess: () => setDraft(null) },
    );
  }

  if (draft) {
    return (
      <Section title="Details">
        <form onSubmit={save} className="flex flex-col gap-4">
          <ApplicationFields value={draft} onChange={setDraft} pastFields={false} stageField={false} />
          {update.isError && <FormError>{update.error.message}</FormError>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={update.isPending}>
              {update.isPending ? "Saving…" : "Save"}
            </Button>
            <Button type="button" variant="outline" onClick={() => setDraft(null)}>
              Cancel
            </Button>
          </div>
        </form>
      </Section>
    );
  }

  const rows: [string, React.ReactNode][] = [
    ["Location", application.location],
    ["Found through", application.source],
    ["Applied on", formatDay(application.applied_at)],
    [
      "Next action",
      application.next_action || application.next_action_due
        ? `${application.next_action}${application.next_action_due ? ` (by ${formatDay(application.next_action_due)})` : ""}`
        : "",
    ],
  ];
  const shown = rows.filter(([, value]) => value);

  return (
    <Section
      title="Details"
      actions={
        canWrite && (
          <Button variant="outline" size="sm" onClick={() => setDraft(toDraft(application))}>
            Edit details
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-4 text-sm">
        {shown.length > 0 && (
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
            {shown.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="min-w-0 break-words">{value}</dd>
              </div>
            ))}
          </dl>
        )}
        {application.posting_url && (
          <a
            href={application.posting_url}
            target="_blank"
            rel="noopener noreferrer"
            className="link inline-flex w-fit items-center gap-1 break-all"
          >
            Posting <ExternalLinkIcon className="size-3.5" aria-hidden="true" />
          </a>
        )}
        {application.notes && (
          <p className="rounded-lg bg-muted/60 px-3 py-2.5 leading-relaxed break-words whitespace-pre-wrap dark:bg-muted/40">
            {application.notes}
          </p>
        )}
      </div>
    </Section>
  );
}

function AddToTimeline({ applicationId }: { applicationId: number }) {
  const add = useAddEvent(applicationId);
  const [kind, setKind] = useState<"note" | "interview">("note");
  const [day, setDay] = useState(todayIso());
  const [text, setText] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate(
      { kind, occurred_on: day || null, text },
      {
        onSuccess: () => {
          setText("");
          setDay(todayIso());
        },
      },
    );
  }

  return (
    <form
      onSubmit={submit}
      className="flex flex-col gap-3 rounded-lg border bg-muted/40 p-3 dark:bg-muted/20"
    >
      <div className="grid grid-cols-2 gap-3 sm:flex">
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="event-kind" className="text-xs">
            Add
          </Label>
          <NativeSelect
            id="event-kind"
            className="w-full bg-card sm:w-36"
            value={kind}
            onChange={(event) => setKind(event.target.value === "interview" ? "interview" : "note")}
          >
            <NativeSelectOption value="note">Note</NativeSelectOption>
            <NativeSelectOption value="interview">Interview</NativeSelectOption>
          </NativeSelect>
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="event-day" className="text-xs">
            Date
          </Label>
          <Input
            id="event-day"
            type="date"
            required
            className="bg-card sm:w-44"
            value={day}
            onChange={(event) => setDay(event.target.value)}
          />
        </div>
      </div>
      <Label htmlFor="event-text" className="sr-only">
        Details
      </Label>
      <Textarea
        id="event-text"
        rows={2}
        maxLength={5000}
        className="bg-card"
        placeholder={kind === "interview" ? "Who, what kind of interview…" : "What happened"}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      {add.isError && <FormError>{add.error.message}</FormError>}
      <div>
        <Button type="submit" size="sm" disabled={add.isPending}>
          Add to timeline
        </Button>
      </div>
    </form>
  );
}

function Timeline({ application }: { application: ApplicationDetail }) {
  const canWrite = useCanWrite();
  const remove = useDeleteEvent(application.id);
  return (
    <div className="flex flex-col gap-5">
      {canWrite && <AddToTimeline applicationId={application.id} />}
      <ol className="flex flex-col">
        {application.events.map((event) => (
          <li key={event.id} className="group/event relative flex flex-col gap-1 pb-5 pl-6 text-sm last:pb-0">
            {/* The line runs from this dot to the next one; the last event has none below it. */}
            <span
              aria-hidden="true"
              className="absolute top-2.5 -bottom-2.5 left-[4.5px] w-px bg-border group-last/event:hidden"
            />
            <span
              aria-hidden="true"
              className={cn(
                "absolute top-[5px] left-0 size-2.5 rounded-full ring-4 ring-card",
                TONE_DOTS[EVENT_TONES[event.kind]],
              )}
            />
            <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
              <span className="font-medium">{describe(event)}</span>
              <span className="text-xs text-muted-foreground tabular-nums">
                {formatDay(event.occurred_on)}
              </span>
              {event.proposal_id != null && (
                <Link to={`/inbox/${event.proposal_id}`} className="link text-xs">
                  See the email
                </Link>
              )}
              {canWrite && event.editable && (
                <Button
                  variant="ghost"
                  size="icon-xs"
                  className="-my-1 ml-auto text-muted-foreground hover:text-destructive"
                  aria-label={`Delete this ${event.kind}`}
                  onClick={() => remove.mutate(event.id)}
                >
                  <Trash2Icon />
                </Button>
              )}
            </span>
            {event.text && (
              <p className="leading-relaxed break-words whitespace-pre-wrap text-foreground/80">
                {event.text}
              </p>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}

function PostingSnapshot({ application }: { application: ApplicationDetail }) {
  const snapshot = application.posting_snapshot as Record<string, unknown>;
  const description = typeof snapshot.description === "string" ? snapshot.description : "";
  if (!description) return null;
  return (
    <details className="group/posting rounded-xl border bg-card text-sm shadow-xs">
      <summary className="flex cursor-pointer list-none items-center gap-2.5 rounded-xl px-4 py-3.5 font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <FileTextIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        The posting, as it was saved
        <ChevronDownIcon
          className="ml-auto size-4 shrink-0 text-muted-foreground transition-transform group-open/posting:rotate-180"
          aria-hidden="true"
        />
      </summary>
      {/* Posting text is untrusted: it is rendered as text, never as markup. */}
      <p className="border-t px-4 py-4 leading-relaxed break-words whitespace-pre-wrap">{description}</p>
    </details>
  );
}

function DeleteButton({ application }: { application: ApplicationDetail }) {
  const remove = useDeleteApplication();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="text-destructive hover:bg-destructive/10 hover:text-destructive"
        onClick={() => setConfirming(true)}
      >
        <Trash2Icon aria-hidden="true" /> Delete
      </Button>
      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this application?</DialogTitle>
            <DialogDescription>
              {application.company_name}, {application.role_title}, and its whole timeline. This
              cannot be undone. To keep it but take it off the board, close it instead.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirming(false)}>
              Keep it
            </Button>
            <Button
              variant="destructive"
              disabled={remove.isPending}
              onClick={() =>
                remove.mutate(application.id, { onSuccess: () => void navigate("/board") })
              }
            >
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

export function ApplicationPage() {
  const params = useParams();
  const id = Number(params.id);
  const application = useApplication(id);
  const canWrite = useCanWrite();

  if (application.isPending) {
    return <PageLoading />;
  }
  if (application.isError) {
    return (
      <Page width="narrow">
        <ErrorAlert>{application.error.message}</ErrorAlert>
        <BackLink to="/board">Back to the board</BackLink>
      </Page>
    );
  }

  const data = application.data;
  return (
    // Narrow for reading; from the widest screens up, a side column for the people and files.
    <Page width="narrow" className="xl:max-w-6xl">
      <PageHeader
        back={{ to: "/board", label: "Board" }}
        title={data.company_name}
        description={<p className="break-words">{data.role_title}</p>}
        meta={<StatusBadge stage={data.stage} outcome={data.outcome} />}
        actions={
          canWrite && (
            <>
              <MoveMenu application={data} variant="outline" />
              <DeleteButton application={data} />
            </>
          )
        }
      />
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <DecisionClock application={data} />
          <Details application={data} />
          <PostingSnapshot application={data} />
          <Section title="The posting against your bank">
            <AnalysisSection application={data} />
          </Section>
          <CvSection application={data} />
          <LetterSection application={data} />
          <QuestionsSection application={data} />
          <Section title="Screening answers">
            <AnswersCard
              language={String((data.posting_snapshot as Record<string, unknown>).language ?? "en").slice(0, 2)}
            />
          </Section>
          <Section title="Timeline">
            <Timeline application={data} />
          </Section>
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <Section title="Contacts">
            <ContactsSection application={data} />
          </Section>
          <Section title="Documents sent">
            <DocumentsSection application={data} />
          </Section>
        </div>
      </div>
    </Page>
  );
}
