import assert from "node:assert/strict";
import { test } from "node:test";
import { reachedRtpBoundary } from "../src/lib/voice/peer";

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
