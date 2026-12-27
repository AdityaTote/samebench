"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useAccount, useSDK } from "@/providers/services";
import type { Workspace, WorkspaceInput } from "@/sdk/workspaces";

const lists = (user: string) =>
  ["account", user, "workspaces", "list"] as const;
const detail = (user: string, id: string) =>
  ["account", user, "workspace", id] as const;

export function useWorkspaces() {
  const user = useAccount();
  const { workspaces } = useSDK();
  return useInfiniteQuery({
    queryKey: lists(user),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) => workspaces.list(pageParam, signal),
    getNextPageParam: (result) => result.next_cursor ?? undefined,
  });
}

export function useWorkspace(id: string) {
  const user = useAccount();
  const { workspaces } = useSDK();
  return useQuery({
    queryKey: detail(user, id),
    queryFn: ({ signal }) => workspaces.get(id, signal),
  });
}

export function useWorkspaceWrites() {
  const user = useAccount();
  const { workspaces } = useSDK();
  const query = useQueryClient();
  async function reconcile(workspace: Workspace) {
    query.setQueryData(detail(user, workspace.workspace_id), workspace);
    await query.invalidateQueries({ queryKey: lists(user) });
    return workspace;
  }
  return {
    create: async (input: WorkspaceInput, key: string, signal: AbortSignal) =>
      reconcile(await workspaces.create(input, key, signal)),
    update: async (id: string, input: WorkspaceInput, signal: AbortSignal) =>
      reconcile(await workspaces.update(id, input, signal)),
    remove: async (id: string, signal: AbortSignal) => {
      await workspaces.remove(id, signal);
      const key = detail(user, id);
      await query.cancelQueries({ queryKey: key });
      query.removeQueries({ queryKey: key });
      await query.invalidateQueries({ queryKey: lists(user) });
    },
  };
}

export const profileKey = (user: string) =>
  ["account", user, "profile"] as const;

export function useProfile() {
  const user = useAccount();
  const { profile } = useSDK();
  return useQuery({
    queryKey: profileKey(user),
    queryFn: ({ signal }) => profile.get(signal),
  });
}
