import { z } from "zod";
import { DeskError } from "@/sdk/http";
import type { Grant } from "@/sdk/sessions";
import type { VoiceService } from "@/sdk/voice";

const message = z.object({
  label: z.string().optional(),
  type: z.string(),
  id: z.string().optional(),
  response_id: z.string().optional(),
  segment: z.number().int().positive().optional(),
  message: z.object({ type: z.string() }).optional(),
  status: z.string().optional(),
  duration_seconds: z.number().int().nonnegative().optional(),
});
const stun = (process.env.NEXT_PUBLIC_TUTOR_STUN_URLS ?? "")
  .split(",")
  .map((item) => item.trim())
  .filter((item) => /^stuns?:[a-z\d.[\]:-]+$/i.test(item));

export function waitForEvent(
  target: EventTarget,
  event: string,
  done: () => boolean,
  signal: AbortSignal,
) {
  return new Promise<void>((resolve, reject) => {
    function clean() {
      target.removeEventListener(event, check);
      signal.removeEventListener("abort", abort);
    }
    function abort() {
      clean();
      reject(signal.reason);
    }
    function check() {
      if (done()) {
        clean();
        resolve();
      }
    }
    if (signal.aborted) return abort();
    target.addEventListener(event, check);
    signal.addEventListener("abort", abort, { once: true });
    check();
  });
}

export class VoicePeer {
  private readonly connection = new RTCPeerConnection({
    iceServers: stun.length ? [{ urls: stun }] : [],
  });
  private readonly channel = this.connection.createDataChannel("data");
  private readonly events = new AbortController();
  private readonly remote = new MediaStream();
  private readonly audio = new Audio();
  private ping?: ReturnType<typeof setInterval>;
  private botReady = false;
  private established = false;
  private audioBlocked = false;
  private pendingPlayback?: { responseId: string; segment: number };
  private readonly ackedSegments = new Map<string, number>();
  private readonly cancelledResponses = new Set<string>();
  private readonly readyId = crypto.randomUUID();

  constructor(
    private readonly voice: VoiceService,
    stream: MediaStream,
    private readonly onLost: () => void,
    private readonly onEnded: (duration: number) => void,
    private readonly onAudio: (blocked: boolean) => void,
  ) {
    const { signal } = this.events;
    this.audio.autoplay = true;
    this.audio.srcObject = this.remote;
    this.audio.addEventListener("playing", () => this.flushPlaybackProgress(), {
      signal,
    });
    this.audio.addEventListener(
      "timeupdate",
      () => this.flushPlaybackProgress(),
      { signal },
    );
    for (const track of stream.getAudioTracks())
      this.connection.addTrack(track, stream);
    this.connection.addEventListener(
      "track",
      ({ track }) => {
        if (track.kind !== "audio") return;
        this.remote.addTrack(track);
        void this.play();
      },
      { signal },
    );
    this.connection.addEventListener(
      "connectionstatechange",
      () => {
        if (
          ["closed", "failed", "disconnected"].includes(
            this.connection.connectionState,
          )
        )
          this.lost();
      },
      { signal },
    );
    this.channel.addEventListener("close", () => this.lost(), { signal });
    this.channel.addEventListener(
      "open",
      () => {
        this.sendPing();
        this.ping = setInterval(() => this.sendPing(), 1000);
        this.channel.send(
          JSON.stringify({
            label: "rtvi-ai",
            type: "client-ready",
            id: this.readyId,
            data: { version: "2.5.0", about: { library: "Samebench web" } },
          }),
        );
      },
      { signal },
    );
    this.channel.addEventListener(
      "message",
      (event) => {
        if (typeof event.data !== "string" || event.data.length > 64_000)
          return;
        try {
          const parsed = message.safeParse(JSON.parse(event.data));
          if (!parsed.success) return;
          const data = parsed.data;
          if (
            data.label === "rtvi-ai" &&
            data.type === "bot-ready" &&
            data.id === this.readyId
          )
            this.botReady = true;
          if (
            data.type === "call.ended" &&
            data.status === "ended" &&
            data.duration_seconds !== undefined
          ) {
            this.onEnded(data.duration_seconds);
          }
          if (data.type === "signalling" && data.message?.type === "peerLeft")
            this.lost();
          if (data.type === "playback.cancel" && data.response_id) {
            this.cancelPlayback(data.response_id);
          }
          if (
            data.type === "playback.segment" &&
            data.response_id &&
            data.segment !== undefined
          ) {
            this.queuePlaybackProgress(data.response_id, data.segment);
          }
        } catch {
          // Ignore non-protocol data.
        }
      },
      { signal },
    );
  }

  private cancelPlayback(responseId: string) {
    this.cancelledResponses.add(responseId);
    if (this.cancelledResponses.size > 64) {
      const oldest = this.cancelledResponses.values().next().value;
      if (oldest) this.cancelledResponses.delete(oldest);
    }
    if (this.pendingPlayback?.responseId === responseId) {
      this.pendingPlayback = undefined;
    }
  }

