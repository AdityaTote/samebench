import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir, readFile } from "node:fs/promises";
import { chromium } from "playwright";

const origin = process.env.SAMEBENCH_TEST_WEB;
if (!origin || new URL(origin).hostname !== "localhost") {
  throw new Error(
    "Set SAMEBENCH_TEST_WEB to an isolated localhost web instance.",
  );
}
const images = process.env.SAMEBENCH_TEST_SCREENSHOTS;
const phase = process.env.SAMEBENCH_TEST_PHASE ?? "1";
const testSources = ["2", "3", "4"].includes(phase);
const testVoice = ["3", "4"].includes(phase);
const testReview = phase === "4";
if (images) await mkdir(images, { recursive: true });
const browser = await chromium.launch({
  args: [
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
  ],
});
const context = await browser.newContext({
  viewport: { width: 1440, height: 960 },
});
if (testVoice)
  await context.addInitScript(() => {
    const native = navigator.mediaDevices?.getUserMedia.bind(
      navigator.mediaDevices,
    );
    if (native)
      navigator.mediaDevices.getUserMedia = (options) =>
        window.samebenchDenyMic
          ? Promise.reject(
              new DOMException("Fixture denial", "NotAllowedError"),
            )
          : native(options).then((stream) => {
              window.samebenchTestStream = stream;
              return stream;
            });
    const Peer = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends Peer {
      constructor(configuration) {
        super(configuration);
        window.samebenchTestPeer = this;
      }
      createDataChannel(...args) {
        const channel = super.createDataChannel(...args);
        const send = channel.send.bind(channel);
        channel.send = (data) => {
          if (typeof data === "string" && data.includes("playback.progress")) {
            window.samebenchPlaybackProgress ??= [];
            window.samebenchPlaybackProgress.push(JSON.parse(data));
          }
          return send(data);
        };
        channel.addEventListener("message", (event) => {
          if (
            window.samebenchIgnoreEnded &&
            typeof event.data === "string" &&
            event.data.includes("call.ended")
          )
            event.stopImmediatePropagation();
        });
        window.samebenchTestChannel = channel;
        return channel;
      }
    };
  });
const page = await context.newPage();
const pageErrors = [];
page.on("pageerror", (error) => pageErrors.push(error.message));
const email = `web-${randomUUID()}@example.com`;
const password = "isolated-browser-test-passphrase";
const title = "Distributed systems · वितरित प्रणाली";

async function capture(name, target = page, mobile = false) {
  if (images) {
    await target.evaluate(() => document.fonts.ready.then(() => undefined));
    await target.screenshot({
      path: `${images}/${name}-${mobile ? "mobile" : "desktop"}.png`,
    });
  }
}

async function heading(name, target = page) {
  await target.getByRole("heading", { name, exact: true }).first().waitFor();
}

async function responsive(name) {
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: width < 768 ? 844 : 960 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    );
    assert.equal(overflow, false, `${name} overflows at ${width}px`);
    if (width === 390 || width === 1440)
      await capture(name, page, width === 390);
  }
}

