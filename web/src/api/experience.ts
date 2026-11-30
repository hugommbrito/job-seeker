import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components, paths } from "@/api/schema";

export type Role = components["schemas"]["RoleOut"];
export type Bullet = components["schemas"]["BulletOut"];
export type RoleInput = components["schemas"]["RoleFields"];
export type BulletInput = components["schemas"]["BulletFields"];
export type BulletChanges = components["schemas"]["BulletPatch"];
export type EvidenceLevel = components["schemas"]["EvidenceLevel"];
export type RoleKind = components["schemas"]["RoleKind"];

const ROLES_KEY = ["experience", "roles"] as const;
const AUDIT_KEY = ["experience", "audit"] as const;

function fail(response: Response, error: unknown, fallback: string): never {
  throw new ApiError(response.status, errorMessage(error, fallback));
}

export function useRoles() {
  return useQuery({
    queryKey: ROLES_KEY,
    queryFn: async (): Promise<Role[]> => {
      const { data, error, response } = await api.GET("/api/experience/roles");
      if (!data) fail(response, error, "Could not load your experience.");
      return data;
    },
  });
}

/** Every change reloads the whole bank: it is one small list, and the server orders it. The
 * audit is worked out from the bank, so it is reloaded too. */
function useBankMutation<Input>(run: (input: Input) => Promise<void>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: AUDIT_KEY });
      return queryClient.invalidateQueries({ queryKey: ROLES_KEY });
    },
  });
}

export type Audit = components["schemas"]["AuditOut"];
export type AuditItem = components["schemas"]["AuditItemOut"];

export function useAudit() {
  return useQuery({
    queryKey: AUDIT_KEY,
    queryFn: async (): Promise<Audit> => {
      const { data, error, response } = await api.GET("/api/experience/audit");
      if (!data) fail(response, error, "Could not compare your sources.");
      return data;
    },
  });
}

export function useMarkAuditItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { key: string; checked: boolean }): Promise<Audit> => {
      const { data, error, response } = await api.POST("/api/experience/audit/marks", { body });
      if (!data) fail(response, error, "Could not save the tick.");
      return data;
    },
    onSuccess: (audit) => queryClient.setQueryData(AUDIT_KEY, audit),
  });
}

export function useCreateRole() {
  return useBankMutation(async (body: RoleInput) => {
    const { error, response } = await api.POST("/api/experience/roles", { body });
    if (!response.ok) fail(response, error, "Could not add the role.");
  });
}

export function useUpdateRole(id: number) {
  return useBankMutation(async (body: RoleInput) => {
    const { error, response } = await api.PATCH("/api/experience/roles/{role_id}", {
      params: { path: { role_id: id } },
      body,
    });
    if (!response.ok) fail(response, error, "Could not save the role.");
  });
}

export function useDeleteRole() {
  return useBankMutation(async (id: number) => {
    const { error, response } = await api.DELETE("/api/experience/roles/{role_id}", {
      params: { path: { role_id: id } },
    });
    if (!response.ok) fail(response, error, "Could not remove the role.");
  });
}

export function useAddBullet(roleId: number) {
  return useBankMutation(async (body: BulletInput) => {
    const { error, response } = await api.POST("/api/experience/roles/{role_id}/bullets", {
      params: { path: { role_id: roleId } },
      body,
    });
    if (!response.ok) fail(response, error, "Could not add the bullet.");
  });
}

export function useUpdateBullet() {
  return useBankMutation(async ({ id, changes }: { id: number; changes: BulletChanges }) => {
    const { error, response } = await api.PATCH("/api/experience/bullets/{bullet_id}", {
      params: { path: { bullet_id: id } },
      body: changes,
    });
    if (!response.ok) fail(response, error, "Could not save the bullet.");
  });
}

