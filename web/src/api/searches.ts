import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type SavedSearches = components["schemas"]["SavedSearchesOut"];
export type SavedSearch = components["schemas"]["SavedSearchOut"];
export type SavedSearchInput = components["schemas"]["SavedSearchIn"];
export type SavedSearchChanges = components["schemas"]["SavedSearchPatch"];

const KEY = ["searches"] as const;

function fail(response: Response, error: unknown, fallback: string): never {
  throw new ApiError(response.status, errorMessage(error, fallback));
}

export function useSavedSearches() {
  return useQuery({
    queryKey: KEY,
    queryFn: async (): Promise<SavedSearches> => {
      const { data, error, response } = await api.GET("/api/searches");
      if (!data) fail(response, error, "Could not load the searches.");
      return data;
    },
  });
}

export function useCreateSearch() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: SavedSearchInput): Promise<void> => {
      const { error, response } = await api.POST("/api/searches", { body });
      if (!response.ok) fail(response, error, "Could not save the search.");
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });
}

export function useUpdateSearch() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, changes }: { id: number; changes: SavedSearchChanges }) => {
      const { error, response } = await api.PATCH("/api/searches/{search_id}", {
        params: { path: { search_id: id } },
        body: changes,
      });
      if (!response.ok) fail(response, error, "Could not change the search.");
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });
}

export function useDeleteSearch() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.DELETE("/api/searches/{search_id}", {
        params: { path: { search_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not remove the search.");
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });
}