async function verifyReview(workspaceUrl) {
  const review = page.getByRole("navigation", { name: "Session review" });
  await page
    .getByText("Your lesson report is being prepared.", { exact: false })
    .waitFor();
  await review.getByRole("link", { name: "Transcript" }).click();
  await page.getByText("Confirmed fixture turn 01", { exact: true }).waitFor();
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download transcript" }).click();
  const download = await downloadPromise;
  const path = await download.path();
  assert.ok(path);
  const exported = JSON.parse(await readFile(path, "utf8"));
  assert.ok(exported.turns.length >= 21);
  assert.ok(exported.turns.some((turn) => turn.speaker === "user"));
  const agentTurns = exported.turns.filter((turn) => turn.speaker === "agent");
  assert.deepEqual(
    agentTurns.map((turn) => turn.content),
    ["Confirmed fixture turn 21", "Reconnect fixture reply"],
  );
  const [agent, resumedAgent] = agentTurns;
  assert.ok(agent?.interrupted && agent.citations.length > 0);
  assert.ok(resumedAgent.start_ms >= agent.end_ms);
  assert.ok(
    exported.turns.every(
      (turn, index) =>
        index === 0 || turn.sequence_no > exported.turns[index - 1].sequence_no,
    ),
  );
  await page.getByRole("button", { name: "Load more turns" }).click();
  const lastTurn = page
    .getByRole("listitem")
    .filter({ hasText: "Confirmed fixture turn 21" });
  await lastTurn.getByText("Interrupted", { exact: false }).waitFor();
  await lastTurn.getByText("Line 1–2", { exact: false }).waitFor();
  await responsive("transcript");
  await review.getByRole("link", { name: "Summary" }).click();
  await heading("What you covered");
  await heading("Replication review");
  await page
    .getByText("Some post-call processing did not complete.", { exact: false })
    .waitFor();
  await responsive("summary");
  await review.getByRole("link", { name: "Notes" }).click();
  await heading("Replication");
  assert.equal(
    await page
      .locator(
        ".lesson-markdown img, .lesson-markdown a, .lesson-markdown script",
      )
      .count(),
    0,
  );
  await responsive("notes-reader");
  await page.goto(`${workspaceUrl}/notes`);
  await page.getByRole("link", { name: /Replication review/ }).click();
  await heading("Lesson notes");
  assert.equal(new URL(page.url()).searchParams.get("view"), "notes");
  await page.goto(`${workspaceUrl}/notes`);
  await heading("Notes");
  await page.getByRole("link", { name: /Replication review/ }).waitFor();
  await responsive("workspace-notes");
}

