import { useState } from "react";
import { Link } from "react-router";

import { type Proposal, type ProposalStatus, useInboxCounts, useProposals } from "@/api/mail";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatInstant } from "@/lib/dates";
import { authSummary, changeText, linkText, proposalTitle } from "@/lib/mail";

const VIEWS: { status: ProposalStatus; label: string; empty: string }[] = [
  {
    status: "pending",
    label: "Waiting for you",
    empty: "Nothing to decide. Replies from employers show up here once your mailbox is read.",
  },
  { status: "approved", label: "Approved", empty: "Nothing approved yet." },
  { status: "dismissed", label: "Dismissed", empty: "Nothing dismissed." },
];

function Row({ proposal }: { proposal: Proposal }) {
  const auth = authSummary(proposal.message.authentication);
  const change = changeText(proposal.change);
  return (
    <li>
      <Link
        to={`/inbox/${proposal.id}`}
        className="flex flex-col gap-1 rounded-lg border p-3 text-sm hover:bg-muted"
      >
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{proposalTitle(proposal)}</span>
          <Badge variant={auth.trusted ? "secondary" : "outline"}>{auth.text}</Badge>
        </span>
        <span className="text-muted-foreground">
          {proposal.message.subject || "(no subject)"}
          {proposal.message.sent_at && ` · ${formatInstant(proposal.message.sent_at)}`}
        </span>
        <span>
          {linkText(proposal)}
          {change && `. ${change}.`}
        </span>
      </Link>
    </li>
  );
}

export function InboxPage() {
  const [status, setStatus] = useState<ProposalStatus>("pending");
  const proposals = useProposals(status);
  const counts = useInboxCounts();
  const empty = VIEWS.find((entry) => entry.status === status)?.empty;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <div className="flex flex-col gap-1">
        <h1 className="font-heading text-lg font-semibold">Inbox</h1>
        <p className="text-sm text-muted-foreground">
          What each email from an employer would change on your board. Nothing changes until you
          approve it.
        </p>
        {counts.data && counts.data.unread > 0 && (
          <p className="text-sm text-muted-foreground">
            {counts.data.unread} more {counts.data.unread === 1 ? "email is" : "emails are"} waiting
            to be read.
          </p>
        )}
      </div>
      <div role="tablist" className="flex flex-wrap gap-2">
        {VIEWS.map((entry) => (
          <Button
            key={entry.status}
            role="tab"
            size="sm"
            variant={entry.status === status ? "default" : "outline"}
            aria-selected={entry.status === status}
            onClick={() => setStatus(entry.status)}
          >
            {entry.label}
            {entry.status === "pending" && counts.data ? ` (${counts.data.pending})` : ""}
          </Button>
        ))}
      </div>
      {proposals.isError && (
        <p role="alert" className="text-sm text-destructive">
          {proposals.error.message}
        </p>
      )}
      {proposals.isPending && <p className="text-sm text-muted-foreground">Loading…</p>}
      {proposals.data && proposals.data.length === 0 && (
        <p className="text-sm text-muted-foreground">{empty}</p>
      )}
      {proposals.data && proposals.data.length > 0 && (
        <ul className="flex flex-col gap-2">
          {proposals.data.map((proposal) => (
            <Row key={proposal.id} proposal={proposal} />
          ))}
        </ul>
      )}
    </div>
  );
}
