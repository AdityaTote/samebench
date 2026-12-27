"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useAccount, useSDK } from "@/providers/services";
import { sessionsKey } from "./sessions";

export function useReview(workspace: string, id: string, showReport: boolean) {
  const user = useAccount();
  const { results } = useSDK();
  const key = [...sessionsKey(user, workspace), id];
  const progress = useQuery({
    queryKey: [...key, "post-call"],
    queryFn: ({ signal }) => results.progress(id, signal),
    refetchInterval: ({ state }) =>
      !state.error &&
      (state.data?.status === "pending" || state.data?.status === "processing")
        ? 3000
        : false,
  });
  const report = useQuery({
    queryKey: [...key, "report"],
    queryFn: ({ signal }) => results.report(id, signal),
    enabled: showReport,
    refetchInterval: ({ state }) =>
      !state.error &&
      state.data?.status === "pending" &&
      progress.data?.status !== "not_applicable"
        ? 3000
        : false,
  });
  return { progress, report };
}

export function useTranscript(workspace: string, id: string) {
  const user = useAccount();
  const { results } = useSDK();
  return useInfiniteQuery({
    queryKey: [...sessionsKey(user, workspace), id, "transcript"],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      results.transcript(id, pageParam, signal),
    getNextPageParam: (result) => result.next_cursor ?? undefined,
  });
}

export function useWorkspaceReports(workspace: string) {
  const user = useAccount();
  const { results } = useSDK();
  return useInfiniteQuery({
    queryKey: ["account", user, "workspace", workspace, "reports"],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      results.workspaceReports(workspace, pageParam, signal),
    getNextPageParam: (result) => result.next_cursor ?? undefined,
    staleTime: 0,
  });
}
