import { DeskError, normalize } from "@/sdk/http";
import {
  type Grant,
  type Session,
  type SessionService,
  terminal,
} from "@/sdk/sessions";
import type { VoiceService } from "@/sdk/voice";
import { VoicePeer } from "./peer";

const idle = { phase: "idle" } as const;
export type CallState =
  | typeof idle
  | {
      phase:
        | "connecting"
        | "active"
        | "reconnecting"
        | "ending"
        | "ended"
        | "failed";
      workspace: string;
      id: string;
      duration: number;
      connectedAt?: number;
      muted: boolean;
      audioBlocked: boolean;
      confirmed?: boolean;
      error?: DeskError;
    };

function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    function abort() {
      clearTimeout(timer);
      reject(signal.reason);
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, ms);
    if (signal.aborted) abort();
    else signal.addEventListener("abort", abort, { once: true });
  });
}

function retryable(error: DeskError) {
  return (
    [
      "NETWORK",
      "TIMEOUT",
      "VOICE_TIMEOUT",
      "PEER_DROPPED",
      "RETRY_WRITE",
    ].includes(error.code) ||
    [401, 409, 429, 500, 502, 503, 504].includes(error.status)
  );
}

export class LiveCall {
  private state: CallState = idle;
  private stream?: MediaStream;
  private peer?: VoicePeer;
  private work?: AbortController;
  private listeners = new Set<() => void>();

  constructor(
    private readonly sessions: SessionService,
    private readonly voice: VoiceService,
    private readonly onChanged: (workspace: string) => void,
  ) {}

  snapshot = () => this.state;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  private set(state: CallState) {
    this.state = state;
    for (const listener of this.listeners) listener();
  }

  private replaceWork() {
    this.work?.abort();
    this.work = new AbortController();
    return this.work.signal;
  }

  private closePeer() {
    this.peer?.dispose();
    this.peer = undefined;
  }

  private stopMicrophone() {
    for (const track of this.stream?.getTracks() ?? []) {
      track.onended = null;
      track.stop();
    }
    this.stream = undefined;
  }

  private capture(enabled: boolean) {
    for (const track of this.stream?.getAudioTracks() ?? [])
      track.enabled = enabled;
  }

  available() {
    return (
      this.state.phase === "idle" ||
      this.state.phase === "ended" ||
      this.state.phase === "failed"
    );
  }

  start(workspace: string, id: string, stream: MediaStream, grant?: Grant) {
    if (!this.available())
      throw new DeskError(
        "A session is already open in this tab.",
        "CALL_IN_PROGRESS",
        409,
      );
    const signal = this.replaceWork();
    this.closePeer();
    this.stopMicrophone();
    this.stream = stream;
    this.capture(false);
    this.set({
      phase: grant ? "connecting" : "reconnecting",
      workspace,
      id,
      duration: 0,
      muted: false,
      audioBlocked: false,
    });
    const track = stream.getAudioTracks()[0];
    if (track)
      track.onended = () => {
        if (this.stream === stream) this.end();
      };
    this.onChanged(workspace);
    void this.connect(workspace, id, grant, signal);
  }

  private async connect(
    workspace: string,
    id: string,
    grant: Grant | undefined,
    signal: AbortSignal,
  ) {
    // Local retry bound prevents endless admission attempts while server state is
    // unknown. A returned reconnect deadline can make the window shorter.
    let deadline = Date.now() + (grant ? 55_000 : 30_000);
    let nextGrant = grant;
    let lastError: DeskError | undefined;
    while (!signal.aborted && Date.now() < deadline) {
      let session: Session | undefined;
      try {
        if (!nextGrant) {
          session = await this.sessions.get(workspace, id, signal);
          if (terminal(session.status)) {
            this.finish(session);
            return;
          }
          if (session.reconnect_until)
            deadline = Math.min(deadline, Date.parse(session.reconnect_until));
          if (Date.now() >= deadline) break;
          if (session.status === "active" || session.status === "created") {
            await pause(800, signal);
            continue;
          }
          nextGrant = await this.sessions.renew(workspace, id, signal);
        }
        const currentGrant = nextGrant;
        nextGrant = undefined;
        this.closePeer();
        const microphone = this.stream;
        if (!microphone || this.state.phase === "idle") return;
        const peer = new VoicePeer(
          this.voice,
          microphone,
          () => this.dropped(),
          (duration) => this.ended(duration),
          (blocked) => {
            if (this.state.phase !== "idle" && this.peer === peer)
              this.set({ ...this.state, audioBlocked: blocked });
          },
        );
        this.peer = peer;
        await peer.open(currentGrant, signal);
        // Wait for Desk to report that Tutor actually started the connected clock.
        const activeLimit = Date.now() + 3500;
        do {
          session = await this.sessions.get(workspace, id, signal);
          if (terminal(session.status)) {
            this.finish(session);
            return;
          }
          if (session.status !== "active") await pause(250, signal);
        } while (session.status !== "active" && Date.now() < activeLimit);
        if (session.status !== "active")
          throw new DeskError(
            "Tutor did not activate this connection.",
            "PEER_DROPPED",
          );
        signal.throwIfAborted();
        if (this.snapshot().phase === "idle") return;
        this.capture(!this.state.muted);
        this.set({
          ...this.state,
          phase: "active",
          duration: session.duration_seconds ?? 0,
          connectedAt: Date.now(),
          error: undefined,
        });
        this.onChanged(workspace);
        return;
      } catch (error) {
        if (signal.aborted) return;
        lastError = normalize(error);
        this.closePeer();
        if (!retryable(lastError) || lastError.code === "RECONNECT_EXPIRED")
          break;
        if (lastError.code === "SESSION_NOT_JOINABLE") break;
        if (this.state.phase !== "idle")
          this.set({
            ...this.state,
            phase: "reconnecting",
            connectedAt: undefined,
          });
        await pause(
          Math.max(1000, Math.min(10_000, lastError.retryAfterMs ?? 0)),
          signal,
        ).catch(() => {});
      }
    }
    if (signal.aborted || this.state.phase === "idle") return;
    this.closePeer();
    this.stopMicrophone();
    this.set({
      ...this.state,
      phase: "failed",
      connectedAt: undefined,
      error:
        lastError ??
        new DeskError(
          "The reconnect window closed. Check the session status.",
          "RECONNECT_EXPIRED",
        ),
    });
    this.onChanged(workspace);
  }

