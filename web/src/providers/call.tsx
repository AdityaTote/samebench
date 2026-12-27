"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";
import { sessionsKey, usageKey } from "@/hooks/sessions";
import { LiveCall } from "@/lib/voice/call";
import { useAccount, useSDK } from "@/providers/services";
import { sessionPath } from "@/sdk/sessions";

const CallContext = createContext<LiveCall | null>(null);

export function CallProvider({ children }: { children: ReactNode }) {
  const sdk = useSDK();
  const user = useAccount();
  const query = useQueryClient();
  const [call] = useState(
    () =>
      new LiveCall(sdk.sessions, sdk.voice, (workspace) => {
        void query.invalidateQueries({
          queryKey: sessionsKey(user, workspace),
        });
        void query.invalidateQueries({ queryKey: usageKey(user) });
      }),
  );

  useEffect(() => {
    window.addEventListener("pagehide", call.dispose);
    return () => {
      window.removeEventListener("pagehide", call.dispose);
      call.dispose();
    };
  }, [call]);

  return <CallContext.Provider value={call}>{children}</CallContext.Provider>;
}

export function useCall() {
  const call = useContext(CallContext);
  if (!call) throw new Error("Voice requires an authenticated layout.");
  const state = useSyncExternalStore(
    call.subscribe,
    call.snapshot,
    call.snapshot,
  );
  return { call, state };
}

export function CallBanner() {
  const { call, state } = useCall();
  const pathname = usePathname();
  if (
    state.phase === "idle" ||
    state.phase === "ended" ||
    (state.phase === "failed" && state.confirmed)
  )
    return null;
  const href = `${sessionPath(state.workspace, state.id)}/live`;
  if (pathname === href) return null;
  return (
    <aside
      aria-label="Current session"
      className="panel mb-5 flex flex-wrap items-center justify-between gap-3 p-3"
    >
      <Link href={href} className="text-link">
        {state.phase === "ending"
          ? "Session closure pending"
          : state.phase === "failed"
            ? "Check session status"
            : "Return to session"}
      </Link>
      {state.phase !== "ending" && (
        <button
          type="button"
          className="button danger"
          onClick={() => call.end()}
        >
          End session
        </button>
      )}
    </aside>
  );
}
