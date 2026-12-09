import {
  ArchiveIcon,
  CornerDownRightIcon,
  InboxIcon,
  type LucideIcon,
  MailCheckIcon,
  MailIcon,
} from "lucide-react";
import { Link, useSearchParams } from "react-router";

import { type Proposal, type ProposalStatus, useInboxCounts, useProposals } from "@/api/mail";
import { SegmentedTabs } from "@/components/common/SegmentedTabs";
import { Tag } from "@/components/common/Tag";
import { AuthTag } from "@/components/mail/AuthTag";
import { Page, PageHeader } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, Loading } from "@/components/layout/States";
import { formatInstant } from "@/lib/dates";
import { changeText, inboxList, inboxQuery, linkText, proposalTitle, suggestedMove } from "@/lib/mail";

const VIEWS: { status: ProposalStatus; label: string; empty: string; why?: string; icon: LucideIcon }[] = [
  {
    status: "pending",
    label: "Waiting for you",
    empty: "Nothing to decide",
    why: "Replies from employers show up here once your mailbox is read.",
    icon: InboxIcon,
  },
  { status: "approved", label: "Approved", empty: "Nothing approved yet", icon: MailCheckIcon },
  { status: "dismissed", label: "Dismissed", empty: "Nothing dismissed", icon: ArchiveIcon },
];

function Row({ proposal, list }: { proposal: Proposal; list: ProposalStatus }) {
  const change = changeText(proposal.change);
  const move = suggestedMove(proposal);
  return (
    <li>
      <Link
        to={`/inbox/${proposal.id}${inboxQuery(list)}`}
        className="flex flex-col gap-2 rounded-xl border bg-card p-4 text-sm shadow-xs transition-[box-shadow,border-color] outline-none hover:border-primary/30 hover:shadow-md focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <span className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
          <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            {move && (
              <Tag
                tone={move.tone}
                title={move.inert ? "Suggested, but the application is already there" : "Suggested move"}
              >
                <span className="sr-only">Suggested move: </span>
                {move.label}
              </Tag>
            )}
            <span className="font-medium break-words">{proposalTitle(proposal)}</span>
            <AuthTag authentication={proposal.message.authentication} />
          </span>
          {proposal.message.sent_at && (
            <time dateTime={proposal.message.sent_at} className="shrink-0 text-xs text-muted-foreground tabular-nums">
              {formatInstant(proposal.message.sent_at)}
            </time>
          )}
        </span>
        <span className="flex min-w-0 items-center gap-2 text-muted-foreground">
          <MailIcon className="size-4 shrink-0" aria-hidden="true" />
          <span className="truncate" title={proposal.message.subject || undefined}>
            {proposal.message.subject || "(no subject)"}
          </span>
        </span>
        <span className="flex items-start gap-2 rounded-lg bg-muted/60 px-3 py-2 dark:bg-muted/40">
          <CornerDownRightIcon className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
          <span>
            {linkText(proposal)}
            {change && `. ${change}.`}
          </span>
        </span>
      </Link>
    </li>
  );
}

export function InboxPage() {
  // The list is in the address, so an email opened from it can lead back to the same list.
  const [params, setParams] = useSearchParams();
  const status = inboxList(params.get("status"));
  const proposals = useProposals(status);
  const counts = useInboxCounts();
  const view = VIEWS.find((entry) => entry.status === status);

  return (
    <Page>
      <PageHeader
        title="Inbox"
        description="What each email from an employer would change on your board. Nothing changes until you approve it."
        meta={
          counts.data &&
          counts.data.unread > 0 && (
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <MailIcon className="size-3.5" aria-hidden="true" />
              {counts.data.unread} more {counts.data.unread === 1 ? "email is" : "emails are"} waiting
              to be read.
            </p>
          )
        }
      />
      <SegmentedTabs
        value={status}
        onChange={(next) =>
          setParams(next === "pending" ? {} : { status: next }, { replace: true })
        }
        options={VIEWS.map((entry) => ({
          value: entry.status,
          label: `${entry.label}${entry.status === "pending" && counts.data ? ` (${counts.data.pending})` : ""}`,
        }))}
      />
      {proposals.isError && <ErrorAlert>{proposals.error.message}</ErrorAlert>}
      {proposals.isPending && <Loading />}
      {proposals.data && proposals.data.length === 0 && view && (
        <EmptyState icon={view.icon} title={view.empty}>
          {view.why}
        </EmptyState>
      )}
      {proposals.data && proposals.data.length > 0 && (
        <ul className="flex flex-col gap-3">
          {proposals.data.map((proposal) => (
            <Row key={proposal.id} proposal={proposal} list={status} />
          ))}
        </ul>
      )}
    </Page>
  );
}
