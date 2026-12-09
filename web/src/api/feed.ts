import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type Feed = components["schemas"]["FeedOut"];
export type FeedItem = components["schemas"]["FeedItem"];
export type FeedDetail = components["schemas"]["FeedDetail"];
export type Requirement = components["schemas"]["RequirementOut"];
export type PostingBrief = components["schemas"]["PostingBrief"];
export type HiddenCompany = components["schemas"]["HiddenCompanyOut"];
export type Review = components["schemas"]["ReviewOut"];
export type Lookup = components["schemas"]["LookupOut"];
export type OfficeInput = components["schemas"]["OfficeIn"];
export type FeedView = "ranked" | "waiting" | "ruled_out";
export type DismissReason = components["schemas"]["DismissReason"];

const FEED_KEY = ["feed"] as const;
const HIDDEN_KEY = ["hidden-companies"] as const;
const REVIEWS_KEY = ["reviews"] as const;

function fail(response: Response, error: unknown, fallback: string): never {
  throw new ApiError(response.status, errorMessage(error, fallback));
}

export function useFeed(view: FeedView) {
  return useQuery({
    queryKey: [...FEED_KEY, view],
    queryFn: async (): Promise<Feed> => {
      const { data, error, response } = await api.GET("/api/feed", {
        params: { query: { view } },
      });
      if (!data) fail(response, error, "Could not load the feed.");
      return data;
    },
  });
}

/** One posting with its text. Not asked until the person opens it. */
export function useFeedItem(id: number, enabled: boolean) {
  return useQuery({
    queryKey: [...FEED_KEY, "item", id],
    enabled,
    queryFn: async (): Promise<FeedDetail> => {
      const { data, error, response } = await api.GET("/api/feed/{score_id}", {
        params: { path: { score_id: id } },
      });
      if (!data) fail(response, error, "Could not load the posting.");
      return data;
    },
  });
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: FEED_KEY });
    void queryClient.invalidateQueries({ queryKey: HIDDEN_KEY });
    void queryClient.invalidateQueries({ queryKey: REVIEWS_KEY });
  };
}

export function useSaveToBoard() {
  const queryClient = useQueryClient();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.POST("/api/feed/{score_id}/save", {
        params: { path: { score_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not save the posting.");
    },
    onSuccess: () => {
      refresh();
      void queryClient.invalidateQueries({ queryKey: ["applications"] });
    },
  });
}

/** "Not for me": the posting is set aside, with the reason the person gave, if any. */
export function useSetAside() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (input: { id: number; reason: DismissReason }): Promise<void> => {
      const { error, response } = await api.PUT("/api/feed/{score_id}/dismissal", {
        params: { path: { score_id: input.id } },
        body: { reason: input.reason },
      });
      if (!response.ok) fail(response, error, "Could not set the posting aside.");
    },
    onSuccess: refresh,
  });
}

export function usePutBack() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.DELETE("/api/feed/{score_id}/dismissal", {
        params: { path: { score_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not put the posting back.");
    },
    onSuccess: refresh,
  });
}

export function useHideCompany() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.POST("/api/feed/{score_id}/hide-company", {
        params: { path: { score_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not hide the company.");
    },
    onSuccess: refresh,
  });
}

export function useHiddenCompanies() {
  return useQuery({
    queryKey: HIDDEN_KEY,
    queryFn: async (): Promise<HiddenCompany[]> => {
      const { data, error, response } = await api.GET("/api/hidden-companies");
      if (!data) fail(response, error, "Could not load the companies you hid.");
      return data;
    },
  });
}

export function useShowCompanyAgain() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.DELETE("/api/hidden-companies/{hidden_id}", {
        params: { path: { hidden_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not show the company again.");
    },
    onSuccess: refresh,
  });
}

export function useReviews() {
  return useQuery({
    queryKey: REVIEWS_KEY,
    queryFn: async (): Promise<Review[]> => {
      const { data, error, response } = await api.GET("/api/reviews");
      if (!data) fail(response, error, "Could not load what is waiting for you.");
      return data;
    },
    // A lookup on a company's site runs on the worker for a minute or so: asked again until done.
    refetchInterval: (query) =>
      query.state.data?.some((review) => review.lookup?.status === "looking") ? 3000 : false,
  });
}

export function useLookUpOffice() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.POST("/api/reviews/{review_id}/look-up", {
        params: { path: { review_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not start the lookup.");
    },
    onSuccess: refresh,
  });
}

export function useAddOffice() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (input: { id: number; office: OfficeInput }): Promise<void> => {
      const { error, response } = await api.POST("/api/reviews/{review_id}/office", {
        params: { path: { review_id: input.id } },
        body: input.office,
      });
      if (!response.ok) fail(response, error, "Could not add the office.");
    },
    onSuccess: refresh,
  });
}

export function useDismissReview() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.POST("/api/reviews/{review_id}/dismiss", {
        params: { path: { review_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not dismiss it.");
    },
    onSuccess: refresh,
  });
}
