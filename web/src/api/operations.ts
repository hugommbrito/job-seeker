import { useQuery } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type Operations = components["schemas"]["OperationsOut"];
export type TaskStatus = components["schemas"]["TaskStatus"];
export type SourceStatus = components["schemas"]["SourceStatus"];

/** Whether the background work is getting done. The server answers the owner only. */
export function useOperations() {
  return useQuery({
    queryKey: ["operations"],
    queryFn: async (): Promise<Operations> => {
      const { data, error, response } = await api.GET("/api/operations");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load."));
      return data;
    },
    refetchInterval: 60_000,
  });
}
