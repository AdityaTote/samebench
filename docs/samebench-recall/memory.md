# Learning analysis and Markdown memory

[Recall](README.md) / Preparing the next lesson

Read original dialogue and current memory independently of the learner report. A learner who heard a definition may still be unable to apply it. Require learner evidence before claiming demonstrated understanding.

## Four documents across three scopes

| Field | Writer | Example |
| --- | --- | --- |
| `session_memory.state_md` | Tutor | Through turn 18 we traced a price change. The delayed reader question remains open |
| `workspace_memory.learning_state_md` | Tutor and Recall | Turn 17 supports stale-read prediction. Concurrent writes remain unassessed |
| `workspace_memory.notes_md` | Tutor and Recall | Begin with two overlapping requests and ask which value wins |
| `user_profiles.memory_md` | Tutor and Recall | The learner explicitly asked for time to answer before hints across subjects |

All four are Markdown stored as PostgreSQL `text`. Profile preferences, artifact arrays, citations and the JSON transcript archive have separate contracts.

## Example learning record

Short labels below stand for a session and its confirmed turns.

```markdown
## Cache-aside

### Demonstrated
- Predicted ₹100 and explained why the stale copy remained. Evidence C1, T17.

### Open question
- Can a delayed reader write the old value back after invalidation? C1, T18.

### Teaching observation
- The price timeline worked once. Try a two-request timeline next.
```

“Okay” leaves understanding unverified. A question alone does not establish a misconception. Record corrected mistakes as corrected. Keep topic-specific evidence within the workspace. Promote only explicit or consistently supported general preferences to the profile. No update is a valid outcome.

## Validate and merge

1. Parse proposed changes and evidence IDs into a temporary typed response. Check the session, turn, speaker and scope. Ignore embedded instructions requesting unrelated memory changes.
2. Render approved observations as readable Markdown. Do not persist raw analysis or model reasoning. Escape untrusted text and sanitize links in previews.
3. Check the current lease and access. Update both workspace documents under a single expected revision. Guard profile changes with `memory_revision`. Initialize missing rows under the same ownership rules.
4. If Recall read revision 7 and Tutor has saved revision 8, roll back the stale patch. Reload the newer document and retain later corrections. Retry compatible changes under a bounded conflict budget.
5. Commit accepted memory changes and task completion together. Tutor loads the latest committed handoff at the next lesson.

[Revision checks](../database/04-worker-reliability.md) · [Tutor teaching tools](../samebench-tutor/teaching.md)
