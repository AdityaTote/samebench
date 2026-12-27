# Desk HTTP API · V1

[Desk](../README.md) / REST reference

Use the [shared rules](shared.md) for authentication, request deduplication, pagination, response envelopes and errors. Each contract below gives request headers, body examples, responses and operation-specific failure cases. All routes belong to Desk.

## 38 operations

| Method | Route | Contract |
| --- | --- | --- |
| `GET` | `/api/health` | [Shared HTTP contract](shared.md) |
| `GET` | `/api/ready` | [Shared HTTP contract](shared.md) |
| `GET` | `/api/v1/auth/oauth/google` | [Authentication](authentication.md) |
| `POST` | `/api/v1/auth/oauth/google/callback` | [Authentication](authentication.md) |
| `POST` | `/api/v1/auth/credential/signup` | [Authentication](authentication.md) |
| `POST` | `/api/v1/auth/credential/signin` | [Authentication](authentication.md) |
| `POST` | `/api/v1/auth/refresh` | [Authentication](authentication.md) |
| `POST` | `/api/v1/auth/logout` | [Authentication](authentication.md) |
| `POST` | `/api/v1/auth/oauth/google/link` | [Authentication](authentication.md) |
| `POST` | `/api/v1/auth/oauth/google/link/callback` | [Authentication](authentication.md) |
| `POST` | `/api/v1/profile/avatar/uploads` | [Onboarding and profile](profile.md) |
| `PATCH` | `/api/v1/onboarding` | [Onboarding and profile](profile.md) |
| `GET` | `/api/v1/profile` | [Onboarding and profile](profile.md) |
| `PATCH` | `/api/v1/profile` | [Onboarding and profile](profile.md) |
| `DELETE` | `/api/v1/profile` | [Onboarding and profile](profile.md) |
| `POST` | `/api/v1/workspaces` | [Workspaces](workspaces.md) |
| `GET` | `/api/v1/workspaces` | [Workspaces](workspaces.md) |
| `GET` | `/api/v1/workspaces/{workspace_id}` | [Workspaces](workspaces.md) |
| `PATCH` | `/api/v1/workspaces/{workspace_id}` | [Workspaces](workspaces.md) |
| `DELETE` | `/api/v1/workspaces/{workspace_id}` | [Workspaces](workspaces.md) |
| `POST` | `/api/v1/workspaces/{workspace_id}/sources/uploads` | [Sources and ingestion](sources.md) |
| `POST` | `/api/v1/sources/{source_id}/versions/{version}/complete` | [Sources and ingestion](sources.md) |
| `POST` | `/api/v1/workspaces/{workspace_id}/sources` | [Sources and ingestion](sources.md) |
| `GET` | `/api/v1/workspaces/{workspace_id}/sources` | [Sources and ingestion](sources.md) |
| `GET` | `/api/v1/sources/{source_id}` | [Sources and ingestion](sources.md) |
| `PATCH` | `/api/v1/sources/{source_id}` | [Sources and ingestion](sources.md) |
| `POST` | `/api/v1/sources/{source_id}/versions` | [Sources and ingestion](sources.md) |
| `DELETE` | `/api/v1/sources/{source_id}` | [Sources and ingestion](sources.md) |
| `POST` | `/api/v1/workspaces/{workspace_id}/sessions` | [Sessions and voice tokens](sessions.md) |
| `POST` | `/api/v1/sessions/{session_id}/join-token` | [Sessions and voice tokens](sessions.md) |
| `GET` | `/api/v1/workspaces/{workspace_id}/sessions` | [Sessions and voice tokens](sessions.md) |
| `GET` | `/api/v1/sessions/{session_id}` | [Sessions and voice tokens](sessions.md) |
| `GET` | `/api/v1/sessions/{session_id}/post-call` | [Transcripts, reports and retrieval](results.md) |
| `GET` | `/api/v1/sessions/{session_id}/transcript` | [Transcripts, reports and retrieval](results.md) |
| `GET` | `/api/v1/sessions/{session_id}/artifacts` | [Transcripts, reports and retrieval](results.md) |
| `GET` | `/api/v1/workspaces/{workspace_id}/artifacts` | [Transcripts, reports and retrieval](results.md) |
| `GET` | `/api/v1/profile/usage` | [Plan and usage](usage.md) |
| `GET` | `/api/v1/profile/usage/events` | [Plan and usage](usage.md) |

The client also performs a signed [S3 PUT](sources.md) and [Tutor signaling](../../samebench-tutor/api.md). Keep the Desk bearer token out of those requests. See [acceptance cases and limits](acceptance.md) before implementing replay behavior.
