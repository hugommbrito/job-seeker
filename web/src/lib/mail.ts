import type { Proposal, ProposalStatus } from "@/api/mail";
import { isOutcome, isStage, OUTCOME_LABELS, STAGE_LABELS, STAGES } from "@/lib/stages";
import { OUTCOME_TONES, STAGE_TONES, type Tone } from "@/lib/tones";

type Authentication = Proposal["message"]["authentication"];

const LISTS: readonly ProposalStatus[] = ["pending", "approved", "dismissed"];

/**
 * Which of the inbox's lists a page is showing or was opened from, kept in the address as
 * `?status=`, so an email can step to its neighbours in that list and lead back to it. Without
 * one (a link from the digest, a notification or a card) it is the list waiting for a decision.
 */
export function inboxList(value: string | null): ProposalStatus {
  return LISTS.find((status) => status === value) ?? "pending";
}

/** The address's query for `list`: nothing for the default one. */
export function inboxQuery(list: ProposalStatus): string {
  return list === "pending" ? "" : `?status=${list}`;
}

/** What the person's own mail provider found when the message arrived. */
export function authSummary(auth: Authentication): { text: string; trusted: boolean } {
  if (!auth.by) return { text: "No signature check recorded", trusted: false };
  if (auth.dkim === "pass" && auth.dmarc === "pass") {
    return { text: "DKIM and DMARC pass", trusted: true };
  }
  return { text: `DKIM ${auth.dkim || "none"}, DMARC ${auth.dmarc || "none"}`, trusted: false };
}

/** Why a sender's mail is read at all. */
export const ADMITTED: Record<string, string> = {
  ats: "an application system",
  scheduling: "an interview scheduler",
  assessment: "a test site",
  job_board: "a job board's application confirmations",
  application: "a company you applied to",
  watchlist: "a company you follow",
  approved: "a sender you approved",
};

/** Why an application was offered as the one a message is about. */
export const WHY: Record<string, string> = {
  sender: "written from this company",
  company: "names this company",
  company_similar: "names a company like this one",
  role: "names this role",
};

type ApplicationLike = { stage: string; outcome?: string | null };

/** What approving would do to this application: the server's rule, for the form. Never a
 * stage backwards, and nothing to a closed application. */
export function changeFor(
  application: ApplicationLike,
  targetStage: string,
  targetOutcome: string,
): { stage?: string; outcome?: string } {
  if (application.outcome) return {};
  if (targetOutcome) return { outcome: targetOutcome };
  if (targetStage && isStage(targetStage) && isStage(application.stage)) {
    if (STAGES.indexOf(application.stage) < STAGES.indexOf(targetStage)) return { stage: targetStage };
  }
  return {};
}

export function changeText(change: { stage?: string; outcome?: string }): string {
  if (change.outcome && isOutcome(change.outcome)) return `Close it as ${OUTCOME_LABELS[change.outcome]}`;
  if (change.stage && isStage(change.stage)) return `Move it to ${STAGE_LABELS[change.stage]}`;
  return "";
}

/** The move the email suggests, for the inbox's chip. In tone only when approving would make
 * it: a pending suggestion its application is already past (or closed to) reads as neutral. */
export function suggestedMove(proposal: Proposal): { label: string; tone: Tone; inert: boolean } | null {
  const { target_outcome: outcome, target_stage: stage } = proposal;
  const inert =
    proposal.status === "pending" && proposal.application !== null && Object.keys(proposal.change).length === 0;
  if (outcome && isOutcome(outcome)) {
    return { label: OUTCOME_LABELS[outcome], tone: inert ? "neutral" : OUTCOME_TONES[outcome], inert };
  }
  if (stage && isStage(stage)) {
    return { label: STAGE_LABELS[stage], tone: inert ? "neutral" : STAGE_TONES[stage], inert };
  }
  return null;
}

/** The line under a message in the inbox: who it is from, by what the reading found. */
export function proposalTitle(proposal: Proposal): string {
  const reading = proposal.reading;
  const who = reading?.company || proposal.message.from_name || proposal.message.from_address;
  if (!reading || reading.status !== "read") {
    return `${proposal.message.too_large ? "Too large to read" : "Not read"}: ${who}`;
  }
  return `${reading.kind_label}: ${who}`;
}

export function linkText(proposal: Proposal): string {
  if (proposal.application) {
    return `About ${proposal.application.company_name}, ${proposal.application.role_title}`;
  }
  if (proposal.link === "ambiguous") return "Several applications fit: pick one";
  if (proposal.reading?.kind && proposal.reading.kind !== "other") {
    return "No application on your board: a new card is proposed";
  }
  return "Not about an application on your board";
}