async function verifyAccount(workspaceUrl) {
  await page.goto(`${origin}/settings`);
  await heading("Settings");
  await page.getByLabel("Display name").fill("Learner updated");
  await page.getByLabel("Preferred language").selectOption("mr-IN");
  await page.getByLabel("Pace", { exact: true }).selectOption("slow");
  await page.getByLabel("Profile photo").setInputFiles({
    name: "replacement.png",
    mimeType: "image/png",
    buffer: Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAFElEQVR4nGNUsDdngAEmBiSAmwMAHjkAnoz1RL4AAAAASUVORK5CYII=",
      "base64",
    ),
  });
  await page.getByRole("button", { name: "Save changes" }).click();
  await page.getByText("Profile saved.", { exact: true }).waitFor();
  await page.reload();
  await page.getByRole("button", { name: "Remove photo" }).waitFor();
  assert.equal(
    await page.getByLabel("Display name").inputValue(),
    "Learner updated",
  );
  assert.equal(
    await page.getByLabel("Preferred language").inputValue(),
    "mr-IN",
  );
  assert.equal(
    await page.getByLabel("Pace", { exact: true }).inputValue(),
    "slow",
  );
  await responsive("profile");
  await page.getByRole("button", { name: "Remove photo" }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await page.getByText("Profile saved.", { exact: true }).waitFor();
  await page
    .getByRole("button", { name: "Remove photo" })
    .waitFor({ state: "hidden" });

  const google = "**/o/oauth2/v2/auth?**";
  await page.route(google, async (route) => {
    const target = new URL(route.request().url());
    assert.equal(target.origin, "https://accounts.google.com");
    assert.equal(target.searchParams.get("code_challenge_method"), "S256");
    const callback = new URL(target.searchParams.get("redirect_uri"));
    assert.equal(callback.origin, origin);
    callback.searchParams.set("error", "access_denied");
    callback.searchParams.set("state", target.searchParams.get("state"));
    await route.fulfill({ status: 302, headers: { location: callback.href } });
  });

  await page.getByRole("button", { name: "Link Google", exact: true }).click();
  await page.getByLabel("Current password").fill("incorrect-password");
  await page.getByRole("button", { name: "Continue to Google" }).click();
  await page.getByRole("dialog").getByRole("alert").waitFor();
  await page.getByLabel("Current password").fill(password);
  await page.getByRole("button", { name: "Continue to Google" }).click();
  await page
    .getByText("Google authorization was cancelled or declined.")
    .waitFor();
  assert.equal(new URL(page.url()).search, "");
  await page.getByRole("link", { name: "Return to Settings" }).click();
  await page
    .getByRole("navigation", { name: "Settings sections" })
    .getByRole("link", { name: "Usage" })
    .click();
  await heading("Trial plan");
  await page.getByText("Settled time", { exact: true }).waitFor();
  await page.getByRole("link", { name: "View session" }).first().waitFor();
  await responsive("usage");
  const beforeReset = await page
    .locator("progress[aria-label='Connected time used']")
    .getAttribute("value");
  assert.ok(Number(beforeReset) > 0, "The lesson settled connected time.");
  await page
    .getByRole("navigation", { name: "Settings sections" })
    .getByRole("link", { name: "Profile" })
    .click();
  await page
    .getByRole("button", { name: "Reset profile", exact: true })
    .click();
  await page
    .getByRole("dialog", { name: "Reset your profile?" })
    .getByRole("button", { name: "Reset profile" })
    .click();
  await heading("A little about you");
  assert.equal(await page.getByLabel("Display name").inputValue(), "");
  await page.getByLabel("Display name").fill("Learner after reset");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByRole("button", { name: "Finish setup" }).click();
  await page
    .getByRole("link", { name: new RegExp(title) })
    .first()
    .waitFor();
  await page.goto(`${origin}/settings?view=usage`);
  const settled = page.locator("progress[aria-label='Connected time used']");
  await settled.waitFor();
  assert.equal(await settled.getAttribute("value"), beforeReset);
  await page.goto(workspaceUrl);
  await heading(title);
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await heading("Welcome back");
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await page
    .getByText("Google authorization was cancelled or declined.")
    .waitFor();
  assert.equal(new URL(page.url()).search, "");
  await page.getByRole("link", { name: "Return to sign in" }).click();
  await heading("Welcome back");
  await page.unroute(google);
  let callbacks = 0;
  const count = (request) => {
    if (
      request.method() === "POST" &&
      new URL(request.url()).pathname === "/api/v1/auth/oauth/google/callback"
    )
      callbacks++;
  };
  page.on("request", count);
  await page.goto(
    `${origin}/auth/google/callback?code=fixture-invalid&state=fixture-invalid`,
  );
  await page
    .getByRole("main")
    .getByRole("alert")
    .filter({ hasText: "OAuth transaction is invalid or expired." })
    .waitFor();
  assert.equal(new URL(page.url()).search, "");
  assert.equal(callbacks, 1);
  page.off("request", count);
  await page.getByRole("link", { name: "Return to sign in" }).click();
  await heading("Welcome back");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await heading("Your workspaces");
  await page.goto(workspaceUrl);
  await heading(title);
}

