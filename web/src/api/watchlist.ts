import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type Company = components["schemas"]["CompanyOut"];
export type Watch = components["schemas"]["WatchOut"];

const WATCHLIST_KEY = ["watchlist"] as const;
const COMPANIES_KEY = ["companies"] as const;

function fail(response: Response, error: unknown, fallback: string): never {
  throw new ApiError(response.status, errorMessage(error, fallback));
}

export function useWatchlist() {
  return useQuery({
    queryKey: WATCHLIST_KEY,
    queryFn: async (): Promise<Watch[]> => {
      const { data, error, response } = await api.GET("/api/watchlist");
      if (!data) fail(response, error, "Could not load the companies you follow.");
      return data;
    },
  });
}

/** Companies in the shared catalog whose name contains `q`. Not asked until there is one. */
export function useCompanySearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: [...COMPANIES_KEY, q],
    enabled: enabled && q.trim().length >= 2,
    queryFn: async (): Promise<Company[]> => {
      const { data, error, response } = await api.GET("/api/companies", {
        params: { query: { q } },
      });
      if (!data) fail(response, error, "Could not search the companies.");
      return data;
    },
  });
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: WATCHLIST_KEY });
    void queryClient.invalidateQueries({ queryKey: COMPANIES_KEY });
  };
}

export function useFollow() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (companyId: number): Promise<void> => {
      const { error, response } = await api.POST("/api/watchlist", {
        body: { company_id: companyId, note: "" },
      });
      if (!response.ok) fail(response, error, "Could not follow the company.");
    },
    onSuccess: refresh,
  });
}

export function useAddCompany() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (input: { url: string; name: string }): Promise<void> => {
      const { error, response } = await api.POST("/api/companies", {
        body: { url: input.url, name: input.name || null, note: "" },
      });
      if (!response.ok) fail(response, error, "Could not add the company.");
    },
    onSuccess: refresh,
  });
}

export type Focus = Watch["focus"];
export type WatchChange = { focus?: Focus; tags?: string[]; note?: string };

/** Change how closely a company is followed, its own tags or its note. Scores and the feed
 * depend on the first two, so both are asked for again. */
export function useChangeWatch() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { id: number; change: WatchChange }): Promise<void> => {
      const { error, response } = await api.PATCH("/api/watchlist/{watch_id}", {
        params: { path: { watch_id: input.id } },
        body: input.change,
      });
      if (!response.ok) fail(response, error, "Could not save the change.");
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: WATCHLIST_KEY });
      void queryClient.invalidateQueries({ queryKey: ["feed"] });
    },
  });
}

export function useUnfollow() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (watchId: number): Promise<void> => {
      const { error, response } = await api.DELETE("/api/watchlist/{watch_id}", {
        params: { path: { watch_id: watchId } },
      });
      if (!response.ok) fail(response, error, "Could not stop following.");
    },
    onSuccess: refresh,
  });
}
