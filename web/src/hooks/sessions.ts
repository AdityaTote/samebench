"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useAccount, useSDK } from "@/providers/services";
import { terminal } from "@/sdk/sessions";

export const sessionsKey = (user: string, workspace: string) =>
  ["account", user, "workspace", workspace, "sessions"] as const;
export const usageKey = (user: string) => ["account", user, "usage"] as const;

export function useSessions(workspace: string) {
  const user = useAccount();
  const { sessions } = useSDK();
  return useInfiniteQuery({
    queryKey: sessionsKey(user, workspace),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      sessions.list(workspace, pageParam, signal),
    getNextPageParam: (result) => result.next_cursor ?? undefined,
    staleTime: 0,
  });
}
export function useSession(workspace: string, id: string) {
  const user = useAccount();
  const { sessions } = useSDK();
  return useQuery({
    queryKey: [...sessionsKey(user, workspace), id],
    queryFn: ({ signal }) => sessions.get(workspace, id, signal),
    staleTime: 0,
    refetchInterval: (query) =>
      !query.state.error &&
      query.state.data &&
      !terminal(query.state.data.status)
        ? 3000
        : false,
  });
}
export function useUsage() {
  const user = useAccount();
  const { sessions } = useSDK();
  return useQuery({
    queryKey: usageKey(user),
    queryFn: ({ signal }) => sessions.usage(signal),
  });
}

export function useUsageEvents() {
  const user = useAccount();
  const { sessions } = useSDK();
  return useInfiniteQuery({
    queryKey: [...usageKey(user), "events"],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) => sessions.usageEvents(pageParam, signal),
    getNextPageParam: (result) => result.next_cursor ?? undefined,
  });
}

export function useSessionActions() {
  const { sessions, voice } = useSDK();
  return {
    voiceEnabled: voice.enabled,
    join: sessions.join.bind(sessions),
    get: sessions.get.bind(sessions),
    getOwned: sessions.getOwned.bind(sessions),
  };
}
export function formatDuration(seconds: number) {
  if (seconds < 60) return `${seconds} sec`;
  const minutes = Math.floor(seconds / 60);
  return seconds % 60 ? `${minutes} min ${seconds % 60} sec` : `${minutes} min`;
}
