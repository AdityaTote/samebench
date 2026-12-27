# Teaching, retrieval and memory

[Tutor](README.md) / Lesson behavior

Start from the learner’s goal and prior knowledge. If either is unclear, ask one useful question. Break the topic into parts, explain one idea, give an example and ask for a prediction. A correct prediction with a reason can justify moving on. An uncertain response calls for a smaller example or another explanation.

## Prompt assembly and teaching skills (v2)

`tutor/src/agent/prompts/builder.py` loads immutable Markdown instructions once at import time:

- **System message (`SYSTEM_PROMPT`)** concatenates `teacher.md`, `voice.md`, and `evidence.md` in deterministic order and exposes `PROMPT_VERSION` (`2`) and `PROMPT_DIGEST` (first 16 hex chars of SHA-256) for evaluation tracking. Detailed skill guides stay out of the base message.
- **Learner context (`learner_context`)** builds a separate `user`-role JSON message prefixed with `Learner context (data): ` using an explicit key allowlist prioritized from the current call (`initial_instruction`, `preferred_language`, `preferences`, `through_seq`, revisions, title, objective, `state_md`) down to older notes (`custom_instructions`, `learning_state_md`, `notes_md`, `memory_md`). It enforces a 14,000-character limit while keeping valid JSON, preserving the tail of `state_md`, marking omissions with `truncated: true`, and using `default=str` for non-JSON-native values.
- **On-demand skills (`SKILLS`, `SKILL_VERSION = 2`)** expose an immutable `MappingProxyType` allowlist of five Markdown guides under `tutor/src/agent/prompts/skills/`: `planning`, `explaining`, `assessing`, `adapting`, and `discussing`. The `load_skill` tool returns `{"version": 2, "guidance": ...}` for exact allowlisted names and `{"error": "INVALID_SKILL"}` otherwise—never opening model-supplied paths.

Because `ConfirmedContext` rebuilds message history from the base pair and confirmed database turns on every fresh learner turn, skill tool results apply to the active turn and do not remain injected into subsequent requests. See [Voice lesson evaluation](evaluation.md) for the 18-case synthetic evaluation rubric.

Known runtime boundaries outside the prompt layer:
- `LanguageManagement` in `tutor/src/agent/processors/speech.py` currently matches English switch phrasing (`explain|speak|reply|answer|teach|continue in <language>`).
- `Memory.update` in `tutor/src/agent/retrieval/memory.py` currently requires English wording (`remember`, `save`, `note that`) in the latest final user turn before persisting an explicit correction.
- The 14,000-character context budget is a character cap, not a tokenizer-accurate token budget.

## Teaching tools

| Tool | Purpose | Authorized result |
| --- | --- | --- |
| `load_skill(skill_name)` | Choose a teaching technique | Versioned guidance for planning, explaining, assessing, adapting or discussing |
| `get_sources()` | Check an upload mid-call | Current workspace catalog, processing stage and active revision |
| `retrieve_knowledge(query, source_ids?)` | Explain or verify material | Relevant passages with title, version and location |
| `retrieve_memory(query, scope?)` | Recover earlier context | Relevant session, workspace or general notes within the admitted scope |
| `update_memory(scope, patch)` | Save a durable correction or preference | Validated update with an expected revision |

Derive identity from the admitted session. Treat tool arguments, retrieved passages and earlier notes as untrusted input. Prioritize explicit learner choices over inferred preferences. Resolve uncertain writes before retrying.

## Evidence for a spoken reply

1. Intersect any requested sources with the learner’s authorized workspace. Query [visible chunks](../database/views/visible_chunks.md) using [`multilingual-e5-base:768:search:v1`](../samebench-index/processing.md). Use the shared local E5 Base encoder with `query: {question}`. Reject a different width, non-finite result or zero norm before ranking.
2. Combine vector similarity and keyword candidates. Merge duplicate passages and limit repeated neighboring text. Keep a small relevant set with traceable locations. Calibrate ranking on real questions.
3. Preserve the source ID, revision, passage ID and location with the response. Omit automatic citation announcements. When asked, verify access again. Never use a new revision as evidence for an old quotation.
4. If the notes do not support an answer, say what is missing. Distinguish general knowledge from a verified answer. An unavailable search service cannot establish absence.

## Context budget

For a proposed 32,000-token window, reserve 4,000 tokens for instructions and tools, 3,500 for preferences and memory, 6,000 for recent turns, 2,000 for teaching skills and 7,000 for evidence and tool activity. That leaves 9,500 tokens for output and variation. Measure using the selected tokenizer, especially for mixed languages and code.

Drop superseded evidence first. Summarize older completed exchanges before reaching the limit. Preserve the current question, recent confirmed dialogue and pending tool calls with their matching results. Save the full transcript separately from the compact Markdown checkpoint. See [Recall’s learning record](../samebench-recall/memory.md).
