import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type Analysis = components["schemas"]["AnalysisOut"];
export type AnalysedRequirement = components["schemas"]["AnalysedRequirementOut"];

const analysisKey = (applicationId: number) => ["applications", applicationId, "analysis"] as const;

/** The application's posting analysis, or null when none was asked for. Polls while it reads. */
export function useAnalysis(applicationId: number) {
  return useQuery({
    queryKey: analysisKey(applicationId),
    queryFn: async (): Promise<Analysis | null> => {
      const { data, error, response } = await api.GET("/api/applications/{application_id}/analysis", {
        params: { path: { application_id: applicationId } },
      });
      if (response.status === 404) return null;
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the analysis."));
      return data;
    },
    refetchInterval: (query) => (query.state.data?.status === "pending" ? 3000 : false),
  });
}

export function useRequestAnalysis(applicationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (trackId: number | null): Promise<Analysis> => {
      const { data, error, response } = await api.POST("/api/applications/{application_id}/analysis", {
        params: { path: { application_id: applicationId } },
        body: { track_id: trackId },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not ask for the analysis."));
      return data;
    },
    onSuccess: (analysis) => queryClient.setQueryData(analysisKey(applicationId), analysis),
  });
}
