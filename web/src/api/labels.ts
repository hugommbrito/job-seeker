import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type LabelSample = components["schemas"]["SampleOut"];
export type SampleItem = components["schemas"]["SampleItem"];
export type LabelInput = components["schemas"]["LabelIn"];
export type LabelVerdict = "met" | "partial" | "missing";

const SAMPLE_KEY = ["labels", "sample"] as const;

function fail(response: Response, error: unknown, fallback: string): never {
  throw new ApiError(response.status, errorMessage(error, fallback));
}

export function useLabelSample() {
  return useQuery({
    queryKey: SAMPLE_KEY,
    queryFn: async (): Promise<LabelSample> => {
      const { data, error, response } = await api.GET("/api/labels/sample");
      if (!data) fail(response, error, "Could not load the postings to label.");
      return data;
    },
  });
}

export function useGiveLabel() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { id: number; label: LabelInput }): Promise<void> => {
      const { error, response } = await api.PUT("/api/labels/{score_id}", {
        params: { path: { score_id: input.id } },
        body: input.label,
      });
      if (!response.ok) fail(response, error, "Could not keep the label.");
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: SAMPLE_KEY }),
  });
}

export function useRemoveLabel() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.DELETE("/api/labels/{score_id}", {
        params: { path: { score_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not remove the label.");
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: SAMPLE_KEY }),
  });
}
