# Workspaces

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

#### Create a workspace

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/workspaces` |
| Request headers | `Authorization: Bearer {access_token}` · `Idempotency-Key: {new_request_uuid}` · `Content-Type: application/json` |
| Request body | `{"title":"Redis interview prep","learning_objective":"Explain cache invalidation.","custom_instructions":"Ask one question at a time."}` |
| 201 JSON | `{"status":"success","message":"Workspace created.","data":{"workspace_id":"80000000-0000-4000-8000-000000000002","title":"Redis interview prep","learning_objective":"Explain cache invalidation.","custom_instructions":"Ask one question at a time.","created_at":"2026-12-26T09:00:00Z","updated_at":"2026-12-26T09:00:00Z"}}` |
| What Desk does | All three fields are optional. Send {} for an untitled workspace. Desk derives the owner from the login. |
| Other outcomes | 422 VALIDATION_FAILED |

#### List my workspaces

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/workspaces` |
| Request headers | `Authorization: Bearer {access_token}` |
| Optional query | `limit, cursor` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Workspaces loaded.","data":{"items":[{"workspace_id":"80000000-0000-4000-8000-000000000002","title":"Redis interview prep","learning_objective":"Explain cache invalidation.","custom_instructions":"Ask one question at a time.","created_at":"2026-12-26T09:00:00Z","updated_at":"2026-12-26T09:00:00Z"}],"next_cursor":null}}` |
| What Desk does | Show only the learner’s undeleted workspaces, most recently updated first. |

#### Open a workspace

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/workspaces/{workspace_id}` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Workspace loaded.","data":{"workspace_id":"80000000-0000-4000-8000-000000000002","title":"Redis interview prep","learning_objective":"Explain cache invalidation.","custom_instructions":"Ask one question at a time.","created_at":"2026-12-26T09:00:00Z","updated_at":"2026-12-26T09:00:00Z"}}` |
| What Desk does | Read settings. Load source and session collections independently. This creates no call. |
| Other outcomes | 404 NOT_FOUND |

#### Edit workspace settings

| Field | Contract |
| --- | --- |
| Route | `PATCH /api/v1/workspaces/{workspace_id}` |
| Request headers | `Authorization: Bearer {access_token}` · `Content-Type: application/json` |
| Request body | `{"title":"Redis and cache consistency"}` |
| 200 JSON | `{"status":"success","message":"Workspace updated.","data":{"workspace_id":"80000000-0000-4000-8000-000000000002","title":"Redis and cache consistency","learning_objective":"Explain cache invalidation.","custom_instructions":"Ask one question at a time.","created_at":"2026-12-26T09:00:00Z","updated_at":"2026-12-26T09:05:00Z"}}` |
| What Desk does | Accept any nonempty subset of the create fields. Null clears instructions or objective. Reject changes to ownership and learned memory. |
| Other outcomes | 422 VALIDATION_FAILED |

#### Remove a workspace

| Field | Contract |
| --- | --- |
| Route | `DELETE /api/v1/workspaces/{workspace_id}` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Workspace removed.","data":null}` |
| What Desk does | Block deletion during an open call. Otherwise hide the workspace and its children, cancel outstanding work and stop future publication. |
| Other outcomes | 409 CALL_IN_PROGRESS |

**Workspace data** includes three editable fields. For creation or PATCH send only `title`, `learning_objective` and `custom_instructions` as needed.

```json
{
  "workspace_id": "80000000-0000-4000-8000-000000000002",
  "title": "Redis interview prep",
  "learning_objective": "Explain cache invalidation.",
  "custom_instructions": "Ask one question at a time.",
  "created_at": "2026-12-26T09:00:00Z",
  "updated_at": "2026-12-26T09:00:00Z"
}
```

An omitted title defaults to “Untitled workspace”. Reject blank titles. Null clears the objective or instructions. The agent and post-call workers own `workspace_memory`. Learners steer future calls through instructions and goals. A generic PATCH must never overwrite the agent’s evidence or progress.

On open, fetch workspace details, sources and session history in parallel. Deletion checks for an open call and returns 409 `CALL_IN_PROGRESS` if necessary. Otherwise soft-delete, hide all children, cancel outstanding ingestion and prevent late workers from publishing. Physical cleanup follows the retention policy.

Next · [Sources and ingestion](sources.md)
