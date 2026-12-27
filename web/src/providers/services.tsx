"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";
import { createSDK, type SamebenchSDK } from "@/sdk";
import { DeskError } from "@/sdk/http";

const Context = createContext<SamebenchSDK | null>(null);
const address =
  process.env.NEXT_PUBLIC_DESK_ORIGIN ??
  (process.env.NODE_ENV === "development" ? "http://localhost:8080" : "");

function makeServices() {
  try {
    return createSDK(address);
  } catch {
    return null;
  }
}

export function Providers({ children }: { children: ReactNode }) {
  const [sdk] = useState(makeServices);
  const [query] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            retry: (count, error) =>
              error instanceof DeskError &&
              count < 2 &&
              (error.retryAfterMs ?? 0) <= 30_000 &&
              (["NETWORK", "TIMEOUT"].includes(error.code) ||
                [408, 429, 500, 502, 503, 504].includes(error.status)),
            retryDelay: (count, error) =>
              Math.max(
                error instanceof DeskError ? (error.retryAfterMs ?? 0) : 0,
                500 * 2 ** count + Math.random() * 250,
              ),
          },
          mutations: { retry: false },
        },
      }),
  );

  useEffect(() => {
    if (!sdk) return;
    let account: string | undefined;
    const unsubscribe = sdk.auth.subscribe(() => {
      const state = sdk.auth.snapshot();
      const next =
        state.status === "ready" ? state.identity.user_id : undefined;
      if (account && account !== next) {
        void query.cancelQueries();
        query.clear();
      }
      account = next;
    });
    const unlisten = sdk.auth.listen();
    if (location.pathname !== "/auth/google/callback")
      void sdk.auth.renew().catch(() => {});
    return () => {
      unsubscribe();
      unlisten?.();
    };
  }, [query, sdk]);

  if (!sdk)
    return (
      <main className="gate">
        <h1>Samebench is unavailable</h1>
        <p>Configure the public Desk origin to connect.</p>
      </main>
    );
  return (
    <Context.Provider value={sdk}>
      <QueryClientProvider client={query}>{children}</QueryClientProvider>
    </Context.Provider>
  );
}

export function useSDK() {
  const sdk = useContext(Context);
  if (!sdk) throw new Error("Samebench services are unavailable.");
  return sdk;
}

export function useAuth() {
  const { auth } = useSDK();
  return useSyncExternalStore(auth.subscribe, auth.snapshot, auth.snapshot);
}

export function useAccount() {
  const state = useAuth();
  if (state.status !== "ready")
    throw new Error("An authenticated layout is required.");
  return state.identity.user_id;
}

export function learnerDestination(next: string | null) {
  if (!next) return "/";
  const url = URL.parse(next, "https://samebench.invalid");
  if (
    !url ||
    !next.startsWith("/") ||
    url.origin !== "https://samebench.invalid" ||
    !/^\/(?:workspaces\/[a-z0-9/-]+|settings)$/i.test(url.pathname)
  )
    return "/";
  const view = url.searchParams.get("view");
  if (url.pathname === "/settings" && view === "usage")
    return "/settings?view=usage";
  if (
    /\/sessions\/[a-z0-9-]+$/i.test(url.pathname) &&
    (view === "notes" || view === "transcript")
  )
    return `${url.pathname}?view=${view}`;
  return url.pathname;
}

export function AuthGate({
  mode,
  children,
}: {
  mode: "auth" | "onboarding" | "desk";
  children: ReactNode;
}) {
  const sdk = useSDK();
  const state = useAuth();
  const router = useRouter();
  const needsSetup = state.status === "ready" && state.identity.onboarding;
  let redirect: string | undefined;
  if (state.status === "anonymous" && mode !== "auth") redirect = "/sign-in";
  if (
    state.status === "ready" &&
    mode !== (needsSetup ? "onboarding" : "desk")
  ) {
    redirect = needsSetup ? "/onboarding" : "/";
  }
  useEffect(() => {
    if (!redirect) return;
    if (redirect === "/sign-in" && location.pathname !== "/") {
      const next = learnerDestination(`${location.pathname}${location.search}`);
      router.replace(`/sign-in?next=${encodeURIComponent(next)}`);
    } else if (redirect === "/" && mode === "auth") {
      const next = new URLSearchParams(location.search).get("next");
      router.replace(learnerDestination(next));
    } else {
      router.replace(redirect);
    }
  }, [mode, redirect, router]);

  if (state.status === "restore-error" || state.status === "logout-error") {
    const logout = state.status === "logout-error";
    return (
      <main className="gate">
        <h1>
          {logout
            ? "Sign-out needs confirmation"
            : "Could not restore your login"}
        </h1>
        <p role="alert">{state.error.message}</p>
        <button
          type="button"
          className="button"
          onClick={() => {
            if (logout) void sdk.auth.logout();
            else void sdk.auth.renew().catch(() => {});
          }}
        >
          Try again
        </button>
      </main>
    );
  }
  if (redirect || state.status === "restoring")
    return (
      <main className="gate">
        <output>Opening Samebench…</output>
      </main>
    );
  return children;
}
