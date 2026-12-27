# Samebench Tutor

FastAPI live lesson service running one Pipecat SmallWebRTC pipeline per admitted call.
See the [Tutor contracts](../docs/samebench-tutor/README.md) and
[shared call lifecycle](../docs/database/02-call-lifecycle.md).

## Local setup

Run from this directory with the shared PostgreSQL migrations applied.

1. Install the pinned environment with `uv sync --locked`.
2. Copy `.env.example` to `.env`. Set the database URL, Desk's raw 32-byte
   Ed25519 **public** key (standard base64), distinct operations credentials and
   Sarvam key and local E5 Base model. Desk must use the corresponding persistent signing key.
3. Provision the Indic Smart Turn base int8 ONNX model at
   `models/indic-smart-turn-base-int8.onnx`. The tested file is
   [adimyth/indic-smart-turn](https://huggingface.co/adimyth/indic-smart-turn/blob/main/indic-smart-turn-base-int8.onnx),
   SHA-256 `98ef8f8e2185ab337bb622cf60cf353c5235d9db91182dd5c56fe7fbda8dc172`.
   The model and code use BSD-2-Clause. Training data includes AI4Bharat IndicVoices,
   TamilEOT and Pipecat Smart Turn data.
4. Edit `config/config.toml` for model names, capacity, timeouts, allowed browser origins and ICE server URLs.
   Environment variables override file values, and credentials come from `.env` or the environment.
   Production TURN credentials, TLS and network routing require deployment configuration.
5. Start with `uv run uvicorn src.main:app --host 127.0.0.1 --port 8092`.

Configure Desk's signaling URL to Tutor's `/signaling`. The private operations
endpoints require the configured probe or metrics bearer token.

## Voice path

- Desk grant → atomic lease claim → complete SmallWebRTC offer/answer.
- Silero VAD and Indic Smart Turn → Sarvam realtime `saaras:v4` with manual
  endpointing → scoped teaching context and tools → `sarvam-105b-conversations`
  → Sarvam `bulbul:v4-flash` WebSocket synthesis.
- Pipecat handles RTVI readiness. Custom candidate playback messages use
  `playback.segment` (response_id, segment, text), `playback.progress`
  (response_id, segment), `playback.cancel` (response_id), and
  `call.hangup` (request_id). Tutor only persists acknowledged agent text.
  Browser audio/segment correlation and actual heard-playback verification remain
  rollout gates; a local data-channel handshake alone cannot establish them.
- On closure the shared transaction settles the connected duration, seals dialogue
  and inserts the Recall completion envelope. Desk's relay requires completion
  routing; Recall receives and schedules its three independent jobs.

## Checks

Run `uv run ruff format --check .`, `uv run ruff check .`,
`uv run pyright`, and `uv run pytest`. To enable the isolated integration cases,
provide `TUTOR_TEST_DATABASE_URL` for a disposable migrated database,
`TUTOR_TEST_INDIC_MODEL` for the local ONNX file, and `TUTOR_TEST_WEBRTC=1`
for a local UDP peer handshake. Tests use fixture provider credentials at
construction and never make billable speech or model calls.

The local tests validate grant verification, session claim races, reconnect,
duration settlement, SDK construction and offer/answer, operations and
completion routing. Live Sarvam calls, the browser SDK's confirmed playback,
real-network TURN and qualitative teaching/retrieval evaluation still require
authorized end-to-end testing. Query embedding token metering depends on an
actual provider measurement.
