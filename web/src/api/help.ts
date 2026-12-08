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

// --- What every CV says above the experience

export type CvDetails = components["schemas"]["Details"];

const DETAILS_KEY = ["cv", "details"] as const;

export function useCvDetails() {
  return useQuery({
    queryKey: DETAILS_KEY,
    queryFn: async (): Promise<CvDetails> => {
      const { data, error, response } = await api.GET("/api/cv/details");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load your CV details."));
      return data;
    },
  });
}

export function useSaveCvDetails() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CvDetails): Promise<CvDetails> => {
      const { data, error, response } = await api.PUT("/api/cv/details", { body });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save your CV details."));
      return data;
    },
    onSuccess: (details) => queryClient.setQueryData(DETAILS_KEY, details),
  });
}

// --- Tailored CVs

export type CvBuild = components["schemas"]["CvBuildOut"];
export type CvBuildSummary = components["schemas"]["CvBuildSummaryOut"];
export type CvLine = components["schemas"]["CvLineOut"];
export type CvSummary = components["schemas"]["CvSummaryOut"];
export type CvSkill = components["schemas"]["CvSkillOut"];
export type CvDiffPart = components["schemas"]["CvDiffPart"];
export type CvLanguage = "en-CA" | "fr-CA";
export type LineDecision = "rewrite" | "original" | "drop";

const buildsKey = (applicationId: number) => ["applications", applicationId, "cv-builds"] as const;
const buildKey = (applicationId: number, buildId: number) =>
  ["applications", applicationId, "cv-builds", buildId] as const;

export function useCvBuilds(applicationId: number) {
  return useQuery({
    queryKey: buildsKey(applicationId),
    queryFn: async (): Promise<CvBuildSummary[]> => {
      const { data, error, response } = await api.GET("/api/applications/{application_id}/cv-builds", {
        params: { path: { application_id: applicationId } },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the CVs."));
      return data;
    },
  });
}

/** One build. Polls while the model proposes or the worker makes the PDF. */
export function useCvBuild(applicationId: number, buildId: number) {
  return useQuery({
    queryKey: buildKey(applicationId, buildId),
    queryFn: async (): Promise<CvBuild> => {
      const { data, error, response } = await api.GET(
        "/api/applications/{application_id}/cv-builds/{build_id}",
        { params: { path: { application_id: applicationId, build_id: buildId } } },
      );
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the CV."));
      return data;
    },
    refetchInterval: (query) =>
      query.state.data?.status === "drafting" || query.state.data?.status === "rendering" ? 2500 : false,
  });
}

function useBuildChange<Input>(
  applicationId: number,
  buildId: number,
  run: (input: Input) => Promise<CvBuild>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (build) => {
      queryClient.setQueryData(buildKey(applicationId, buildId), build);
      void queryClient.invalidateQueries({ queryKey: buildsKey(applicationId), exact: true });
      // A filed PDF joins the application's documents.
      void queryClient.invalidateQueries({ queryKey: ["application", applicationId] });
    },
  });
}

export function useStartCvBuild(applicationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (language: CvLanguage | null): Promise<CvBuild> => {
      const { data, error, response } = await api.POST("/api/applications/{application_id}/cv-builds", {
        params: { path: { application_id: applicationId } },
        body: { language },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not start the CV."));
      return data;
    },
    onSuccess: (build) => {
      queryClient.setQueryData(buildKey(applicationId, build.id), build);
      void queryClient.invalidateQueries({ queryKey: buildsKey(applicationId), exact: true });
    },
  });
}

export function useDecideLine(applicationId: number, buildId: number) {
  return useBuildChange(
    applicationId,
    buildId,
    async ({ lineId, decision }: { lineId: number; decision: LineDecision }) => {
      const { data, error, response } = await api.PUT(
        "/api/applications/{application_id}/cv-builds/{build_id}/lines/{line_id}",
        {
          params: { path: { application_id: applicationId, build_id: buildId, line_id: lineId } },
          body: { decision },
        },
      );
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save the choice."));
      return data;
    },
  );
}

export function useDecideSummary(applicationId: number, buildId: number) {
  return useBuildChange(applicationId, buildId, async (decision: LineDecision) => {
    const { data, error, response } = await api.PUT(
      "/api/applications/{application_id}/cv-builds/{build_id}/summary",
      {
        params: { path: { application_id: applicationId, build_id: buildId } },
        body: { decision },
      },
    );
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save the choice."));
    return data;
  });
}

/** The skills line in order: each a skill tagged on one of the build's bullets. */
export function useChangeBuildSkills(applicationId: number, buildId: number) {
  return useBuildChange(applicationId, buildId, async (skills: string[]) => {
    const { data, error, response } = await api.PATCH(
      "/api/applications/{application_id}/cv-builds/{build_id}",
      {
        params: { path: { application_id: applicationId, build_id: buildId } },
        body: { skills },
      },
    );
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save the skills."));
    return data;
  });
}

export function useChangeBuildHeader(applicationId: number, buildId: number) {
  return useBuildChange(applicationId, buildId, async (header: CvDetails) => {
    const { data, error, response } = await api.PATCH(
      "/api/applications/{application_id}/cv-builds/{build_id}",
      {
        params: { path: { application_id: applicationId, build_id: buildId } },
        body: { header },
      },
    );
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save the header."));
    return data;
  });
}

