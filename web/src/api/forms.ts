import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type ApplicationForm = components["schemas"]["ApplicationFormOut"];
export type FormQuestion = components["schemas"]["FormQuestionOut"];
export type FieldType = components["schemas"]["FieldType"];
export type Topic = components["schemas"]["Topic"];
export type QuestionInput = components["schemas"]["QuestionIn"];
export type QuestionPatch = components["schemas"]["QuestionPatch"];
export type Facts = components["schemas"]["Facts"];

const formKey = (applicationId: number) => ["applications", applicationId, "form"] as const;
const ANSWERS_KEY = ["cv", "answers"] as const;

/** The application's form. Polls while the worker reads a paste or drafts the answers. */
export function useApplicationForm(applicationId: number) {
  return useQuery({
    queryKey: formKey(applicationId),
    queryFn: async (): Promise<ApplicationForm> => {
      const { data, error, response } = await api.GET("/api/applications/{application_id}/form", {
        params: { path: { application_id: applicationId } },
      });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load the form's questions."));
      return data;
    },
    refetchInterval: (query) => (query.state.data?.job ? 2500 : false),
  });
}

function useFormChange<Input>(applicationId: number, run: (input: Input) => Promise<ApplicationForm | null>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (form) => {
      if (form) queryClient.setQueryData(formKey(applicationId), form);
      else void queryClient.invalidateQueries({ queryKey: formKey(applicationId) });
    },
  });
}

export function usePasteForm(applicationId: number) {
  return useFormChange(applicationId, async (text: string) => {
    const { data, error, response } = await api.POST("/api/applications/{application_id}/form/paste", {
      params: { path: { application_id: applicationId } },
      body: { text },
    });
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not read the paste."));
    return data;
  });
}

export function useAddQuestion(applicationId: number) {
  return useFormChange(applicationId, async (body: QuestionInput) => {
    const { data, error, response } = await api.POST("/api/applications/{application_id}/form/questions", {
      params: { path: { application_id: applicationId } },
      body,
    });
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not add the question."));
    return data;
  });
}

export function useChangeQuestion(applicationId: number) {
  return useFormChange(applicationId, async ({ id, body }: { id: number; body: QuestionPatch }) => {
    const { data, error, response } = await api.PATCH(
      "/api/applications/{application_id}/form/questions/{question_id}",
      { params: { path: { application_id: applicationId, question_id: id } }, body },
    );
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save the question."));
    return data;
  });
}

export function useDeleteQuestion(applicationId: number) {
  return useFormChange(applicationId, async (id: number) => {
    const { error, response } = await api.DELETE(
      "/api/applications/{application_id}/form/questions/{question_id}",
      { params: { path: { application_id: applicationId, question_id: id } } },
    );
    if (!response.ok) throw new ApiError(response.status, errorMessage(error, "Could not remove the question."));
    return null;
  });
}

/** What to draft; by default every question that is not entered and that the person did not write. */
export type DraftInput = Partial<components["schemas"]["DraftIn"]>;

export function useDraftAnswers(applicationId: number) {
  return useFormChange(applicationId, async (body: DraftInput) => {
    const { data, error, response } = await api.POST("/api/applications/{application_id}/form/draft", {
      params: { path: { application_id: applicationId } },
      body: { note: "", ...body },
    });
    if (!data) throw new ApiError(response.status, errorMessage(error, "Could not draft the answers."));
    return data;
  });
}

/** Keep an answer with the person's other answers, to reuse on later forms. */
export function useKeepAnswer(applicationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, acknowledged }: { id: number; acknowledged: boolean }) => {
      const { data, error, response } = await api.POST(
        "/api/applications/{application_id}/form/questions/{question_id}/keep",
        { params: { path: { application_id: applicationId, question_id: id } }, body: { acknowledged } },
      );
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not keep the answer."));
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ANSWERS_KEY });
      void queryClient.invalidateQueries({ queryKey: formKey(applicationId) });
    },
  });
}

// --- The person's application facts

const FACTS_KEY = ["cv", "facts"] as const;

export function useFacts() {
  return useQuery({
    queryKey: FACTS_KEY,
    queryFn: async (): Promise<Facts> => {
      const { data, error, response } = await api.GET("/api/cv/facts");
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not load your application facts."));
      return data;
    },
  });
}

export function useSaveFacts() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: Facts): Promise<Facts> => {
      const { data, error, response } = await api.PUT("/api/cv/facts", { body });
      if (!data) throw new ApiError(response.status, errorMessage(error, "Could not save your application facts."));
      return data;
    },
    onSuccess: (facts) => queryClient.setQueryData(FACTS_KEY, facts),
  });
}