  private dropped() {
    if (
      this.state.phase === "idle" ||
      !["active", "connecting", "reconnecting"].includes(this.state.phase)
    )
      return;
    const state = this.state;
    const duration = this.elapsed();
    this.closePeer();
    this.capture(false);
    this.set({
      ...state,
      phase: "reconnecting",
      duration,
      connectedAt: undefined,
      audioBlocked: false,
    });
    void this.connect(state.workspace, state.id, undefined, this.replaceWork());
  }

  elapsed() {
    if (this.state.phase === "idle") return 0;
    return (
      this.state.duration +
      (this.state.connectedAt
        ? Math.floor((Date.now() - this.state.connectedAt) / 1000)
        : 0)
    );
  }

  mute() {
    if (this.state.phase !== "active") return;
    const muted = !this.state.muted;
    this.capture(!muted);
    this.set({ ...this.state, muted });
  }

  play() {
    return this.peer?.play();
  }

  end() {
    if (
      this.state.phase === "idle" ||
      this.state.phase === "ended" ||
      this.state.phase === "ending"
    )
      return;
    const state = this.state;
    const duration = this.elapsed();
    const signal = this.replaceWork();
    this.stopMicrophone();
    this.peer?.quiet();
    this.set({
      ...state,
      phase: "ending",
      duration,
      connectedAt: undefined,
      error: undefined,
    });
    if (!this.peer?.hangup()) this.closePeer();
    void this.reconcile(state.workspace, state.id, signal);
  }

  checkEnd() {
    if (this.state.phase !== "ending") return;
    const { workspace, id } = this.state;
    this.set({ ...this.state, error: undefined });
    void this.reconcile(workspace, id, this.replaceWork());
  }

  private async reconcile(workspace: string, id: string, signal: AbortSignal) {
    const deadline = Date.now() + 110_000;
    // Allow an open channel to deliver call.ended, but close it after a short
    // grace even if that message is lost. Desk remains authoritative.
    for (let count = 0; Date.now() < deadline && !signal.aborted; count++) {
      try {
        await pause(count === 0 ? 850 : 2300, signal);
        if (count >= 1) this.closePeer();
        const session = await this.sessions.get(workspace, id, signal);
        if (terminal(session.status)) {
          this.finish(session);
          return;
        }
      } catch (error) {
        if (signal.aborted) return;
        const failure = normalize(error);
        if (
          [403, 404].includes(failure.status) ||
          failure.code === "AUTH_CHANGED"
        )
          break;
        if (failure.retryAfterMs)
          await pause(Math.min(failure.retryAfterMs, 30_000), signal).catch(
            () => {},
          );
      }
    }
    if (!signal.aborted && this.state.phase === "ending") {
      this.closePeer();
      this.set({
        ...this.state,
        error: new DeskError(
          "Desk has not confirmed closure yet.",
          "END_UNCONFIRMED",
        ),
      });
    }
  }

  private finish(session: Session) {
    if (this.state.phase === "idle") return;
    this.clearResources();
    this.set({
      ...this.state,
      phase: session.status === "failed" ? "failed" : "ended",
      duration: session.duration_seconds ?? 0,
      connectedAt: undefined,
      confirmed: true,
      error: undefined,
    });
    this.onChanged(session.workspace_id);
  }

  private ended(duration: number) {
    if (this.state.phase === "idle") return;
    const state = this.state;
    this.clearResources();
    this.set({
      ...state,
      phase: "ended",
      duration,
      connectedAt: undefined,
      confirmed: true,
      error: undefined,
    });
    this.onChanged(state.workspace);
  }

  private clearResources() {
    this.work?.abort();
    this.closePeer();
    this.stopMicrophone();
  }

  dispose = () => {
    this.clearResources();
    this.set(idle);
  };
}
