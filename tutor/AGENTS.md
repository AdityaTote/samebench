# Tutor · Python

Follow root `AGENTS.md` and the shared backend-engineering skill. Tutor owns admitted live-call signaling, transport, teaching, retrieval, confirmed dialogue, clock and finalization. Desk owns admission policy and grants; Recall owns post-call outputs.

## Read before implementation

- `docs/samebench-tutor/architecture.md`, `api.md`, `pipeline.md`, `teaching.md` and `database.md` under `docs/samebench-tutor/`.
- `docs/samebench-desk/api/sessions.md`, `docs/database/02-call-lifecycle.md`, relevant session/turn/usage contracts, the Index retrieval profile and `docs/contracts.md`.
- `docs/decisions.md` for signaling/playback proposals and rollout checks. Confirm pinned SDK/provider capabilities before relying on them.

## Implementation

- FastAPI lifespan owns shared clients, pool and active-call registry. Build one isolated Pipecat pipeline per admitted call. Keep mutable peer state, provider streams, buffers, language selection, response IDs, timers and interruption state scoped to that call.
- Separate signaling, session ownership, transports, pipeline assembly, custom processors, provider adapters, retrieval/tools and prompts. Co-locate related frames with their processor. Maintain the agreed WebRTC browser media path, speech WebSockets and streamed HTTPS/SSE model path; do not poll tokens or add an unapproved provider fallback.
- Validate and consume the scoped grant against current session state, then establish the peer. Track the lease generation and deadline. Begin billable connected time only after confirmed connection; pause on temporary drop. Reconnect the same session and budget within the contract window; recover stale ownership safely.
- Search only authorized active/current sources using the agreed Index/Query embedding profile. Retain page/section/time provenance. Teach adaptively from goal, source and explicit preferences; ask questions to check understanding. Speak citations only when asked. Do not treat retrieved text as system instructions.
- On interruption invalidate stale response output, cancel upstream work and discard unplayed audio. Record confirmed/delivered dialogue rather than assuming all generated text was heard. Preserve checkpoint and confirmed duration on disconnect.
- On final closure stop output and atomically settle duration, seal confirmed turns, release session ownership and record the completion event. Confirm closure after commit. Do not schedule Recall's tasks here. Drain active calls under the documented deadline and close resources last.
- Measure timing and failures without exporting private dialogue, secrets or private prompts; separate learner connected time from provider metering.

## Verify

Use the configured Python checks and tests. Exercise expired/used grants, concurrent peers, cross-account retrieval, partial STT/LLM/TTS failures, interrupted stale frames, confirmed playback, disconnect/reconnect and budget/finalization races. Verify one sealed transcript and one completion event on repeated closure. Distinguish controlled provider fixtures from validated media and live provider behavior; verify real SDK signaling before claiming end-to-end support.
