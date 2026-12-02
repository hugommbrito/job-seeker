import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type AiOverview = components["schemas"]["AiOut"];
export type AiTask = components["schemas"]["TaskOut"];
export type Totals = components["schemas"]["TotalsOut"];
export type Day = components["schemas"]["DayOut"];
export type AiCall = components["schemas"]["CallOut"];
export type AiCallDetail = components["schemas"]["CallDetail"];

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

export function useAiHistory(task: string, days = 30) {
  return useQuery({
    queryKey: [...AI_KEY, "history", task, days],
    queryFn: async (): Promise<Day[]> => {
      const { data, error, response } = await api.GET("/api/ai/history", {
        params: { query: { task, days } },
      });
      if (!data) fail(response, error, "Could not load the history.");
      return data.days;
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

export function useAiCall(id: number | null) {
  return useQuery({
    queryKey: [...AI_KEY, "call", id],
    enabled: id !== null,
    queryFn: async (): Promise<AiCallDetail> => {
      const { data, error, response } = await api.GET("/api/ai/calls/{call_id}", {
        params: { path: { call_id: id ?? 0 } },
      });
      if (!data) fail(response, error, "Could not load the call.");
      return data;
    },
  });
}
