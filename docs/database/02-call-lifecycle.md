# From signup to the next call

Apply migration 20261227153008 before upgrading Tutor. Drain older Tutor processes first. Checkpoints preserve fractional connected time in `duration_remainder_ms`. Desk and the settlement trigger continue to use whole seconds. Tutor discards the remaining fraction once at closure. Rollback loses any saved fractions.

[Overview](README.md) · [Table map](01-table-map.md) · [Next · Source lifecycle](03-source-lifecycle.md)

Follow learner U1 through a 90-second lesson with a network interruption. U1 has two workspaces and a single Trial plan. Short labels represent UUIDs.

## 1. Admit a learner

Desk creates [users](tables/users.md) and [user_profiles](tables/user_profiles.md) and, when appropriate, a verified [Google identity](tables/auth_identities.md). The free signup or accepted invitation creates one [user entitlement](tables/user_entitlements.md). Use the existing assignment on duplicate registration. Creating a login in [auth_sessions](tables/auth_sessions.md) never resets time.

The Trial row in [plans](tables/plans.md) sets a one-time total of 1,200 seconds. The account allocation spans all workspaces. `free` and `invite` describe the admission path to a plan. The database has no scheduled renewal.

## 2. Create a call and request its budget

Desk verifies ownership, access, remaining allowance and at least one searchable source. It claims the [request key](tables/idempotency_keys.md) and creates a [session](tables/sessions.md) under the chosen [workspace](tables/workspaces.md). Omit status, duration and budget to use their starting values. A created session alone occupies no call slot.

In the next statement, `$1` is the call ID, `$2` the authenticated user ID and `$3` a fresh grant UUID. Desk runs it in the same transaction as the insert and request key. Durations below use the [V1 settings](../samebench-desk/api/acceptance.md).

```sql
UPDATE sessions
SET status = 'connecting', updated_at = now(),
    setup_expires_at = now() + interval '90 seconds',
    grant_id = $3, grant_expires_at = now() + interval '60 seconds'
WHERE id = $1 AND user_id = $2 AND status = 'created'
RETURNING id, workspace_id, budget_seconds, grant_id, grant_expires_at;
```

- **One row** means the `call_plan` trigger claimed `user_entitlements.active_session_id` and assigned `budget_seconds`. Commit before starting media.
- **Zero rows** means the guarded session did not match. Inspect authorized current state before retrying.
- **Exception** means a rule rejected the update. Roll back. Check account and workspace status, expiration, existing call and remaining allowance. An expired assignment prevents a new call.

The conditional update checks the shared assignment. A competing call in another workspace must wait for the current call to close. Applications must handle transaction failures. A read of remaining time is advisory and does not reserve the slot.

### Issue, consume and recover a grant

After commit, Desk signs the recorded grant ID and expiry. Never persist the token. If signing fails, fail setup only if the same unconsumed grant still owns that pending setup. A newer grant or peer takes precedence.

1. Under the session lock, Desk may replace an unused or abandoned grant during setup or reconnect. Require the active account slot, current ownership, a live deadline and no unexpired peer lease. Set a new `grant_id`, clear `grant_consumed_at` and cap expiry at the earlier of 60 seconds from now and the original phase deadline. Preserve the budget and duration.
2. Tutor verifies the token and account. Lock and recheck the session, active slot and workspace. Match `grant_id`, verify the grant is unused and unexpired, require `connecting` or `reconnecting` within its deadline, and reject an existing live owner. Set `grant_consumed_at`, `lease_owner` and `lease_until` and increment `lease_generation` in the same transaction. Only the winner negotiates media.
3. Renew before expiry. Verify owner, generation, expiry and expected status under the session lock for every turn, checkpoint, activation and closure. When the peer drops, invalidate the grant, release the lease, pause the timer and set `reconnect_until`. Never reset the original setup deadline or extend a pending reconnect by issuing another grant.
4. Recovery locks and rechecks expired ownership before invalidating it. Increment the generation and clear lease and grant fields together. An abandoned active call enters reconnect grace from the last confirmed checkpoint. An expired setup fails at zero cost. Expired reconnect grace closes at the confirmed duration. A delayed peer must discard its writes.

Use database time after acquiring locks. An expired token alone cannot stop an already connected call.

## 3. Follow the allowed transitions