export function useRenderBuild(applicationId: number, buildId: number) {
  return useBuildChange(applicationId, buildId, async () => {
    const { data, error, response } = await api.POST(
      "/api/applications/{application_id}/cv-builds/{build_id}/render",
      { params: { path: { application_id: applicationId, build_id: buildId } } },
    );
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not make the PDF."));
    return data;
  });
}

export function useDiscardBuild(applicationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (buildId: number): Promise<void> => {
      const { error, response } = await api.DELETE(
        "/api/applications/{application_id}/cv-builds/{build_id}",
        { params: { path: { application_id: applicationId, build_id: buildId } } },
      );
      if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not discard the CV."));
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: buildsKey(applicationId), exact: true }),
  });
}

// --- Cover letters

export type CoverLetter = components["schemas"]["CoverLetterOut"];
export type CoverLetterSummary = components["schemas"]["CoverLetterSummaryOut"];

const lettersKey = (applicationId: number) => ["applications", applicationId, "cover-letters"] as const;
const letterKey = (applicationId: number, letterId: number) =>
  ["applications", applicationId, "cover-letters", letterId] as const;

export function useCoverLetters(applicationId: number) {
  return useQuery({
    queryKey: lettersKey(applicationId),
    queryFn: async (): Promise<CoverLetterSummary[]> => {
      const { data, error, response } = await api.GET("/api/applications/{application_id}/cover-letters", {
        params: { path: { application_id: applicationId } },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the letters."));
      return data;
    },
  });
}

/** One letter. Polls while the model drafts it or the worker makes the PDF. */
export function useCoverLetter(applicationId: number, letterId: number) {
  return useQuery({
    queryKey: letterKey(applicationId, letterId),
    queryFn: async (): Promise<CoverLetter> => {
      const { data, error, response } = await api.GET(
        "/api/applications/{application_id}/cover-letters/{letter_id}",
        { params: { path: { application_id: applicationId, letter_id: letterId } } },
      );
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the letter."));
      return data;
    },
    refetchInterval: (query) =>
      query.state.data?.status === "drafting" || query.state.data?.status === "rendering" ? 2500 : false,
  });
}

function useLetterChange<Input>(
  applicationId: number,
  letterId: number,
  run: (input: Input) => Promise<CoverLetter>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (letter) => {
      queryClient.setQueryData(letterKey(applicationId, letterId), letter);
      void queryClient.invalidateQueries({ queryKey: lettersKey(applicationId), exact: true });
      void queryClient.invalidateQueries({ queryKey: ["application", applicationId] });
    },
  });
}

export function useStartCoverLetter(applicationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (language: CvLanguage | null): Promise<CoverLetter> => {
      const { data, error, response } = await api.POST("/api/applications/{application_id}/cover-letters", {
        params: { path: { application_id: applicationId } },
        body: { language },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not start the letter."));
      return data;
    },
    onSuccess: (letter) => {
      queryClient.setQueryData(letterKey(applicationId, letter.id), letter);
      void queryClient.invalidateQueries({ queryKey: lettersKey(applicationId), exact: true });
    },
  });
}

export function useEditCoverLetter(applicationId: number, letterId: number) {
  return useLetterChange(applicationId, letterId, async (body: string) => {
    const { data, error, response } = await api.PATCH(
      "/api/applications/{application_id}/cover-letters/{letter_id}",
      { params: { path: { application_id: applicationId, letter_id: letterId } }, body: { body } },
    );
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save the letter."));
    return data;
  });
}

export function useRenderCoverLetter(applicationId: number, letterId: number) {
  return useLetterChange(applicationId, letterId, async (acknowledged: boolean) => {
    const { data, error, response } = await api.POST(
      "/api/applications/{application_id}/cover-letters/{letter_id}/render",
      {
        params: { path: { application_id: applicationId, letter_id: letterId } },
        body: { acknowledged },
      },
    );
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not make the PDF."));
    return data;
  });
}

// --- Screening answers

export type Answer = components["schemas"]["AnswerOut"];
export type AnswerInput = components["schemas"]["AnswerIn"];
export type AnswerKind = components["schemas"]["AnswerKind"];

const ANSWERS_KEY = ["cv", "answers"] as const;

export function useAnswers() {
  return useQuery({
    queryKey: ANSWERS_KEY,
    queryFn: async (): Promise<Answer[]> => {
      const { data, error, response } = await api.GET("/api/cv/answers");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load your answers."));
      return data;
    },
  });
}

function useAnswersChange<Input>(run: (input: Input) => Promise<void>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ANSWERS_KEY }),
  });
}

export function useAddAnswer() {
  return useAnswersChange(async (body: AnswerInput) => {
    const { error, response } = await api.POST("/api/cv/answers", { body });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not add the answer."));
  });
}

export function useChangeAnswer() {
  return useAnswersChange(async ({ id, body }: { id: number; body: AnswerInput }) => {
    const { error, response } = await api.PUT("/api/cv/answers/{answer_id}", {
      params: { path: { answer_id: id } },
      body,
    });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not save the answer."));
  });
}

export function useDeleteAnswer() {
  return useAnswersChange(async (id: number) => {
    const { error, response } = await api.DELETE("/api/cv/answers/{answer_id}", {
      params: { path: { answer_id: id } },
    });
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not remove the answer."));
  });
}
