import assert from "node:assert/strict";
import { test } from "node:test";
import { reachedRtpBoundary, VoicePeer } from "../src/lib/voice/peer";

test("RTP playback requires the receiver to reach the target packet", () => {
  assert.equal(reachedRtpBoundary(999, 1000), false);
  assert.equal(reachedRtpBoundary(1000, 1000), true);
  assert.equal(reachedRtpBoundary(1960, 1000), true);
  assert.equal(reachedRtpBoundary(Number.NaN, 1000), false);
});

test("RTP playback handles the 32-bit timestamp rollover", () => {
  assert.equal(reachedRtpBoundary(0xfffffff0, 16), false);
  assert.equal(reachedRtpBoundary(16, 0xfffffff0), true);
});

test("a missed boundary blocks only its own cumulative response", () => {
  const sent: string[] = [];
  const boundary = (
    responseId: string,
    segment: number,
    startTimestamp: number,
  ) => ({
    responseId,
    segment,
    startTimestamp,
    timestamp: startTimestamp + 10,
    ssrc: 1,
  });
  const pendingPlayback = [
    boundary("a", 1, 100),
    boundary("a", 2, 200),
    boundary("b", 1, 300),
  ];
  const peer = Object.assign(Object.create(VoicePeer.prototype), {
    channel: {
      readyState: "open",
      send: (data: string) => sent.push(JSON.parse(data).response_id),
    },
    audio: { volume: 1 },
    connection: { connectionState: "connected" },
    activeSince: new Map([[1, 150]]),
    ackedSegments: new Map(),
    cancelledResponses: new Set(),
    audioReceiver: {
      getSynchronizationSources: () => [{ source: 1, rtpTimestamp: 400 }],
    },
    pendingPlayback,
  });
  peer.flushPlaybackProgress();
  peer.flushPlaybackProgress();
  assert.deepEqual(sent, ["b"]);
  peer.cancelPlayback("a");
  assert.equal(pendingPlayback.length, 0);
});
