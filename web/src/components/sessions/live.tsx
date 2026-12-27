"use client";

import {
  AudioLines,
  ChevronLeft,
  Files,
  Mic,
  MicOff,
  PhoneOff,
  Volume2,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Dialog } from "@/components/confirm-dialog";
import { MicCheck } from "@/components/sessions/setup";
import { SourceName, SourceStatus } from "@/components/sources/list";
import { Failure } from "@/components/ui";
import { useAction } from "@/hooks/actions";
import { useMicrophone } from "@/hooks/microphone";
import { useSession, useSessionActions } from "@/hooks/sessions";
import { useSources } from "@/hooks/sources";
import { useWorkspace } from "@/hooks/workspaces";
import type { CallState } from "@/lib/voice/call";
import { useCall } from "@/providers/call";
import { type Session, sessionPath, terminal } from "@/sdk/sessions";
import { workspacePath } from "@/sdk/workspaces";

const labels = {
  connecting: "Connecting…",
  active: "Connected",
  reconnecting: "Reconnecting…",
  ending: "Waiting for closure…",
  ended: "Session ended",
  failed: "Connection unavailable",
};

function CallClock({
  state,
}: {
  state: Exclude<CallState, { phase: "idle" }>;
}) {
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!state.connectedAt) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [state.connectedAt]);
  const elapsed =
    state.duration +
    (state.connectedAt
      ? Math.max(0, Math.floor((now - state.connectedAt) / 1000))
      : 0);
  const formatted = `${Math.floor(elapsed / 60)
    .toString()
    .padStart(2, "0")}:${(elapsed % 60).toString().padStart(2, "0")}`;
  const mic =
    state.phase === "active"
      ? state.muted
        ? "Microphone muted"
        : "Microphone on"
      : state.phase === "connecting" || state.phase === "reconnecting"
        ? "Microphone paused"
        : "Microphone off";
  return (
    <p className="meta mt-3 tabular-nums">
      <span className="sr-only">Approximate connected time: </span>
      {formatted} · {mic}
    </p>
  );
}

function CallSources({
  workspace,
  onClose,
}: {
  workspace: string;
  onClose: () => void;
}) {
  const query = useSources(workspace);
  const sources = query.data?.pages.flatMap((page) => page.items);
  return (
    <Dialog title="Workspace sources" onClose={onClose}>
      {query.isPending && <output>Loading sources…</output>}
      {query.error && (
        <Failure error={query.error} retry={() => void query.refetch()} />
      )}
      {sources?.length === 0 && <p className="muted">No sources available.</p>}
      {sources && sources.length > 0 && (
        <ul className="panel mb-4">
          {sources.map((source) => (
            <li className="row flex-wrap" key={source.source_id}>
              <SourceName source={source} />
              <SourceStatus source={source} />
            </li>
          ))}
        </ul>
      )}
      {query.hasNextPage && (
        <button
          type="button"
          className="button quiet"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          More sources
        </button>
      )}
      <button type="button" className="button secondary" onClick={onClose}>
        Close
      </button>
    </Dialog>
  );
}

function Resume({ entry }: { entry: Session }) {
  const { call } = useCall();
  const { voiceEnabled } = useSessionActions();
  const microphone = useMicrophone();
  const action = useAction();
  const path = sessionPath(entry.workspace_id, entry.session_id);
  if (terminal(entry.status))
    return (
      <div className="page-stack">
        <h1>{entry.status === "ended" ? "Session ended" : "Session failed"}</h1>
        <Link className="button secondary justify-self-start" href={path}>
          Session details
        </Link>
      </div>
    );
  return (
    <div className="page-stack max-w-[688px]">
      <h1>Reconnect to session</h1>
      {!voiceEnabled ? (
        <p className="muted">Voice is unavailable on this deployment.</p>
      ) : (
        <>
          <p className="muted">
            Resume this session if the connection window is still open. If it is
            active on another device, return to that connection.
          </p>
          <MicCheck microphone={microphone} disabled={action.pending} />
          {action.error && <Failure error={action.error} />}
          <button
            type="button"
            className="button lesson"
            disabled={
              !call.available() ||
              microphone.mic.state !== "ready" ||
              action.pending
            }
            onClick={() =>
              void action.run(async () => {
                if (!call.available()) return;
                const stream = microphone.take();
                if (!stream) return;
                try {
                  call.start(entry.workspace_id, entry.session_id, stream);
                } catch (error) {
                  for (const track of stream.getTracks()) track.stop();
                  throw error;
                }
              })
            }
          >
            Reconnect
          </button>
        </>
      )}
      <Link href={path} className="text-link justify-self-start">
        Session details
      </Link>
    </div>
  );
}

