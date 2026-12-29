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
  ssrc: z.number().int().min(0).max(0xffffffff).optional(),
  rtp_timestamp: z.number().int().min(0).max(0xffffffff).optional(),
  start_rtp_timestamp: z.number().int().min(0).max(0xffffffff).optional(),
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

type PlaybackBoundary = {
  responseId: string;
  segment: number;
  ssrc: number;
  timestamp: number;
  startTimestamp: number;
};

export function reachedRtpBoundary(observed: number, target: number) {
  return Number.isInteger(observed) && (observed - target) >>> 0 < 0x80000000;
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
  private readonly pendingPlayback: PlaybackBoundary[] = [];
  private playbackPoll?: ReturnType<typeof setInterval>;
  private audioReceiver?: RTCRtpReceiver;
  private readonly activeSince = new Map<number, number>();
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
    for (const event of [
      "pause",
      "waiting",
      "ended",
      "emptied",
      "volumechange",
    ]) {
      this.audio.addEventListener(event, () => this.activeSince.clear(), {
        signal,
      });
    }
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
      ({ track, receiver }) => {
        if (track.kind !== "audio") return;
        this.audioReceiver = receiver;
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
        this.playbackPoll = setInterval(() => this.flushPlaybackProgress(), 20);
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
            data.segment !== undefined &&
            data.ssrc !== undefined &&
            data.rtp_timestamp !== undefined &&
            data.start_rtp_timestamp !== undefined
          ) {
            this.queuePlaybackProgress({
              responseId: data.response_id,
              segment: data.segment,
              ssrc: data.ssrc,
              timestamp: data.rtp_timestamp,
              startTimestamp: data.start_rtp_timestamp,
            });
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
    for (let i = this.pendingPlayback.length - 1; i >= 0; i--) {
      if (this.pendingPlayback[i].responseId === responseId)
        this.pendingPlayback.splice(i, 1);
    }
  }

  private queuePlaybackProgress(boundary: PlaybackBoundary) {
    if (this.cancelledResponses.has(boundary.responseId)) return;
    if (boundary.segment <= (this.ackedSegments.get(boundary.responseId) ?? 0))
      return;
    if (
      this.pendingPlayback.some(
        (item) =>
          item.responseId === boundary.responseId &&
          item.segment === boundary.segment,
      )
    )
      return;
    this.pendingPlayback.push(boundary);
    this.flushPlaybackProgress();
  }

  private flushPlaybackProgress() {
    if (
      this.channel.readyState !== "open" ||
      this.audioBlocked ||
      this.audio.paused ||
      this.audio.ended ||
      this.audio.muted ||
      this.audio.volume === 0 ||
      this.connection.connectionState !== "connected"
    ) {
      this.activeSince.clear();
      return;
    }
    const sources = this.audioReceiver?.getSynchronizationSources() ?? [];
    for (const source of sources) {
      if (
        Number.isInteger(source.rtpTimestamp) &&
        !this.activeSince.has(source.source)
      )
        this.activeSince.set(source.source, source.rtpTimestamp);
    }
    // Tutor confirms a cumulative prefix per response. Never skip a gap
    // within a response, but let unrelated responses make progress.
    const blocked = new Set<string>();
    for (let i = 0; i < this.pendingPlayback.length; ) {
      const pending = this.pendingPlayback[i];
      const source = sources.find((item) => item.source === pending.ssrc);
      const since = this.activeSince.get(pending.ssrc);
      if (
        blocked.has(pending.responseId) ||
        since === undefined ||
        !reachedRtpBoundary(pending.startTimestamp, since) ||
        !source ||
        !reachedRtpBoundary(source.rtpTimestamp, pending.timestamp)
      ) {
        blocked.add(pending.responseId);
        i++;
        continue;
      }
      try {
        this.channel.send(
          JSON.stringify({
            type: "playback.progress",
            response_id: pending.responseId,
            segment: pending.segment,
            ssrc: pending.ssrc,
            rtp_timestamp: source.rtpTimestamp,
          }),
        );
      } catch {
        return;
      }
      this.ackedSegments.set(pending.responseId, pending.segment);
      if (this.ackedSegments.size > 64) {
        const oldest = this.ackedSegments.keys().next().value;
        if (oldest) this.ackedSegments.delete(oldest);
      }
      this.pendingPlayback.splice(i, 1);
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
    this.flushPlaybackProgress();
    this.audio.pause();
  }

  dispose() {
    this.events.abort();
    clearInterval(this.ping);
    clearInterval(this.playbackPoll);
    this.pendingPlayback.length = 0;
    this.ackedSegments.clear();
    this.cancelledResponses.clear();
    this.quiet();
    this.audio.srcObject = null;
    this.channel.close();
    this.connection.close();
  }
}
