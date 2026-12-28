# Samebench frontend progress

Scope: Phases 1–4 in `web/`, plus local Phase 5 verification. The handoff PNGs and design tokens are the visual baseline; the original preview HTML is absent. The repository folder guide is `docs/folder-structure.md`.

## Phase 1 — implemented and checked against local Desk

Credential access, two-step onboarding, shared shell, and workspace list/create/detail are wired to Desk. Credential flow and onboarding were exercised against isolated local Desk, PostgreSQL and RabbitMQ in Chromium. Verified cookie attributes, reload, cross-tab sign-out, form recovery after a dropped onboarding request, and a real committed workspace create whose response was dropped before retry with the original key. Home shows one workspace after retry. The drawer closes on Escape and restores focus; the workspace layout had no horizontal overflow at 320/390/768/1024/1280/1440 px.

Phase 1 production build, lint and TypeScript checks passed. The app uses the supplied SVG and warm paper tokens, with self-hosted Lora, DM Sans and Caveat. Onboarding shares the auth frame; Home uses workspace cards. The final browser run also saved an optional avatar through real local S3 and restored the intended workspace deep link after credential sign-in. Launch teaching options are optional strings using the Desk keys and the supported English (India), Hindi and Marathi tags. Google and full settings stay in Phase 4.

## Phase 2 — implemented and exercised with fixture embeddings

Workspace settings and source management, including direct PUT and worker publication. Source inputs include text paste and Desk-supported files (PDF, DOC/DOCX, PPT/PPTX, images, audio, video, captions, TXT and Markdown). Link entry remains visible with a deployment gate.

Chromium verified workspace edit/delete, paste → Index publication, cross-origin signed TXT PUT without a bearer or cookies, and duplicate completion returning the original job ID. Rename and remove worked; a replacement with a synthetic embedding error left version 1 searchable. PostgreSQL, S3, RabbitMQ and Index ran locally; embeddings were deterministic fixtures. Native XHR reports PUT progress on the HTTP/1.1 object store. A retry checks the reserved revision before retransferring, and incomplete reservations can be checked from the source list after reload. Source status follows Desk: queued is not ready, and target failure is independent of the active revision. Markdown shares the signed PUT path; the final browser run used TXT. Remote links were checked in the disabled state only.

## Phase 3 — implemented and exercised with a real local WebRTC transport

Browser setup uses a permission check before Join. Live state uses the same-session Desk grant and Tutor's complete offer/answer, RTVI readiness and keepalive, and existing hangup protocol. A single authenticated-layout controller owns media resources across route transitions. End stops capture immediately; disconnected End cancels reconnection locally and waits for Desk.

The final browser run passed through all three phases. It used Chromium's fake microphone and a local Pipecat transport pipeline with fixture audio. Checked no Join request on mic denial; one admission on double Join; a real complete offer, inbound audio packets and a separate Tutor bearer without cookies; mute; same-session reconnect with a fresh grant; confirmation via Desk after deliberately losing `call.ended`; and immediate local capture release followed by `reconnect_timeout` when ending while disconnected. PostgreSQL recorded one `user_hangup` and one `reconnect_timeout`, with the original 1,200-second budget on both. Browser verification also exposed retained Next.js route state reusing an accepted idempotency key; forms now clear the key after confirmation, and the test verified a second explicit lesson with the same instruction.

Playback acknowledgments and synchronized captions stay disabled: Tutor's candidate segments do not identify which RTP audio was played. Provider-driven interruption and real teaching audio still require a target deployment test.

## Phase 4 — review, account and usage

- Session review reads the post-call status, report and paginated transcript independently. Summary and Notes share the published report; Transcript can open as soon as Desk has sealed turns. The reader preserves ordering, interruptions and returned citation locations. Generated Markdown renders without raw HTML, network images or clickable generated links. Workspace Notes lists published reports, and the overview links to the latest report.
- Settings updates display name, language and teaching preferences. Profile photos use the signed PUT and verified receipt; removal and profile reset use Desk. Reset restarts onboarding while preserving the account, workspaces and settled usage. Usage reads the assigned plan, connected-time allowance and paginated settled events.
- Google sign-in and password-confirmed linking are opt-in. The browser uses separate callback pages for each Desk flow, cleans the callback URL before submission, and restores the original login before linking. Desk owns transaction verification and account linking; an email collision directs the learner to password sign-in.

