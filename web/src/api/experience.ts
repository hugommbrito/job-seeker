import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { errorMessage } from "@/api/applications";
import { api, ApiError } from "@/api/client";
import type { components } from "@/api/schema";

export type Role = components["schemas"]["RoleOut"];
export type Bullet = components["schemas"]["BulletOut"];
export type RoleInput = components["schemas"]["RoleFields"];
export type BulletInput = components["schemas"]["BulletFields"];
export type BulletChanges = components["schemas"]["BulletPatch"];
export type EvidenceLevel = components["schemas"]["EvidenceLevel"];
export type RoleKind = components["schemas"]["RoleKind"];

const ROLES_KEY = ["experience", "roles"] as const;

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

/** Every change reloads the whole bank: it is one small list, and the server orders it. */
function useBankMutation<Input>(run: (input: Input) => Promise<void>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ROLES_KEY }),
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
