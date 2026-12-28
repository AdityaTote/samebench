# Samebench web

The learner client uses Next.js App Router, Bun, Tailwind and Biome. Desk owns account, workspace, source and session state. The browser uploads directly to private object storage and establishes WebRTC directly with Tutor.

## Run locally

```sh
bun install --frozen-lockfile
cp .env.example .env.local
bun run dev
```

Set the public Desk origin to a running instance. Allow the web origin in Desk's credentialed CORS configuration. For cookie restoration, use the same site for web and Desk, HTTPS outside loopback, and Desk's Secure, HttpOnly refresh cookie. Production builds require `NEXT_PUBLIC_DESK_ORIGIN` at build time.

To run Desk, Index, Tutor and Recall in Docker while keeping Next.js on the host, use the [backend Compose setup](../docs/backend-compose.md).

- **Uploads:** The browser must be able to reach the signed S3 URL on a separate origin. Allow the web origin, `PUT`, `Content-Type`, `x-amz-checksum-sha256` and `If-None-Match` in bucket CORS. Serve signed URLs directly. Paste and TXT/Markdown are available by default; only set the link or YouTube flags when the deployed Index supports that path.
- **Voice:** Set `NEXT_PUBLIC_TUTOR_ORIGIN` to the exact origin of the signaling URL issued by Desk and allow the web origin in Tutor CORS. Optional public STUN URLs are comma-separated. Leave the Tutor origin empty for a deployment where voice is not enabled. Playback progress uses receiver RTP boundaries, with real-provider and target-browser verification remaining. Learners can open or download the complete JSON transcript after closure and see the report as soon as Recall publishes it.
- **Google:** Set `NEXT_PUBLIC_GOOGLE_SIGN_IN=true` for builds that enable Google. Configure Desk with the Google web client credentials and register the exact web URLs at `/auth/google/callback` and `/settings/google/callback` in both Google and Desk (`GOOGLE_REDIRECT_URI`, `GOOGLE_LINK_REDIRECT_URI`). Do not put the client secret in the web environment.

## Verify

```sh
bun run lint
bun run typecheck
bun run test
bun run build
```

`bun run test:browser` runs the credential and workspace flow against an **isolated localhost deployment** specified by `SAMEBENCH_TEST_WEB`. Install Chromium with `bunx playwright install chromium` if needed. `SAMEBENCH_TEST_SCREENSHOTS` optionally names a local output directory. The tests create disposable accounts and data; never point the test instance at production.

`SAMEBENCH_TEST_PHASE=2` adds workspace and source writes, signed PUT, and worker publication. Use isolated PostgreSQL with the existing Samebench schema, RabbitMQ, Desk, S3 with bucket CORS, and Index. From `index/`, run `PYTHONPATH=. .venv/bin/python ../web/tests/fixtures/index_worker.py` with the usual local Index configuration and a dummy embedding key. The fixture returns deterministic vectors and rejects a known synthetic replacement.

`SAMEBENCH_TEST_PHASE=3` also runs the browser WebRTC lifecycle. From `tutor/`, run `PYTHONPATH=. .venv/bin/python ../web/tests/fixtures/tutor_transport.py` with isolated Tutor configuration, the public key matching the local Desk signing key, and dummy speech/model keys. Point Desk to that Tutor and enable its origin in the web build. The fixture exercises real signaling, data-channel commands, media packets and session persistence without speech providers.

`SAMEBENCH_TEST_PHASE=4` additionally verifies the call-to-Recall handoff and Settings. Start the Tutor fixture with `SAMEBENCH_TEST_PHASE=4` so it records synthetic learner turns and real WebRTC-confirmed fixture assistant audio. From `recall/`, run `PYTHONPATH=. .venv/bin/python ../web/tests/fixtures/recall_worker.py` against the same isolated database, broker and bucket, with an isolated `LLM_API_KEY` value. Recall archives the turns and publishes a report with fixture synthesis; a synthetic learning-analysis failure exercises independent results. Configure Desk with dummy Google client credentials and the localhost callback URLs; enable Google in the web build. The browser intercepts the Google page to check cancellation without contacting Google. It also tests invalid callback state against Desk.

See [frontend progress](../docs/frontend/PROGRESS.md) for the checks that ran and the remaining integration gates.