## Verification

- Passed from `web/`: `bun run lint`, `bun run typecheck`, `bun run test` (4 tests, including ten concurrent 401 reads sharing one renewal), and production `bun run build`.
- Passed: `SAMEBENCH_TEST_PHASE=3 SAMEBENCH_TEST_WEB=http://localhost:53000 bun run test:browser` against an isolated local stack. Only embeddings, the speech pipeline and selected failure inputs were fixtures; Desk, the broker and storage, Index publication, Tutor signaling, WebRTC transport and PostgreSQL lifecycle were real.
- Passed: `SAMEBENCH_TEST_PHASE=4 SAMEBENCH_TEST_WEB=http://localhost:53000 bun run test:browser`. In addition to the earlier flow, this ran the real Tutor → PostgreSQL → Desk outbox → RabbitMQ → Recall → Desk handoff. The local environment used a fake microphone, fixture embeddings, fixture speech and confirmed dialogue, fixture synthesis and a deliberate analysis failure. The transcript was available before the report, and the report remained available with analysis failed. Chromium also checked transcript pagination and provenance, safe Markdown, real profile photo upload/removal, reset and onboarding, preserved usage, Google starts, wrong linking password, cancellation and invalid callback state. The Google page was intercepted; external Google proof exchange and successful linking were not exercised.
- Compared session review, workspace Notes, Settings and Usage at 1440×960 and 390×844 against the handoff, with overflow checks at 320/390/768/1440 px. Earlier workspace checks also cover 1024 and 1280 px. Tested keyboard drawer/dialog behavior, the mobile call dock and preservation of review deep links through sign-in.
- Passed Ruff lint/format for browser fixture scripts, the Desk results tests, 13 Recall non-integration tests and `git diff --check`. Backend source, contracts and database schemas were untouched.

## Phase 5 — deployment verification remaining

- Run a fresh-account journey on the target web, Desk, Index, Tutor and Recall deployment. Verify HTTPS, credentialed CORS, cookies and signed S3 PUT/GET at the actual origins. Verify a real Google sign-in and password-account link with registered callbacks.
- Verify supported remote inputs and live embeddings. Remote-link UI is gated by deployment support; local browser testing covered the disabled state. Index now has an opt-in YouTube caption adapter for learner-submitted video URLs. The Desk → Index publication and failed-replacement paths passed with mocked captions and embeddings in an isolated stack. Keep `NEXT_PUBLIC_SOURCE_YOUTUBE=false` until actual caption permissions, provider access and reliability are validated on the target deployment. TXT/Markdown transcript upload and paste remain supported.
- Use a real browser microphone and the target Tutor providers across real networks; verify connection through TURN where required, interruption behavior, reconnect, connected-time settlement and Recall results from actual dialogue. The RTP-based playback acknowledgement now passes the isolated Chromium synthetic-audio journey. Verify the live Sarvam sentence boundaries and playback timing on target browsers and networks before rollout.
- Complete broader device, assistive-technology and localization coverage in the release environment.
- **Disconnected End:** no Desk hangup route exists. The browser stops local capture and renewal; Tutor or Desk recovery settles the same session before the app reports closure.

## Transcript integrity fix

- Tutor and web correlate each completed synthesis sentence with browser RTP playout, retain only acknowledged speech, and use stable assistant turn IDs. The browser fixture now requires a real playback acknowledgement to pass instead of inserting a synthetic assistant row directly into PostgreSQL.
- The transcript reader offers a JSON download of every authorized page with both speakers, sequence, timing, interruptions and available citation references. No schema or Desk endpoint change is required.
- Passed the phase 4 Chromium journey with actual loopback RTP audio, required assistant acknowledgement, reconnect, transcript pagination, complete JSON export and independently published Recall report. The first fixture call sealed 20 learner and 2 assistant turns, with both assistant turns marked interrupted. PostgreSQL checkpoint and S3 archive metadata each covered all 22 rows. Speech and report providers were fixtures.