  private queuePlaybackProgress(responseId: string, segment: number) {
    if (this.cancelledResponses.has(responseId)) return;
    const acked = this.ackedSegments.get(responseId) ?? 0;
    if (segment <= acked) return;
    if (
      this.pendingPlayback?.responseId === responseId &&
      segment <= this.pendingPlayback.segment
    )
      return;
    this.pendingPlayback = { responseId, segment };
    this.flushPlaybackProgress();
  }

  private flushPlaybackProgress() {
    const pending = this.pendingPlayback;
    if (!pending) return;
    if (this.cancelledResponses.has(pending.responseId)) {
      console.debug("[voice] playback.progress skipped: response_cancelled", {
        responseId: pending.responseId,
        segment: pending.segment,
      });
      this.pendingPlayback = undefined;
      return;
    }
    if (
      this.channel.readyState !== "open" ||
      this.audioBlocked ||
      this.audio.paused ||
      this.audio.ended
    ) {
      console.debug("[voice] playback.progress deferred", {
        responseId: pending.responseId,
        segment: pending.segment,
        channelState: this.channel.readyState,
        audioBlocked: this.audioBlocked,
        audioPaused: this.audio.paused,
        audioEnded: this.audio.ended,
      });
      return;
    }
    const acked = this.ackedSegments.get(pending.responseId) ?? 0;
    if (pending.segment <= acked) {
      this.pendingPlayback = undefined;
      return;
    }
    try {
      this.channel.send(
        JSON.stringify({
          type: "playback.progress",
          response_id: pending.responseId,
          segment: pending.segment,
        }),
      );
      this.ackedSegments.set(pending.responseId, pending.segment);
      if (this.ackedSegments.size > 64) {
        const oldest = this.ackedSegments.keys().next().value;
        if (oldest) this.ackedSegments.delete(oldest);
      }
      this.pendingPlayback = undefined;
    } catch (error) {
      console.warn("[voice] playback.progress send failed", {
        responseId: pending.responseId,
        segment: pending.segment,
        error: error instanceof Error ? error.name : "unknown",
      });
      // Retry on the next audio event or segment while the channel stays open.
    }
  }

  private sendPing() {
    if (this.channel.readyState === "open") this.channel.send("ping");
  }

  private lost() {
    if (this.established) {
      this.established = false;
      this.onLost();
    } else {
      this.events.abort(
        new DeskError(
          "The peer disconnected before the session was ready.",
          "PEER_DROPPED",
        ),
      );
    }
  }

  async open(grant: Grant, signal: AbortSignal) {
    const deadline = AbortSignal.timeout(
      Math.min(20_000, grant.voice.expires_in * 1000),
    );
    const negotiated = AbortSignal.any([signal, deadline, this.events.signal]);
    try {
      await this.connection.setLocalDescription(
        await this.connection.createOffer(),
      );
      await waitForEvent(
        this.connection,
        "icegatheringstatechange",
        () => this.connection.iceGatheringState === "complete",
        negotiated,
      );
      const sdp = this.connection.localDescription?.sdp;
      if (!sdp)
        throw new DeskError(
          "Could not prepare a WebRTC offer.",
          "INVALID_OFFER",
        );
      const answer = await this.voice.offer(grant.voice, sdp, negotiated);
      negotiated.throwIfAborted();
      await this.connection.setRemoteDescription({
        type: answer.type,
        sdp: answer.sdp,
      });
      await Promise.all([
        waitForEvent(
          this.connection,
          "connectionstatechange",
          () => this.connection.connectionState === "connected",
          negotiated,
        ),
        waitForEvent(this.channel, "message", () => this.botReady, negotiated),
      ]);
      negotiated.throwIfAborted();
      this.established = true;
    } catch (error) {
      if (deadline.aborted)
        throw new DeskError(
          "Tutor did not connect before the grant expired.",
          "VOICE_TIMEOUT",
        );
      throw error;
    }
  }

  async play() {
    try {
      await this.audio.play();
      this.audioBlocked = false;
    } catch {
      this.audioBlocked = !this.events.signal.aborted;
    }
    if (!this.events.signal.aborted) this.onAudio(this.audioBlocked);
  }

  hangup() {
    if (this.channel.readyState !== "open") return false;
    try {
      this.channel.send(
        JSON.stringify({
          type: "call.hangup",
          request_id: crypto.randomUUID(),
        }),
      );
      return true;
    } catch {
      return false;
    }
  }

  quiet() {
    this.audio.pause();
  }

  dispose() {
    this.events.abort();
    clearInterval(this.ping);
    this.pendingPlayback = undefined;
    this.ackedSegments.clear();
    this.cancelledResponses.clear();
    this.quiet();
    this.audio.srcObject = null;
    this.channel.close();
    this.connection.close();
  }
}
