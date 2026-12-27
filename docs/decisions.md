# V1 decisions and implementation gaps

[Engineering guide](README.md) / Review record

The four service names also identify the folders under `docs/`. Desk is the application server, Tutor runs live lessons, Index owns ingestion and Recall handles finished calls. The [master SQL](database/schema.sql) is the authority for current database fields. Interface examples describe intended behavior. They do not establish deployment status.

## Agreed behavior

- A workspace can hold multiple calls. Join requires a searchable source. One active account slot covers all workspaces. A new Trial has 1,200 seconds.
- WebRTC carries browser audio, separate WebSockets carry speech streams and HTTPS server-sent events carry model responses.
- A source replacement becomes active only after complete validation. A failed replacement leaves the earlier edition usable.
- Memory uses Markdown text. Keep report lists, preferences and transcript archives in their structured formats. Explicit preferences win over inferred notes.
- Recall processes ended sessions with confirmed dialogue. Empty and failed calls require no tasks.
- Desk records `multilingual-e5-base:768:search:v1` on each source revision. Index and Tutor use [local multilingual E5 Base](samebench-index/processing.md) with normalized 768-dimensional vectors and cosine distance for retrieval.

## Decisions before rollout

| Area | Current boundary | Acceptance condition |
| --- | --- | --- |
| Desk retries | [Scoped request records](database/tables/idempotency_keys.md) retain fingerprints and references for 24 hours | Retry after response loss returns the same resource. Changed payloads conflict |
| Grant ownership | [Session grants and leases](database/02-call-lifecycle.md) preserve one owner and the original budget | Race two consumers, renew a grant and recover abandoned setup |
| Profile and invitations | Desk controls `user_profiles.onboarding_completed_at`. Free admission first | Reject forged completion. Define invitation validation before enabling it |
| Paste storage | Store up to 8,192 UTF-8 bytes inline and larger accepted pastes in private S3 | Test both boundaries and multilingual input with Desk and Index |
| Delivery | PostgreSQL records terminal failures and invalid envelopes. Queue bindings and relay placement still need integration tests | Verify correlation, delayed retries, duplicate handling and manual replay without a dead-letter queue |
| Signaling | Tutor signaling shapes and playback reporting are proposals | Verify pinned SDKs, peer routing, interruption ordering and reconnect races. Test before enabling trickle ICE |
| Retrieval validation | Confirm the document and query encoders return 768 components under the same profile | Check corpus quality, query latency, cost and permitted data handling before deployment |
| Retention | Soft deletion hides resources. Keep original turns in V1 | Agree cleanup, archive recovery and revocation before physical deletion |
| Existing databases | The baseline creates a fresh schema | Follow the [upgrade plan](database/05-verification.md) and convert any older structured teaching memory to readable Markdown |

[Desk acceptance cases](samebench-desk/api/acceptance.md) · [Cross-service verification](database/05-verification.md)
