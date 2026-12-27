"use client";

import {
  type InfiniteData,
  useInfiniteQuery,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useAccount, useSDK } from "@/providers/services";
import { DeskError } from "@/sdk/http";
import type { Source, SourceService, SourceText } from "@/sdk/sources";

const sourceKey = (user: string, workspace: string) =>
  ["account", user, "workspace", workspace, "sources"] as const;

const pending = (source: Source) =>
  source.target_status === "queued" || source.target_status === "processing";

function pollingDelay(error: unknown) {
  if (!(error instanceof DeskError)) return 3000;
  if (
    (error.retryAfterMs ?? 0) > 30_000 ||
    [401, 403, 404].includes(error.status)
  )
    return false;
  return Math.max(9000, error.retryAfterMs ?? 0);
}

export function useSources(workspace: string) {
  const user = useAccount();
  const { sources } = useSDK();
  const cache = useQueryClient();
  const key = sourceKey(user, workspace);
  type Catalog = InfiniteData<
    Awaited<ReturnType<SourceService["list"]>>,
    string | null
  >;
  const catalog = useInfiniteQuery({
    queryKey: key,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      sources.list(workspace, pageParam, signal),
    getNextPageParam: (result) => result.next_cursor ?? undefined,
    refetchInterval: (query) => {
      const pages = query.state.data?.pages;
      return query.state.fetchStatus === "idle" &&
        pages?.length === 1 &&
        pages[0].items.some(pending)
        ? pollingDelay(query.state.error)
        : false;
    },
  });
  const pages = catalog.data?.pages ?? [];
  const pendingIds =
    pages.length > 1
      ? [
          ...new Set(
            pages.flatMap((page) =>
              page.items.filter(pending).map((source) => source.source_id),
            ),
          ),
        ]
      : [];
  const polls = useQueries({
    queries: pendingIds.map((id) => ({
      queryKey: [...key, id, "poll"],
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        let fresh: Source | null;
        try {
          fresh = await sources.get(workspace, id, signal);
        } catch (error) {
          if (!(error instanceof DeskError) || error.status !== 404)
            throw error;
          fresh = null;
        }
        signal.throwIfAborted();
        cache.setQueryData<Catalog>(
          key,
          (current) =>
            current && {
              ...current,
              pages: current.pages.map((page) => ({
                ...page,
                items: page.items.flatMap((source) => {
                  if (source.source_id !== id) return [source];
                  if (!fresh) return [];
                  return [
                    fresh.target_version >= source.target_version
                      ? fresh
                      : source,
                  ];
                }),
              })),
            },
        );
        return fresh;
      },
      refetchInterval: (query: {
        state: { fetchStatus: string; error: unknown };
      }) =>
        query.state.fetchStatus === "idle"
          ? pollingDelay(query.state.error)
          : false,
      staleTime: 3000,
    })),
  });
  return {
    ...catalog,
    error: catalog.error ?? polls.find((poll) => poll.error)?.error ?? null,
  };
}

export function useSource(workspace: string, id: string) {
  const user = useAccount();
  const { sources } = useSDK();
  return useQuery({
    queryKey: [...sourceKey(user, workspace), id],
    queryFn: ({ signal }) => sources.get(workspace, id, signal),
  });
}

export function useSourceWrites(workspace: string) {
  const user = useAccount();
  const { sources } = useSDK();
  const query = useQueryClient();
  const invalidate = () =>
    query.invalidateQueries({ queryKey: sourceKey(user, workspace) });
  return {
    add: async (
      id: string | undefined,
      data: SourceText,
      key: string,
      signal: AbortSignal,
    ) => {
      try {
        return await sources.add(workspace, id, data, key, signal);
      } finally {
        void invalidate();
      }
    },
    upload: async (
      options: Omit<Parameters<SourceService["upload"]>[0], "workspace">,
    ) => {
      try {
        return await sources.upload({ ...options, workspace });
      } finally {
        void invalidate();
      }
    },
    complete: async (id: string, version: number, signal: AbortSignal) => {
      try {
        return await sources.complete(id, version, signal);
      } finally {
        void invalidate();
      }
    },
    rename: async (id: string, title: string, signal: AbortSignal) => {
      await sources.rename(id, title, signal);
      await invalidate();
    },
    remove: async (id: string, signal: AbortSignal) => {
      await sources.remove(id, signal);
      await invalidate();
    },
  };
}
