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

export function useDisconnectMailbox() {
  return useAccountsChange(async (id: number) => {
    const { error, response } = await api.DELETE("/api/mail/accounts/{account_id}", {
      params: { path: { account_id: id } },
    });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not disconnect the mailbox."));
  });
}