export function Live({ workspace, id }: { workspace: string; id: string }) {
  const { call, state } = useCall();
  const query = useSession(workspace, id);
  const info = useWorkspace(workspace);
  const [sources, showSources] = useState(false);
  const entry = query.data;
  if (
    state.phase === "idle" ||
    state.workspace !== workspace ||
    state.id !== id
  ) {
    return entry ? (
      <Resume entry={entry} />
    ) : query.error ? (
      <Failure error={query.error} retry={() => void query.refetch()} />
    ) : (
      <output>Loading session…</output>
    );
  }
  const live = state.phase === "active";
  const canEnd =
    state.phase !== "ended" && state.phase !== "ending" && !state.confirmed;
  const complete = state.phase === "ended" || state.confirmed;
  const path = sessionPath(workspace, id);
  return (
    <div className="flex min-h-[calc(100dvh-126px)] flex-col gap-5 pb-[env(safe-area-inset-bottom)] lg:min-h-[calc(100dvh-155px)]">
      <Link
        href={workspacePath(workspace)}
        className="meta inline-flex items-center gap-1.5 self-start font-semibold lg:hidden"
      >
        <ChevronLeft size={16} />
        {info.data?.title ?? "Workspace"}
      </Link>
      <header className="text-center">
        <h1>{entry?.title ?? info.data?.title ?? "Live session"}</h1>
        <CallClock state={state} />
      </header>
      <section className="mx-auto flex w-full max-w-lg grow flex-col items-center justify-center gap-5 py-10 text-center sm:py-14">
        <AudioLines
          size={96}
          strokeWidth={1.15}
          aria-hidden="true"
          className={live ? "text-board" : "text-secondary"}
        />
        <output
          className={`text-[1.375rem] font-bold ${state.phase === "reconnecting" || state.phase === "ending" ? "text-accent" : "text-board"}`}
        >
          {state.phase === "failed" && state.confirmed
            ? "Session failed"
            : labels[state.phase]}
        </output>
        {state.phase === "reconnecting" && (
          <p className="muted">Keeping your place in this session.</p>
        )}
        {state.phase === "ending" && (
          <p className="muted">
            Your microphone is off. Desk will confirm when the session is
            closed.
          </p>
        )}
        {state.error && <Failure error={state.error} />}
        {state.phase === "failed" &&
          !state.confirmed &&
          entry &&
          !terminal(entry.status) && (
            <button
              type="button"
              className="button secondary"
              onClick={call.dispose}
            >
              Set up reconnection
            </button>
          )}
        {state.phase === "ending" && state.error && (
          <button
            type="button"
            className="button secondary"
            onClick={() => call.checkEnd()}
          >
            Check closure
          </button>
        )}
        {live && state.audioBlocked && (
          <button
            type="button"
            className="button secondary"
            onClick={() => void call.play()}
          >
            <Volume2 size={18} />
            Enable Tutor audio
          </button>
        )}
        {complete && (
          <Link className="button secondary" href={path}>
            Session details
          </Link>
        )}
      </section>
      {!complete && (
        <fieldset className="panel sticky bottom-[max(12px,env(safe-area-inset-bottom))] mx-auto grid w-full max-w-[534px] grid-cols-3 gap-1 p-2 sm:p-3">
          <legend className="sr-only">Call controls</legend>
          <button
            type="button"
            className="button quiet min-h-[64px] flex-col"
            aria-pressed={state.muted}
            disabled={!live}
            onClick={() => call.mute()}
          >
            {state.muted ? <MicOff size={20} /> : <Mic size={20} />}
            {state.muted ? "Unmute" : "Mute"}
          </button>
          <button
            type="button"
            className="button quiet min-h-[64px] flex-col"
            onClick={() => showSources(true)}
          >
            <Files size={20} />
            Sources
          </button>
          <button
            type="button"
            className="button quiet min-h-[64px] flex-col text-danger"
            disabled={!canEnd}
            onClick={() => call.end()}
          >
            <span className="grid h-9 w-13 place-items-center rounded-full bg-danger text-surface">
              <PhoneOff size={19} />
            </span>
            End
          </button>
        </fieldset>
      )}
      {sources && (
        <CallSources workspace={workspace} onClose={() => showSources(false)} />
      )}
    </div>
  );
}