async function verifySources(workspaceUrl) {
  await page.getByRole("link", { name: "Edit workspace" }).click();
  await heading("Edit workspace");
  await page
    .getByLabel("Tutor instructions")
    .fill("Ask one short question at a time.");
  await capture("workspace-edit");
  await page.getByRole("button", { name: "Save changes" }).click();
  await heading(title);
  await page.goto(`${workspaceUrl}/sources`);
  await heading("No sources yet");
  await capture("sources-empty");
  await page.getByRole("link", { name: "Add your first source" }).click();
  await heading("Add source");
  await capture("add-file");
  await page.getByRole("button", { name: "Link", exact: true }).click();
  await page
    .getByText("Link ingestion is unavailable", { exact: false })
    .waitFor();
  await capture("add-link-disabled");
  await page.getByRole("button", { name: "Paste text" }).click();
  await page.getByLabel("Source title").fill("Replication notes");
  await page
    .getByLabel("Source text")
    .fill(
      "Replicas copy a log. A leader can replicate an entry to a majority.",
    );
  await capture("add-text");
  await page.getByRole("button", { name: "Add source", exact: true }).click();
  const paste = page
    .getByRole("listitem")
    .filter({ hasText: "Replication notes" });
  await paste.getByText("Ready", { exact: true }).waitFor({ timeout: 60_000 });

  await page.getByRole("link", { name: "Add source", exact: true }).click();
  await heading("Add source");
  await page.getByRole("button", { name: "File", exact: true }).click();
  await page.getByLabel("Choose a file").setInputFiles({
    name: "replica-log.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(
      "A replica persists ordered log entries before applying them.",
    ),
  });
  let duplicateChecked = false;
  let putChecked = false;
  await page.route(
    "**/api/v1/sources/*/versions/*/complete",
    async (route) => {
      const first = await route.fetch();
      if (first.status() !== 202) {
        await route.fulfill({ response: first });
        return;
      }
      const second = await route.fetch();
      assert.equal(second.status(), 200);
      assert.equal(
        (await first.json()).data.job_id,
        (await second.json()).data.job_id,
      );
      duplicateChecked = true;
      await route.fulfill({ response: second });
    },
    { times: 1 },
  );
  page.on("request", async (request) => {
    if (request.method() !== "PUT") return;
    const headers = await request.allHeaders();
    assert.equal(headers.authorization, undefined);
    assert.equal(headers.cookie, undefined);
    putChecked = true;
  });
  await page.getByRole("button", { name: "Upload file" }).click();
  const upload = page.getByRole("listitem").filter({ hasText: "replica-log" });
  await upload.getByText("Ready", { exact: true }).waitFor({ timeout: 60_000 });
  assert.ok(putChecked && duplicateChecked);
  await capture("sources");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("sources", page, true);
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    true,
  );
  await page.setViewportSize({ width: 1440, height: 960 });

  await paste
    .getByRole("button", { name: "Actions for Replication notes" })
    .click();
  await paste.getByRole("link", { name: "Replace content" }).click();
  await page
    .getByLabel("Source text")
    .fill("A synthetic replacement failure should preserve the original.");
  await page.getByRole("button", { name: "Submit replacement" }).click();
  await paste.getByText("Processing failed").waitFor({ timeout: 60_000 });
  await paste.getByText("Version 1 is still searchable").waitFor();
  await paste
    .getByRole("button", { name: "Actions for Replication notes" })
    .click();
  await paste.getByRole("button", { name: "Rename", exact: true }).click();
  await page.getByLabel("Source name").fill("Renamed replication notes");
  await page.getByRole("button", { name: "Save name" }).click();
  await page.getByText("Renamed replication notes", { exact: true }).waitFor();

  await upload.getByRole("button", { name: /Actions for replica-log/ }).click();
  await upload
    .getByRole("button", { name: "Remove source", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "Remove source?" });
  await dialog.waitFor();
  await capture("source-remove");
  assert.equal(
    await dialog
      .getByRole("button", { name: "Cancel" })
      .evaluate((element) => element === document.activeElement),
    true,
  );
  await dialog
    .getByRole("button", { name: "Remove source", exact: true })
    .click();
  await upload.waitFor({ state: "hidden" });

  await page.goto(`${workspaceUrl}/settings`);
  await heading("Edit workspace");
  assert.equal(
    await page.getByLabel("Tutor instructions").inputValue(),
    "Ask one short question at a time.",
  );
  await page.goto(`${origin}/workspaces/new`);
  await heading("New workspace");
  await page.getByLabel("Workspace name").fill("Disposable workspace");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await heading("Disposable workspace");
  await page.getByRole("link", { name: "Edit workspace" }).click();
  await page.getByRole("button", { name: "Remove workspace" }).click();
  await page
    .getByRole("dialog", { name: "Remove workspace?" })
    .getByRole("button", { name: "Remove workspace" })
    .click();
  await heading("Your workspaces");
  await page
    .getByRole("link", { name: "Disposable workspace" })
    .waitFor({ state: "hidden" });
  await page.goto(workspaceUrl);
  await heading(title);
}

