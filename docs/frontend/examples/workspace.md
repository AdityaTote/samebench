# Workspace list example

These excerpts describe the intended seam between files. Supply the app-specific decoders, error normalization, providers, account guard and visual components before compiling them. Use one protected Desk transport shared by services. Keep a separate credentialed login client for refresh, plus isolated storage and signaling transports.

## Browser Axios adapter

```ts
import axios from "axios"

export function createWorkspaceReader(origin: string, token: () => string | undefined) {
  const deskOrigin = new URL(origin).origin // validated at config load
  const desk = axios.create({ baseURL: deskOrigin, timeout: 15_000, withCredentials: true })
  desk.interceptors.request.use(config => {
    const path = config.url ?? ""
    if (!path.startsWith("/api/v1/") || config.baseURL !== deskOrigin ||
        new URL(path, deskOrigin).origin !== deskOrigin) {
      throw new Error("Unexpected Desk target")
    }
    const bearer = token()
    if (!bearer) throw new Error("Sign-in required")
    config.headers.set("Authorization", "Bearer " + bearer)
    return config
  })
  // Register the protected 401 handling from INTEGRATION.md once here.
  return async (cursor: string | null, signal: AbortSignal) => {
    const response = await desk.get<unknown>("/api/v1/workspaces", {
      signal, params: { limit: 20, cursor: cursor ?? undefined },
    })
    return decodeWorkspacePage(response.data)
  }
}
```

The decoder checks status, message, data.items, each workspace field and nullable next_cursor. A failure becomes a safe typed error. Compose this reader into DeskTransport.workspaces. Prefer one shared Desk client once multiple services use it. For create, use a POST with the same intent UUID in the Idempotency-Key header on every retry of this submission.

## Query hook

```tsx
"use client"
import { useInfiniteQuery } from "@tanstack/react-query"
import { useAuth, useSDK } from "@/providers/services"
import { retryRead, delayRead } from "@/lib/query/retry"

export function useWorkspaces() {
  const sdk = useSDK()
  const { userId, ready } = useAuth()
  return useInfiniteQuery({
    queryKey: ["account", userId, "workspaces", "list"] as const,
    enabled: ready && Boolean(userId),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) => sdk.workspaces.list(pageParam, signal),
    getNextPageParam: page => page.next_cursor ?? undefined,
    retry: retryRead,
    retryDelay: delayRead,
    staleTime: 30_000,
  })
}
```

## Route composition

```tsx
// src/app/(desk)/page.tsx
import { HomeScreen } from "@/components/workspaces/home-screen"
export default function Page() { return <HomeScreen /> }
```

```tsx
// src/components/workspaces/home-screen.tsx
import { WorkspaceList } from "./workspace-list"
import { HomeHeading } from "./home-heading"

export function HomeScreen() {
  return <main><HomeHeading /><WorkspaceList /></main>
}
```

WorkspaceList is a client entry. Call useWorkspaces once there and render loading, recovery, empty or paginated rows. Derive rows from data.pages.flatMap(page => page.items). Keep already loaded rows visible during background errors. WorkspaceTree uses the same hook and key. A successful create invalidates that account's list. Only navigate after receiving the owned workspace ID. Keep the display name in a small profile client entry within HomeHeading.
