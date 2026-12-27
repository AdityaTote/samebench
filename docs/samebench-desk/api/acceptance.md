# Agreed V1 decisions and implementation work

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

| Topic | Agreed V1 choice |
| --- | --- |
| Join eligibility | Any one searchable source enables Join. A failed replacement keeps the published version usable. If source-free coaching is desired, change both UI and admission together |
| Token lifetimes | Desk access 1 day, refresh 30 days with rotation, OAuth transaction 10 minutes, voice grant 60 seconds, setup timeout 90 seconds, reconnect grace 30 seconds |
| Upload limits | Start with 50 MiB per source, 5 MiB per avatar, 10-minute PUT URLs and 100,000 characters per paste. Configure an allowlist to match enabled worker processors |
| Editable settings | Display name 1–80 characters, title 1–120, objective up to 2,000, instructions up to 4,000. Allow depth, pace and examples as explicit preferences |
| Registration | Start with free admission. Invite-only mode needs a verified invitation mechanism before activation |
| Persistence | Desk owns onboarding completion and scoped request records. Tutor consumes the current grant once under a session lock. |
| Profile deletion | Reset editable fields only. If a full account deletion feature is required, define retention and revocation separately |

The [source contract](sources.md) stores accepted pastes up to 8,192 UTF-8 bytes inline and larger ones in private S3. See [database checks](../../database/05-verification.md).

### Acceptance checks

1. A returning learner with incomplete setup receives `onboarding=true`. Repeated sign-in never creates a second trial. A Google email collision cannot log into a password account.

2. A different learner’s workspace, source, session and artifact return 404. A body containing a forged owner or budget fails validation.

3. Complete the same upload concurrently. Only one job and initial outbox request exist. Pause RabbitMQ after commit and confirm the relay can deliver later.

4. Start a replacement, then fail it. The old revision remains searchable. Delete the source during a retry and verify no late publication restores it.

5. Race two Join requests from different workspaces. Only one call claims the slot. A lost Join response can be reconciled without a second session.

6. Connect for 45 seconds, disconnect for 12 and reconnect for 45. The call consumes 90 seconds. Replaying hangup leaves 1,110 trial seconds and a single completion event.

7. Finish synthesis while analysis retries. Show the report and available transcript immediately. A failed analysis must not hide either one.

8. Upload an avatar, then try to attach its receipt as another account. Reject the request. The original user can attach the image without creating an ingestion job.

9. Test an 8,192-byte paste, an 8,193-byte paste, a multilingual paste, a blank paste and 100,001 characters. Confirm the correct storage path, exactly one job per accepted input and no job after an S3 failure.

10. Start a Google sign-in and submit its state to the linking callback. Reject it. Confirm a deliberately linked password account keeps the same user ID, workspaces and remaining time.

[Open decisions](../../decisions.md)
