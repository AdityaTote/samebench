# `usage_events`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Metering and delivery

**One row represents** one measured unit of service consumption.

Samebench needs actual provider consumption for cost analysis. Transcripts omit system prompts, retrieved context and generated but interrupted output. The plan clock is maintained separately by the call trigger.

- **Writers**  Each component that observes actual consumption.
- **Readers**  Operations and usage reporting.
- **References**  [`users`](users.md), [`workspaces`](workspaces.md), [`sessions`](sessions.md), [`source_versions`](source_versions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Unique measurement record ID. |
| `user_id` | `uuid` | No | — | Account that incurred the work. Required even for activity without a call. |
| `workspace_id` | `uuid` | Yes | — | Owning workspace when the event is scoped. Must match the user and accompany a call or source version. |
| `session_id` | `uuid` | Yes | — | Optional call that caused the usage. Must belong to the specified workspace. |
| `source_version_id` | `uuid` | Yes | — | Optional processed revision. Must belong to the specified workspace. |
| `deduplication_key` | `text` | No | — | Globally unique business key for this exact measurement. Keep it stable across message redelivery. |
| `usage_type` | `text` | No | — | Metric category. Must match one of the permitted unit pairs below. |
| `provider` | `text` | Yes | — | Service provider, if applicable. Can be absent for an internal duration measurement. |
| `model` | `text` | Yes | — | Model name or provider revision when relevant. |
| `quantity` | `numeric(24,6)` | No | — | Nonnegative measurement stored with six fractional decimal places. |
| `unit` | `text` | No | — | Unit attached to the quantity. Combine only measurements with compatible meanings and units. |
| `occurred_at` | `timestamptz` | No | `now()` | Time the resource was consumed. Supply the original time for delayed batches. |

## Permitted metric pairs

| Metric | Unit | Typical producer |
|---|---|---|
| `voice_duration` | `seconds` | Tutor, connected duration |
| `stt_audio` | `seconds` | Tutor, speech recognition |
| `tts_audio` | `seconds` | Tutor, synthesized audio |
| `tts_text` | `characters` | Tutor, synthesis input |
| `llm_input` | `tokens` | Tutor or Recall |
| `llm_output` | `tokens` | Tutor or Recall |
| `embedding_input` | `tokens` | Index or query encoder |
| `ocr` | `pages` | Index |
| `storage` | `bytes` | Component writing a stored object |

If a provider response is delivered twice, reuse its measurement key. A genuinely new billed request receives its own key. Neither case directly increments `voice_used_seconds`. For storage, decide whether a report measures bytes written or current occupancy before aggregating events.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`
- `UNIQUE (deduplication_key)`
- `FOREIGN KEY (user_id,workspace_id) REFERENCES workspaces(user_id,id)`
- `FOREIGN KEY (workspace_id,session_id) REFERENCES sessions(workspace_id,id)`
- `FOREIGN KEY (workspace_id,source_version_id) REFERENCES source_versions(workspace_id,id)`

### Additional checks and generated values

- `CHECK (usage_type <> 'voice_duration' OR session_id IS NOT NULL)`

- `CHECK (quantity >= 0)`
- `CHECK ((usage_type,unit) IN ( ('voice_duration','seconds'),('stt_audio','seconds'),('tts_audio','seconds'), ('tts_text','characters'),('llm_input','tokens'),('llm_output','tokens'), ('embedding_input','tokens'),('ocr','pages'),('storage','bytes') ))`
- `CHECK ((session_id IS NULL AND source_version_id IS NULL) OR workspace_id IS NOT NULL)`

### Explicit indexes

- `CREATE UNIQUE INDEX usage_voice_duration_once ON usage_events(session_id) WHERE usage_type='voice_duration'`

- `CREATE INDEX usage_user_time ON usage_events(user_id,occurred_at DESC)`
- `CREATE INDEX usage_session ON usage_events(session_id) WHERE session_id IS NOT NULL`

---

Previous · [`session_artifacts`](session_artifacts.md)  |  [SQL baseline](../schema.sql)  |  Next · [`outbox_events`](outbox_events.md)
