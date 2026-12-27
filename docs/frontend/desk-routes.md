# Desk route inventory

Snapshot of learner-facing routes in desk/internal/modules/*/router.go. Recheck handlers, request models and docs/samebench-desk/api/ before wiring. The handler column gives the Go symbol. Storage PUT and Tutor signaling use separate transports.

| Service | Route | Handler |
| --- | --- | --- |
| auth | `GET /api/v1/auth/oauth/google` | `StartGoogleSignin` |
| auth | `POST /api/v1/auth/oauth/google/callback` | `FinishGoogleSignin` |
| auth | `POST /api/v1/auth/credential/signup` | `Signup` |
| auth | `POST /api/v1/auth/credential/signin` | `Signin` |
| auth | `POST /api/v1/auth/refresh` | `Refresh` |
| auth | `POST /api/v1/auth/logout` | `Logout` |
| auth | `POST /api/v1/auth/oauth/google/link` | `StartGoogleLink` |
| auth | `POST /api/v1/auth/oauth/google/link/callback` | `FinishGoogleLink` |
| profile | `POST /api/v1/profile/avatar/uploads` | `PrepareAvatarUpload` |
| profile | `PATCH /api/v1/onboarding` | `CompleteOnboarding` |
| profile | `GET /api/v1/profile` | `GetProfile` |
| profile | `PATCH /api/v1/profile` | `UpdateProfile` |
| profile | `DELETE /api/v1/profile` | `ResetProfile` |
| results | `GET /api/v1/sessions/{session_id}/post-call` | `GetPostCall` |
| results | `GET /api/v1/sessions/{session_id}/transcript` | `GetTranscript` |
| results | `GET /api/v1/sessions/{session_id}/artifacts` | `GetSessionArtifact` |
| results | `GET /api/v1/workspaces/{workspace_id}/artifacts` | `ListWorkspaceArtifacts` |
| sessions | `POST /api/v1/workspaces/{workspace_id}/sessions` | `Join` |
| sessions | `POST /api/v1/sessions/{session_id}/join-token` | `RenewJoinToken` |
| sessions | `GET /api/v1/workspaces/{workspace_id}/sessions` | `List` |
| sessions | `GET /api/v1/sessions/{session_id}` | `Get` |
| sources | `POST /api/v1/workspaces/{workspace_id}/sources/uploads` | `ReserveUpload` |
| sources | `POST /api/v1/sources/{source_id}/versions/{version}/complete` | `CompleteUpload` |
| sources | `POST /api/v1/workspaces/{workspace_id}/sources` | `AddSource` |
| sources | `GET /api/v1/workspaces/{workspace_id}/sources` | `List` |
| sources | `GET /api/v1/sources/{source_id}` | `Get` |
| sources | `PATCH /api/v1/sources/{source_id}` | `Rename` |
| sources | `POST /api/v1/sources/{source_id}/versions` | `ReplaceVersion` |
| sources | `DELETE /api/v1/sources/{source_id}` | `Delete` |
| usage | `GET /api/v1/profile/usage` | `GetSummary` |
| usage | `GET /api/v1/profile/usage/events` | `ListEvents` |
| workspaces | `POST /api/v1/workspaces` | `Create` |
| workspaces | `GET /api/v1/workspaces` | `List` |
| workspaces | `GET /api/v1/workspaces/{workspace_id}` | `Get` |
| workspaces | `PATCH /api/v1/workspaces/{workspace_id}` | `Update` |
| workspaces | `DELETE /api/v1/workspaces/{workspace_id}` | `Delete` |
