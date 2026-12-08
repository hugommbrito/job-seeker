import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type AiOverview = components["schemas"]["AiOut"];
export type AiTask = components["schemas"]["TaskOut"];
export type Totals = components["schemas"]["TotalsOut"];
export type Day = components["schemas"]["DayOut"];
export type AiCall = components["schemas"]["CallOut"];
export type AiCallDetail = components["schemas"]["CallDetail"];
export type AiSettings = components["schemas"]["SettingsOut"];
export type TaskSetting = components["schemas"]["TaskSettingOut"];
export type Change = components["schemas"]["ChangeOut"];
export type Budget = components["schemas"]["BudgetOut"];
export type Rejudge = components["schemas"]["RejudgeOut"];
/** The account's daily limit, and the tasks' own limits that changed: a limit left out keeps
 * its value, and null goes back to the default. */
export type LimitsChange = components["schemas"]["LimitsIn"];
export type AiDashboard = components["schemas"]["DashboardOut"];
export type UsageGroup = components["schemas"]["GroupOut"];

export const AI_KEY = ["ai"] as const;

function fail(response: Response, error: unknown, fallback: string): never {
  throw new ApiError(response.status, errorMessage(error, fallback));
}

/** Every model task with the person's own last day and month of calls, and their limits. */
export function useAiOverview() {
  return useQuery({
    queryKey: [...AI_KEY, "overview"],
    queryFn: async (): Promise<AiOverview> => {
      const { data, error, response } = await api.GET("/api/ai");
      if (!data) fail(response, error, "Could not load the model calls.");
      return data;
    },
    refetchInterval: 60_000,
  });
}

/** The person's calls over 7, 30 or 90 days, compared with the days before, and grouped. */
export function useAiDashboard(days: number) {
  return useQuery({
    queryKey: [...AI_KEY, "dashboard", days],
    queryFn: async (): Promise<AiDashboard> => {
      const { data, error, response } = await api.GET("/api/ai/dashboard", { params: { query: { days } } });
      if (!data) fail(response, error, "Could not load the dashboard.");
      return data;
    },
    placeholderData: (previous) => previous,
  });
}

export function useAiHistory(task: string, days = 30) {
  return useQuery({
    queryKey: [...AI_KEY, "history", task, days],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/ai/history", {
        params: { query: { task, days } },
      });
      if (!data) fail(response, error, "Could not load the history.");
      return data;
    },
  });
}

/** The person's calls for a task, newest first, a page at a time. */
export function useAiCalls(task: string) {
  return useInfiniteQuery({
    queryKey: [...AI_KEY, "calls", task],
    initialPageParam: null as number | null,
    queryFn: async ({ pageParam }) => {
      const { data, error, response } = await api.GET("/api/ai/calls", {
        params: { query: { task, before: pageParam, limit: 25 } },
      });
      if (!data) fail(response, error, "Could not load the calls.");
      return data;
    },
    getNextPageParam: (page) => page.next_before ?? undefined,
  });
}

/** Send one of the owner's calls to another model; its answer then shows beside the call's. */
export function useTryCall() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { id: number; alias: string; effort: string }) => {
      const { error, response } = await api.POST("/api/ai/settings/calls/{call_id}/try", {
        params: { path: { call_id: input.id } },
        body: { alias: input.alias, effort: input.effort },
      });
      if (!response.ok) fail(response, error, "Could not send it.");
    },
    onSuccess: (_data, input) => void queryClient.invalidateQueries({ queryKey: [...AI_KEY, "call", input.id] }),
  });
}

export function useAiCall(id: number | null, waiting = false) {
  return useQuery({
    queryKey: [...AI_KEY, "call", id],
    enabled: id !== null,
    // While a trial is out, look again every few seconds for its answer.
    refetchInterval: waiting ? 3000 : false,
    queryFn: async (): Promise<AiCallDetail> => {
      const { data, error, response } = await api.GET("/api/ai/calls/{call_id}", {
        params: { path: { call_id: id ?? 0 } },
      });
      if (!data) fail(response, error, "Could not load the call.");
      return data;
    },
  });
}

/** The owner's settings for the model tasks. Asked only when the person may change them. */
export function useAiSettings(enabled: boolean) {
  return useQuery({
    queryKey: [...AI_KEY, "settings"],
    enabled,
    queryFn: async (): Promise<AiSettings> => {
      const { data, error, response } = await api.GET("/api/ai/settings");
      if (!data) fail(response, error, "Could not load the model settings.");
      return data;
    },
  });
}

function useRefreshAi() {
  const queryClient = useQueryClient();
  return () => void queryClient.invalidateQueries({ queryKey: AI_KEY });
}

/** Change a task's alias, effort or pause. An empty alias or effort is the default. */
export function useChangeTask() {
  const refresh = useRefreshAi();
  return useMutation({
    mutationFn: async (change: { task: string; alias?: string; effort?: string; paused?: boolean }) => {
      const { data, error, response } = await api.PATCH("/api/ai/settings/tasks", { body: change });
      if (!data) fail(response, error, "Could not save the change.");
      return data;
    },
    onSuccess: refresh,
  });
}

export function useChangeLimits() {
  const refresh = useRefreshAi();
  return useMutation({
    mutationFn: async (limits: LimitsChange) => {
      const { data, error, response } = await api.PUT("/api/ai/settings/limits", { body: limits });
      if (!data) fail(response, error, "Could not save the limits.");
      return data;
    },
    onSuccess: refresh,
  });
}

export function useRejudgePreview(enabled: boolean) {
  return useQuery({
    queryKey: [...AI_KEY, "rejudge"],
    enabled,
    queryFn: async (): Promise<Rejudge> => {
      const { data, error, response } = await api.GET("/api/ai/settings/rejudge");
      if (!data) fail(response, error, "Could not count the postings.");
      return data;
    },
  });
}

export function useRejudge() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (postings: number) => {
      const { data, error, response } = await api.POST("/api/ai/settings/rejudge", {
        body: { postings },
      });
      if (!data) fail(response, error, "Could not put them back in line.");
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: AI_KEY });
      void queryClient.invalidateQueries({ queryKey: ["feed"] });
    },
  });
}
