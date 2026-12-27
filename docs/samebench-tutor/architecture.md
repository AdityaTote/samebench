# Tutor architecture

[Tutor](README.md) / Live lesson design

Run one isolated Pipecat pipeline per admitted lesson. Share the pooled HTTP client and PostgreSQL connections across calls. Isolate endpoint detection, language choices, speech sockets, audio buffers, tool context, response IDs and interruption state.

```mermaid
flowchart TD
    B["Next.js and Pipecat JS"] <-->|"WebRTC audio and data"| T["Tutor · SmallWebRTCTransport"]
    T --> V["Speech and turn detection"]
    V -->|"STT WebSocket"| A["Saaras"]
    A --> C["Final turn and teaching context"]
    C <-->|"Scoped search and memory"| P[("PostgreSQL + pgvector")]
    C <-->|"HTTPS POST and SSE"| L["Conversation model"]
    C -->|"Text over TTS WebSocket"| S["Bulbul"]
    S -->|"Audio"| T
    T -->|"Confirmed turns and clock"| P
```

## Connection plan

| Connection | Lifetime | Design choice |
| --- | --- | --- |
| Browser ↔ FastAPI | HTTPS offer and answer | Use the endpoint and grant from Desk. Begin with complete ICE gathering. Configure STUN and TURN for real networks |
| Browser ↔ Tutor | One WebRTC peer per connection | Microphone and playback tracks plus data-channel events. Replace the peer on reconnect |
| Tutor ↔ STT | One socket per live call | Sarvam `saaras:v4`, mono 16 kHz input, partials and manual endpointing with Silero VAD and Indic Smart Turn |
| Tutor ↔ LLM | One SSE response per inference | `sarvam-105b-conversations` with tools, reasoning off. Reuse HTTPS connections. A tool result can require a second POST |
| Tutor ↔ TTS | One socket per live call | `bulbul:v4-flash`. Buffer short fragments, flush on completion and cancel on interruption |
| Tutor ↔ PostgreSQL | Shared asyncpg pool | Borrow for a short operation and release before media and model waits |

With five connected learners, plan for five STT and five TTS sockets. Idle keep-alive belongs to the adapter that owns each connection. The model returns server-sent events as text or tool fragments arrive. Never poll for individual tokens. HTTP connection reuse does not guarantee prompt caching.

These provider identifiers and tuning settings are design selections. Verify them under the target account. Proposed experiments include a 20-second idle ping for speech sockets, 60-second HTTP pool retention and a 30-character starting synthesis buffer. Measure short answers and pronunciation before adopting them.

## Startup and recovery

1. Desk issues a grant for one connecting session. Tutor validates and consumes it, then starts peer negotiation.
2. Overlap context and speech setup. Load explicit preferences, workspace goals, available material and the latest handoff. For a returning peer also load the session checkpoint and later settled turns.
3. On a confirmed connection set `active` and start the server clock. Coordinate client-ready and bot-ready. If the learner speaks first, drop any unsent greeting.
4. Listen while speaking. Process [each turn](pipeline.md), save confirmed segments and checkpoint cumulative seconds. Stop at the issued budget.

A drop pauses the clock and starts 30 seconds of reconnect grace. Keep the slot and persisted duration. A new grant resumes the same session within the deadline. Expiry seals the session using its last confirmed duration. Setup failures consume zero seconds. The [lease owner](../database/02-call-lifecycle.md) renews before expiry and checks its generation and deadline on every durable write. Recovery invalidates a stale generation under lock before taking over.

For hangup or budget expiry, stop output, reconcile unfinished turns and lock the session. Clear the lease and grant. Commit confirmed dialogue, final duration, end reason, one `voice_duration` measurement and one completion event together. The trigger settles time. Confirm closure after commit. [Recall](../samebench-recall/api.md) decides eligibility.

## Operating the service

Use `tutor/config/config.toml` for version-controlled application settings such as model names, connection options, capacity and timeouts. Supply credentials and deployment connection strings through the environment or local `.env`. Environment overrides take precedence over the file.

During drain stop admitting peers, checkpoint existing sessions and release streams according to the shutdown policy. If a provider fails after partial playback, resume from the delivered boundary or ask the learner to repeat missing input.

Measure speech finalization, first usable model output, tool duration, buffering, first audible playback, interruption tail, active sessions, reconnect success and stale calls. Compare median and P95 end-of-speech to first playback for simple replies and retrieval replies separately. Keep content out of metrics.
