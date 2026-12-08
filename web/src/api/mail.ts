import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type MailSetup = components["schemas"]["MailSetupOut"];
export type MailProvider = components["schemas"]["ProviderOut"];
export type MailAccount = components["schemas"]["MailAccountOut"];
export type MailAccountInput = components["schemas"]["MailAccountIn"];
export type MailAccountChange = components["schemas"]["MailAccountPatch"];

const SETUP_KEY = ["mail", "setup"] as const;
const ACCOUNTS_KEY = ["mail", "accounts"] as const;

export function useMailSetup() {
  return useQuery({
    queryKey: SETUP_KEY,
    queryFn: async (): Promise<MailSetup> => {
      const { data, error, response } = await api.GET("/api/mail/setup");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load email reading."));
      return data;
    },
  });
}

/** The connected mailboxes. Polls while one waits for the mail reader's first login. */
export function useMailAccounts() {
  return useQuery({
    queryKey: ACCOUNTS_KEY,
    queryFn: async (): Promise<MailAccount[]> => {
      const { data, error, response } = await api.GET("/api/mail/accounts");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load your mailboxes."));
      return data;
    },
    refetchInterval: (query) =>
      query.state.data?.some((account) => account.status === "connecting") ? 3000 : false,
  });
}

function useAccountsChange<Input>(run: (input: Input) => Promise<void>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ACCOUNTS_KEY }),
  });
}

export function useConnectMailbox() {
  return useAccountsChange(async (body: MailAccountInput) => {
    const { error, response } = await api.POST("/api/mail/accounts", { body });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not connect the mailbox."));
  });
}

export function useChangeMailbox() {
  return useAccountsChange(async ({ id, body }: { id: number; body: MailAccountChange }) => {
    const { error, response } = await api.PATCH("/api/mail/accounts/{account_id}", {
      params: { path: { account_id: id } },
      body,
    });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not change the mailbox."));
  });
}

// --- Senders the person decided about

export type MailSender = components["schemas"]["SenderOut"];

const SENDERS_KEY = ["mail", "senders"] as const;

export function useMailSenders() {
  return useQuery({
    queryKey: SENDERS_KEY,
    queryFn: async (): Promise<MailSender[]> => {
      const { data, error, response } = await api.GET("/api/mail/senders");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the senders."));
      return data;
    },
  });
}

function useSendersChange<Input>(run: (input: Input) => Promise<void>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: SENDERS_KEY }),
  });
}

export function useAddSender() {
  return useSendersChange(async (value: string) => {
    const { error, response } = await api.POST("/api/mail/senders", { body: { value } });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not add the sender."));
  });
}

export function useDecideSender() {
  return useSendersChange(async ({ id, status }: { id: number; status: "approved" | "declined" }) => {
    const { error, response } = await api.PATCH("/api/mail/senders/{sender_id}", {
      params: { path: { sender_id: id } },
      body: { status },
    });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not save that."));
  });
}

// --- The inbox: what each message would change

export type Proposal = components["schemas"]["ProposalOut"];
export type ProposalDetail = components["schemas"]["ProposalDetail"];
export type ProposalStatus = Proposal["status"];
export type Approval = components["schemas"]["ApproveIn"];
export type InboxCounts = components["schemas"]["InboxCounts"];

const proposalsKey = (status: ProposalStatus) => ["mail", "proposals", status] as const;
const proposalKey = (id: number) => ["mail", "proposal", id] as const;
const COUNTS_KEY = ["mail", "counts"] as const;

export function useProposals(status: ProposalStatus) {
  return useQuery({
    queryKey: proposalsKey(status),
    queryFn: async (): Promise<Proposal[]> => {
      const { data, error, response } = await api.GET("/api/mail/proposals", {
        params: { query: { status } },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the inbox."));
      return data;
    },
  });
}

export function useProposal(id: number) {
  return useQuery({
    queryKey: proposalKey(id),
    queryFn: async (): Promise<ProposalDetail> => {
      const { data, error, response } = await api.GET("/api/mail/proposals/{proposal_id}", {
        params: { path: { proposal_id: id } },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load this email."));
      return data;
    },
  });
}

export function useInboxCounts() {
  return useQuery({
    queryKey: COUNTS_KEY,
    queryFn: async (): Promise<InboxCounts> => {
      const { data, error, response } = await api.GET("/api/mail/counts");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the inbox."));
      return data;
    },
    // The sidebar shows the pending count, and mail is read in the background: a minute is
    // soon enough to see a new email waiting.
    refetchInterval: 60_000,
  });
}

/** After a decision: the inbox, the counts and every application view may have changed. */
function useDecision<Input>(run: (input: Input) => Promise<Proposal>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (proposal) => {
      void queryClient.invalidateQueries({ queryKey: ["mail"] });
      void queryClient.invalidateQueries({ queryKey: ["applications"] });
      if (proposal.result?.application_id) {
        void queryClient.invalidateQueries({ queryKey: ["application", proposal.result.application_id] });
      }
    },
  });
}

export function useApproveProposal(id: number) {
  return useDecision(async (body: Approval) => {
    const { data, error, response } = await api.POST("/api/mail/proposals/{proposal_id}/approve", {
      params: { path: { proposal_id: id } },
      body,
    });
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not approve this."));
    return data;
  });
}

export function useDismissProposal(id: number) {
  return useDecision(async () => {
    const { data, error, response } = await api.POST("/api/mail/proposals/{proposal_id}/dismiss", {
      params: { path: { proposal_id: id } },
    });
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not dismiss this."));
    return data;
  });
}

export function useDisconnectMailbox() {
  return useAccountsChange(async (id: number) => {
    const { error, response } = await api.DELETE("/api/mail/accounts/{account_id}", {
      params: { path: { account_id: id } },
    });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not disconnect the mailbox."));
  });
}