export function useDeleteBullet() {
  return useBankMutation(async (id: number) => {
    const { error, response } = await api.DELETE("/api/experience/bullets/{bullet_id}", {
      params: { path: { bullet_id: id } },
    });
    if (!response.ok) fail(response, error, "Could not remove the bullet.");
  });
}

// --- Reading a document into the bank

export type ImportSummary = components["schemas"]["BankImportSummary"];
export type BankImport = components["schemas"]["BankImportOut"];
export type ImportKind = ImportSummary["kind"];
export type ProposedRole = components["schemas"]["ReviewedRole"];
export type ProposedBullet = components["schemas"]["ReviewedBullet"];
export type ImportItem = components["schemas"]["BankImportItem"];

const IMPORTS_KEY = ["experience", "imports"] as const;
const importKey = (id: number) => ["experience", "import", id] as const;

export function useImports() {
  return useQuery({
    queryKey: IMPORTS_KEY,
    queryFn: async (): Promise<ImportSummary[]> => {
      const { data, error, response } = await api.GET("/api/experience/imports");
      if (!data) fail(response, error, "Could not load the documents.");
      return data;
    },
  });
}

/** One import, asked for again every two seconds while the document is being read. */
export function useImport(id: number) {
  return useQuery({
    queryKey: importKey(id),
    queryFn: async (): Promise<BankImport> => {
      const { data, error, response } = await api.GET("/api/experience/imports/{import_id}", {
        params: { path: { import_id: id } },
      });
      if (!data) fail(response, error, "Could not load the document.");
      return data;
    },
    refetchInterval: (query) => (query.state.data?.status === "pending" ? 2000 : false),
  });
}

type ImportBody = NonNullable<
  paths["/api/experience/imports"]["post"]["requestBody"]
>["content"]["multipart/form-data"];

export function useCreateImport() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { kind: ImportKind; file: File | null; text: string }) => {
      const form = new FormData();
      form.append("kind", input.kind);
      if (input.file) form.append("file", input.file);
      else form.append("text", input.text);
      const { data, error, response } = await api.POST("/api/experience/imports", {
        // The generated type describes the form's fields; the browser needs the form itself.
        body: form as unknown as ImportBody,
      });
      if (!data) fail(response, error, "Could not take the document.");
      return data;
    },
    onSuccess: (created) => {
      queryClient.setQueryData(importKey(created.id), created);
      void queryClient.invalidateQueries({ queryKey: IMPORTS_KEY });
      void queryClient.invalidateQueries({ queryKey: AUDIT_KEY });
    },
  });
}

export function useReadImportAgain(id: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (): Promise<BankImport> => {
      const { data, error, response } = await api.POST(
        "/api/experience/imports/{import_id}/read",
        { params: { path: { import_id: id } } },
      );
      if (!data) fail(response, error, "Could not ask for a new reading.");
      return data;
    },
    onSuccess: (record) => queryClient.setQueryData(importKey(id), record),
  });
}

export function useSaveImport(id: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (items: ImportItem[]): Promise<BankImport> => {
      const { data, error, response } = await api.POST(
        "/api/experience/imports/{import_id}/save",
        { params: { path: { import_id: id } }, body: { items } },
      );
      if (!data) fail(response, error, "Could not save to your experience.");
      return data;
    },
    onSuccess: (record) => {
      queryClient.setQueryData(importKey(id), record);
      void queryClient.invalidateQueries({ queryKey: IMPORTS_KEY });
      void queryClient.invalidateQueries({ queryKey: AUDIT_KEY });
      void queryClient.invalidateQueries({ queryKey: ROLES_KEY });
    },
  });
}

export function useDiscardImport() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: number): Promise<void> => {
      const { error, response } = await api.DELETE("/api/experience/imports/{import_id}", {
        params: { path: { import_id: id } },
      });
      if (!response.ok) fail(response, error, "Could not discard the document.");
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: IMPORTS_KEY });
      void queryClient.invalidateQueries({ queryKey: AUDIT_KEY });
    },
  });
}