async function verifySessions(workspaceUrl) {
  let admissions = 0;
  let offers = 0;
  let renewals = 0;
  let isolatedGrant = false;
  let deskBearer;
  page.on("request", async (request) => {
    if (request.method() !== "POST") return;
    const url = new URL(request.url());
    const headers = await request.allHeaders();
    if (
      url.pathname ===
      `${new URL(workspaceUrl).pathname.replace("/workspaces", "/api/v1/workspaces")}/sessions`
    ) {
      admissions++;
      deskBearer = headers.authorization;
    }
    if (url.pathname.endsWith("/join-token")) renewals++;
    if (url.pathname === "/signaling") {
      offers++;
      isolatedGrant = Boolean(
        headers.authorization &&
          headers.authorization !== deskBearer &&
          !headers.cookie,
      );
    }
  });
  await page.getByRole("link", { name: "Start session" }).click();
  await heading("Session setup");
  await capture("session-setup");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("session-setup", page, true);
  await page.setViewportSize({ width: 1440, height: 960 });
  const join = page.getByRole("button", { name: "Join session" });
  assert.ok(await join.isDisabled());
  assert.equal(admissions, 0);
  await page.evaluate(() => {
    window.samebenchDenyMic = true;
  });
  await page.getByRole("button", { name: "Check microphone" }).click();
  await page.getByText("Allow microphone access", { exact: false }).waitFor();
  await capture("microphone-blocked");
  assert.ok(await join.isDisabled());
  assert.equal(admissions, 0);
  await page.evaluate(() => {
    window.samebenchDenyMic = false;
  });
  await page.getByRole("button", { name: "Try microphone again" }).click();
  await page.getByText("Ready to join", { exact: true }).waitFor();
  await page
    .getByLabel("What would you like to cover?")
    .fill("Check my understanding of replication.");
  await join.evaluate((button) => {
    button.click();
    button.click();
  });
  await page
    .getByText("Connected", { exact: true })
    .waitFor({ timeout: 65_000 });
  const liveUrl = page.url();
  assert.equal(admissions, 1);
  assert.equal(offers, 1);
  assert.ok(isolatedGrant);
  await page.waitForFunction(async () =>
    Array.from((await window.samebenchTestPeer.getStats()).values()).some(
      (stat) =>
        stat.type === "inbound-rtp" &&
        stat.kind === "audio" &&
        stat.packetsReceived > 0,
    ),
  );
  assert.equal(await page.getByText("Unconfirmed fixture phrase").count(), 0);
  await capture("live");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture("live", page, true);
  const end = page.getByRole("button", { name: "End", exact: true });
  assert.ok(await end.isVisible());
  assert.ok((await end.boundingBox()).y < 844);
  await page.getByRole("button", { name: "Mute", exact: true }).click();
  assert.ok(
    await page.evaluate(
      () => !window.samebenchTestStream.getAudioTracks()[0].enabled,
    ),
  );
  await page.getByRole("button", { name: "Unmute", exact: true }).click();
  await page.getByRole("button", { name: "Sources", exact: true }).click();
  await page.getByRole("dialog", { name: "Workspace sources" }).waitFor();
  await page.keyboard.press("Escape");
  await page.waitForFunction(
    () => (window.samebenchPlaybackProgress ?? []).length > 0,
  );
  await page.evaluate(() => window.samebenchTestChannel.close());
  await page.getByText("Reconnecting…", { exact: true }).waitFor();
  await capture("reconnecting", page, true);
  await page
    .getByText("Connected", { exact: true })
    .waitFor({ timeout: 35_000 });
  assert.equal(page.url(), liveUrl);
  assert.equal(admissions, 1);
  assert.ok(renewals >= 1 && offers >= 2);
  if (testReview) await page.getByText(/00:0[2-9] · /).waitFor();
  await page.evaluate(() => {
    window.samebenchIgnoreEnded = true;
  });
  await end.click();
  assert.ok(
    await page.evaluate(() =>
      window.samebenchTestStream
        .getTracks()
        .every((track) => track.readyState === "ended"),
    ),
  );
  await page
    .getByText("Session ended", { exact: true })
    .waitFor({ timeout: 15_000 });
  const progress = await page.evaluate(
    () => window.samebenchPlaybackProgress ?? [],
  );
  assert.ok(progress.length > 0, "Expected a confirmed RTP playback boundary");
  assert.ok(
    progress.every(
      (item) =>
        item.type === "playback.progress" &&
        typeof item.response_id === "string" &&
        Number.isInteger(item.segment) &&
        item.segment > 0 &&
        Number.isInteger(item.ssrc) &&
        Number.isInteger(item.rtp_timestamp),
    ),
  );
  await page.getByRole("link", { name: "Session details" }).click();
  await heading("Ended");
  const reviewUrl = page.url();
  if (testReview) {
    await verifyReview(workspaceUrl);
    await page.goto(reviewUrl);
  }
  await page.getByRole("link", { name: "← Sessions" }).click();
  await heading("Sessions");
  const firstSession = page.getByRole("link", {
    name: testReview ? /Replication review/ : /Untitled session/,
  });
  await firstSession.waitFor();
  assert.equal(await firstSession.count(), 1);
  await page.setViewportSize({ width: 1440, height: 960 });

  await page.getByRole("link", { name: "Start session" }).click();
  await heading("Session setup");
  await page.getByRole("button", { name: "Check microphone" }).click();
  await page.getByText("Ready to join", { exact: true }).waitFor();
  await page
    .getByLabel("What would you like to cover?")
    .fill("Check my understanding of replication.");
  await join.click();
  await page
    .getByText("Connected", { exact: true })
    .waitFor({ timeout: 65_000 });
  await page.evaluate(() => window.samebenchTestChannel.close());
  await page.getByText("Reconnecting…", { exact: true }).waitFor();
  await end.click();
  await page.getByText("Waiting for closure…", { exact: true }).waitFor();
  assert.ok(
    await page.evaluate(() =>
      window.samebenchTestStream
        .getTracks()
        .every((track) => track.readyState === "ended"),
    ),
  );
  await page
    .getByText("Session ended", { exact: true })
    .waitFor({ timeout: 55_000 });
  assert.equal(admissions, 2);
  await page.getByRole("link", { name: "Session details" }).click();
  await heading("Ended");
}