| From | To | Database action | Service action |
|---|---|---|---|
| New row | `created` | Requires zero duration and null budget. | Resolve ownership and create a fresh call ID. |
| `created` | `connecting` | Check access and remaining time, claim slot and set budget. | Set up media and context. |
| `created` | `failed` | Allow zero-duration failure without taking the slot. | Record setup failure. |
| `connecting` | `active` | Keep the issued budget and slot. | Record connected start and begin measuring. |
| `connecting` | `ended` or `failed` | Release slot with zero usage. | Set closure fields. Setup time is free. |
| `active` | `reconnecting` | Require a reconnect deadline. Keep slot. | Persist current duration and pause connected timer. |
| `reconnecting` | `active` | Keep original session and budget. | Restore dialogue, clear stale deadline and resume timer. |
| `active` or `reconnecting` | `ended` or `failed` | Release slot and add the final duration to account usage once. | Stop output, finalize turns and persist the outcome. |

The trigger also allows same-state updates. It forbids decreasing duration, changing identity or replacing an issued budget. A terminal session cannot reopen or change its final duration. Other fields, such as the title, can still change. `ended` requires `ended_at`. The service should also record failure timing and reason.

## 4. Count connected seconds

| Moment | Session duration | Closed usage | Remaining |
|---|---:|---:|---:|
| U1 enters the first call | 0 | 0 | 1,200 |
| Connection drops after 45 seconds | 45 | 0 | 1,155 |
| U1 reconnects after 12 seconds offline | 45 | 0 | 1,155 |
| After another 45 seconds of speech and listening | 90 | 0 | 1,110 |
| Hangup commits | 90 | 90 | 1,110 |
| The same hangup is delivered again | 90 | 90 | 1,110 |
| U1 starts another subject | 0 on the new call | 90 | 1,110 |

Tutor must checkpoint cumulative connected duration and stop when the issued budget is reached. During a call, its precise local timer can be ahead of the most recent persisted checkpoint. The following query returns the dashboard’s persisted estimate for account `$1`.

```sql
SELECT p.name, p.voice_limit_seconds, e.voice_used_seconds,
       greatest(0, p.voice_limit_seconds - e.voice_used_seconds
                - coalesce(s.duration_seconds, 0)) AS remaining_seconds
FROM user_entitlements AS e
JOIN plans AS p ON p.code = e.plan_code
LEFT JOIN sessions AS s ON s.id = e.active_session_id AND s.user_id = e.user_id
WHERE e.user_id = $1;
```

The query reports time only. Enrollment validity is checked at admission. Summing [usage_events](tables/usage_events.md) would mix different resource metrics and risk counting provider retries.

## 5. Preserve and seal the dialogue

Tutor writes the Markdown checkpoint in `session_memory.state_md`. During the call, save [transcript turns](tables/transcript_turns.md) and [session memory](tables/session_memory.md). Keep only confirmed agent playback in the recorded response. On recovery, replay settled turns after `through_seq`. If a reconnect deadline expires, close the same session at the last confirmed duration. Use the recovery procedure in section 2 when a process dies during setup or while active.

**Normal hangup transaction**

1. Lock the owned session and read its current state. If it is already terminal, exit without creating another completion event.
2. Apply the final playback boundary and resolve unfinished turns. All turn writers must honor the same session lock.
3. Update the session with `ended`, the final cumulative duration, end time, reason and update timestamp. The trigger settles plan time in this transaction.
4. Insert one [voice duration measurement](tables/usage_events.md) in seconds for this settled call using a stable session-specific key. Clear the grant and lease as part of closure.
5. Insert one `session.completed` event with a session-specific business key into [outbox_events](tables/outbox_events.md). Commit. A failure rolls the entire closure back.

The trigger only controls the call and entitlement rows. Application code seals dialogue and writes both the usage record and event. Recall processes only ended sessions with confirmed dialogue. Skip failed and empty sessions.

## 6. Make each outcome independently recoverable

The completion consumer validates the sealed session and creates these [post-call jobs](tables/post_call_jobs.md) idempotently. Persist any dispatch events in the same transaction before acknowledging the incoming event.

| Task | Reads | Writes |
|---|---|---|
| `archive_transcript` | Final turns ordered by sequence | Verified S3 JSON and one [archive record](tables/transcripts.md) |
| `conversation_synthesis` | Delivered dialogue and call context | Session title and [learner report](tables/session_artifacts.md) |
| `learning_analysis` | Evidence from the call and fresh memory revisions | Validated updates to [workspace memory](tables/workspace_memory.md) and optional general notes |

A call can be over while its report is pending. A completed report can be shown while analysis retries. Do not start a second call by reopening a terminal session. Start a new row and load the shared workspace context.
