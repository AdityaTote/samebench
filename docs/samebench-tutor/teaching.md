# Teaching, retrieval and memory

[Tutor](README.md) / Conversational and lesson behavior

Follow the learner's lead. Samebench Tutor acts as an intelligent, approachable learning companion over the learner's uploaded materials—answering direct questions directly, discussing ideas and trade-offs like a peer, listening when the learner explains their understanding, and switching into structured step-by-step teaching or practice only when the learner wants it.

## Prompt assembly and conversational capabilities (v3)

`tutor/src/agent/prompts/builder.py` loads immutable Markdown instructions once at import time:

- **System message (`SYSTEM_PROMPT`)** concatenates `teacher.md`, `voice.md`, and `evidence.md` in deterministic order and exposes `PROMPT_VERSION` (`3`) and `PROMPT_DIGEST` (first 16 hex chars of SHA-256) for evaluation tracking. Core personality, user-led intent routing, voice-first speech style (including English/Hindi/Hinglish adaptation), and grounding/safety rules live here. Specialized capability guides stay out of the base message.
- **Learner context (`learner_context`)** builds a separate `user`-role JSON message prefixed with `Learner context (data): ` using an explicit key allowlist prioritized from the current call (`initial_instruction`, `preferred_language`, `preferences`, `through_seq`, revisions, title, objective, `state_md`) down to older notes (`custom_instructions`, `learning_state_md`, `notes_md`, `memory_md`). It enforces a 14,000-character limit while keeping valid JSON, preserving the tail of `state_md`, marking omissions with `truncated: true`, and using `default=str` for non-JSON-native values.
- **On-demand capabilities (`SKILLS`, `SKILL_VERSION = 3`)** expose an immutable `MappingProxyType` allowlist of five Markdown guides under `tutor/src/agent/prompts/skills/`: `exploring`, `explaining`, `discussing`, `teaching`, and `practising`. These are dynamically selectable options—not sequential stages—and are skipped for routine replies, direct facts, simple clarifications, and straightforward source lookups. The `load_skill` tool returns `{"version": 3, "guidance": ...}` for exact allowlisted names and `{"error": "INVALID_SKILL"}` otherwise—never opening model-supplied paths.

| Capability | Replaces / evolves | When selected |
| --- | --- | --- |
| `exploring` | New (absorbs non-curriculum direction-finding from `planning`) | Thinking aloud, brainstorming, curiosity, mapping a rough idea, narrowing an open direction |
| `explaining` | `explaining` + explanation/representation-repair half of `adapting` | Mental models, worked examples, skipping familiar steps, switching angle, explanation-only requests |
| `discussing` | `discussing` (sharpened peer-level tone) | Opinions, trade-offs, architecture/design debates, honest pushback without sycophancy |
| `teaching` | Opt-in structured half of `planning` + pacing/prerequisite half of `adapting` | Explicit requests for step-by-step learning, chapters from scratch, or guided pacing |
| `practising` | `assessing` | Quizzes, recall, viva prep, applied scenarios, or evaluating a user's teach-back explanation |

Because `ConfirmedUserAggregator` rebuilds message history from the base pair and confirmed database turns on every fresh learner turn, skill tool results apply to the active turn and do not remain injected into subsequent requests. See [Voice lesson evaluation](evaluation.md) for the 18-case lesson rubric and the 14-case conversational companion scenario suite.

Known runtime boundaries outside the prompt layer:
- `LanguageManagement` in `tutor/src/agent/processors/speech.py` distinguishes conversational style (including `hinglish`) from provider BCP-47 language codes: Hinglish keeps STT in auto-detect codemix mode (`language=None`) while setting TTS to `hi-IN`. Explicit switches in English, Romanized Hindi, Hinglish, and Devanagari Hindi are supported. On reconnect, Tutor restores the latest explicit switch from confirmed learner turns; otherwise the profile preference and automatic recognition apply.
- `Memory.update` in `tutor/src/agent/retrieval/memory.py` supports explicit persistent requests across English, Romanized Hindi, Hinglish, and Devanagari Hindi while rejecting negations, temporary session-only phrasing, and non-matching substrings.
- The 14,000-character context budget in `builder.py` is supplemented at inference time by `ContextBudgetManager` (`tutor/src/agent/prompts/budget.py`) and `BudgetedSarvamLLMService` (`tutor/src/agent/providers/sarvam_llm.py`), enforcing the configurable 32,000-token window (`2,048` output reservation, `3,452` safety margin, `26,500` effective input limit) via conservative UTF-8 byte-aware estimation until a verified local `tokenizer.json` is configured via `llm_tokenizer_path`.

## Teaching tools

| Tool | Purpose | Authorized result |
| --- | --- | --- |
| `load_skill(skill_name)` | Choose a conversational capability | Versioned guidance for exploring, explaining, discussing, teaching or practising |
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

The default effective input limit is 26,500 estimated tokens after reserving 2,048 for output and 3,452 for estimation error. The section targets guide reductions inside that limit. Compaction works on an inference-only copy: it removes old dialogue and superseded evidence, keeps current tool calls with their results, and preserves the full current request. It does not change the stored transcript or the compact Markdown checkpoint.

Tutor retries a context-limit rejection while opening the stream at most once with a tighter input budget. If the required context cannot fit, Tutor asks the learner to narrow the request in the active language through normal synthesis and playback confirmation. A context error from an open stream never replays the inference or appends a second answer after output has begun.