try {
  await page.goto(`${origin}/sign-up`);
  await heading("Create your account");
  await capture("sign-up");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await heading("A little about you");
  await capture("onboarding-profile");
  await page.getByLabel("Display name").fill("Learner");
  await page.getByLabel("Preferred language").selectOption("en-IN");
  if (testSources)
    await page.getByLabel("Add a photo").setInputFiles({
      name: "fixture-avatar.png",
      mimeType: "image/png",
      buffer: Buffer.from(
        "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAFElEQVR4nGNUsDdngAEmBiSAmwMAHjkAnoz1RL4AAAAASUVORK5CYII=",
        "base64",
      ),
    });
  await page.getByRole("button", { name: "Continue" }).click();
  await heading("How should we teach?");
  await capture("onboarding-teaching");
  await page.getByLabel("Depth").selectOption("intermediate");
  await page.getByRole("button", { name: "Back" }).click();
  assert.equal(await page.getByLabel("Display name").inputValue(), "Learner");
  await page.getByRole("button", { name: "Continue" }).click();
  assert.equal(await page.getByLabel("Depth").inputValue(), "intermediate");
  await page.route("**/api/v1/onboarding", (route) => route.abort(), {
    times: 1,
  });
  await page.getByRole("button", { name: "Finish setup" }).click();
  await page
    .getByRole("alert")
    .filter({ hasText: "Could not reach" })
    .waitFor();
  await page.getByRole("button", { name: "Finish setup" }).click();
  await heading("Welcome, Learner");
  await capture("empty-home");
  await page.getByRole("link", { name: "Create a workspace" }).click();
  await heading("New workspace");
  await page.getByLabel("Workspace name").fill(title);
  await page
    .getByLabel("Learning objective")
    .fill("Understand how replicas agree.");
  await capture("workspace-form");

  const keys = [];
  let lostResponse = false;
  await page.route("**/api/v1/workspaces", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    keys.push(route.request().headers()["idempotency-key"]);
    if (lostResponse) return route.continue();
    const response = await route.fetch();
    assert.equal(response.status(), 201);
    lostResponse = true;
    return route.abort();
  });
  await page.getByRole("button", { name: "Create workspace" }).click();
  await page
    .getByRole("alert")
    .filter({ hasText: "Could not reach" })
    .waitFor();
  await page.getByRole("button", { name: "Create workspace" }).click();
  await heading(title);
  assert.equal(keys.length, 2);
  assert.ok(keys[0]);
  assert.equal(keys[0], keys[1]);
  const workspaceUrl = page.url();
  await page.reload();
  await heading(title);
  await capture("workspace");
  const cookies = await context.cookies();
  const refresh = cookies.find((cookie) => cookie.name === "__Host-sb_refresh");
  assert.ok(refresh?.httpOnly && refresh.secure && refresh.sameSite === "Lax");
  assert.deepEqual(
    await page.evaluate(() => [localStorage.length, sessionStorage.length]),
    [0, 0],
  );
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await heading("Your workspaces");
  await page.getByRole("link", { name: new RegExp(title) }).waitFor();
  assert.equal(
    await page.getByRole("link", { name: new RegExp(title) }).count(),
    1,
  );
  await page
    .getByRole("navigation")
    .getByRole("button", { name: title })
    .waitFor();
  await capture("home");

  const mobile = await context.newPage();
  await mobile.setViewportSize({ width: 390, height: 844 });
  await mobile.goto(workspaceUrl);
  await heading(title, mobile);
  await capture("workspace", mobile, true);
  const trigger = mobile.getByRole("button", { name: "Open navigation" });
  await trigger.click();
  await mobile
    .getByRole("dialog")
    .getByRole("link", { name: "Overview" })
    .waitFor();
  await capture("drawer", mobile, true);
  await mobile.keyboard.press("Escape");
  await mobile.getByRole("dialog").waitFor({ state: "hidden" });
  assert.equal(
    await trigger.evaluate((element) => element === document.activeElement),
    true,
  );
  for (const width of [320, 390, 768, 1024, 1280, 1440]) {
    await mobile.setViewportSize({ width, height: 844 });
    assert.equal(
      await mobile.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
      `overflow at ${width}px`,
    );
  }
  await mobile.setViewportSize({ width: 390, height: 844 });
  await page.goto(workspaceUrl);
  await heading(title);

  if (testSources) await verifySources(workspaceUrl);
  if (testVoice) await verifySessions(workspaceUrl);
  if (testReview) await verifyAccount(workspaceUrl);

  if (testReview) {
    await page
      .getByRole("link", { name: "Replication review", exact: true })
      .last()
      .click();
    await heading("Lesson notes");
  }
  const returnUrl = page.url();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await heading("Welcome back");
  await heading("Welcome back", mobile);
  await capture("sign-in");
  await capture("sign-in", mobile, true);
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(returnUrl);
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Home", exact: true })
    .click();
  await heading("Your workspaces");
  assert.deepEqual(pageErrors, []);
  console.log(`Browser journey through Phase ${phase} passed.`);
} catch (error) {
  await capture("failure").catch(() => {});
  console.error(
    new URL(page.url()).pathname,
    (await page.locator("body").innerText()).slice(0, 1000),
  );
  throw error;
} finally {
  await browser.close();
}
