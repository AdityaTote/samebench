# System architecture

[Engineering guide](README.md) / High-level design

A learner can replace a PDF while continuing a live lesson about the previous edition. Desk records the replacement request. Index prepares it in the background. Tutor can keep retrieving the published revision until the replacement passes validation. When the call ends, Recall prepares three results independently.

## System boundary

```mermaid
flowchart TD
    L["Learner"] --> B["Web client"]
    B -->|"Account and workspace requests"| D["Desk"]
    B <-->|"Signaling and media"| T["Tutor"]
    B -->|"Scoped upload"| S["Private S3"]
    D <-->|"Sign-in"| G["Google"]
    D -->|"Ingestion via RabbitMQ"| I["Index"]
    T -->|"Completion via RabbitMQ"| R["Recall"]
    I -->|"Read pinned source"| S
    R -->|"Store verified transcript"| S
    T <-->|"Speech and language"| M["Model providers"]
    I -->|"Extraction and embeddings"| M
    R -->|"Synthesis and analysis"| M
```

The web client, storage, broker and model providers are dependencies of four backend services. The two asynchronous arrows summarize durable handoffs. Desk does not relay microphone audio. Tutor can complete a call while post-call processing is unavailable.

## Data and delivery

```mermaid
flowchart TD
    D["Desk · Go"] -->|"Resources and admission"| P[("PostgreSQL + pgvector")]
    T["Tutor · Python"] -->|"Search, turns and time"| P
    P -->|"Committed outbox rows"| O["Relay responsibility"]
    O -->|"Confirmed publish"| Q["RabbitMQ"]
    Q -->|"Source job"| I["Index · Python"]
    Q -->|"Session and task events"| R["Recall · Python"]
    I -->|"Publish revision"| P
    R -->|"Archive pointer, report and memory"| P
```

The outbox is a database table of messages waiting for publication. A relay claims these records and publishes them to RabbitMQ. Its hosting service is still an [open decision](decisions.md). The relay and recovery loops are responsibilities of the four-service design. Index and Recall record terminal failures on their jobs and put invalid deliveries without a trusted job in [worker_failures](database/tables/worker_failures.md).

| Boundary | Direction | What crosses it |
| --- | --- | --- |
| Application | Browser → Desk over HTTPS | Login, workspace, resource, session, usage and result requests |
| Upload | Browser → S3 with a scoped PUT | File bytes. Desk verifies and pins the exact object before enqueueing |
| Live lesson | Browser ↔ Tutor | HTTPS signaling, WebRTC media and data-channel controls |
| Speech | Tutor ↔ speech providers | Two separate WebSockets for recognition and synthesis |
| Inference | Tutor ↔ language model | One streamed HTTPS response per inference using server-sent events |
| Retrieval | Tutor → PostgreSQL | Authorized workspace, query, source filter and embedding profile |
| Background work | Outbox → RabbitMQ → Index or Recall | Versioned identifiers and attempt metadata. Consumers load current state by ID |
| Monitoring | Internal probe → worker | Authenticated health, readiness and metrics |

## Authority and consistency

- **Access.** Desk resolves account and workspace ownership. Tutor checks grants against current session state. Workers recheck the same ownership chain before accepting results.
- **Knowledge.** Target means requested revision. Active means published revision. Only a ready, active edition in a live source and workspace appears in [visible chunks](database/views/visible_chunks.md).
- **Time.** One plan covers every workspace. Desk records the [request key](database/tables/idempotency_keys.md) and current grant during admission. Tutor claims a single peer lease. Tutor measures cumulative connected time. The `call_plan` trigger reserves a slot and settles usage. Tutor records the settled duration with closure. Provider measurements are independent.
- **Conversation.** Record what the learner actually heard. Recall reads sealed turns. Tutor restores a dropped call from the checkpoint and subsequent settled turns. No shared conversation cache is required.
- **Private data.** PostgreSQL holds identifiers, state, evidence and jobs. Private S3 holds source bytes, avatars, snapshots, manifests and archives. Keep raw dialogue, secrets, signed URLs and source bytes out of messages and telemetry.

## Failure behavior

| Failure | Learner experience | Recovery |
| --- | --- | --- |
| Broker unavailable after commit | Accepted work remains pending | Relay republishes the durable event |
| Replacement fails | Previous edition remains usable | Correct the source and submit a new revision |
| Peer disconnects | Timer pauses and the slot stays reserved temporarily | Resume the session during grace or close at confirmed duration |
| Synthesis fails | An available transcript remains readable | Retry only the affected task |
| Memory write races a later lesson | Newer state survives | Reload the evidence and merge compatible changes |

[Worked lesson](lesson.md) · [Service contracts](contracts.md) · [Database](database/README.md)
