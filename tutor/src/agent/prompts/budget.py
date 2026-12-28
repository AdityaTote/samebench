"""Centralized, privacy-safe context budget manager for Sarvam conversational inference.

Compatibility note:
- `sarvam-105b-conversations` has a 32,000-token context window (docs.sarvam.ai).
- Exact local tokenizer parity with `sarvamai/sarvam-105b` cannot be verified without
  an authorized live comparison against API-reported `usage.prompt_tokens`.
- By default, this module uses a conservative UTF-8 byte-aware estimator with zero
  network calls and zero heavy dependencies. An operator may supply a verified local
  `tokenizer.json` path explicitly; counts are always labeled with their estimator kind.
"""

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from prometheus_client import Counter, Histogram
from pydantic import BaseModel, Field, model_validator

LEARNER_CONTEXT_PREFIX = "Learner context (data): "
_LEARNER_KEY_ORDER = (
    "initial_instruction",
    "active_conversation_language",
    "preferred_language",
    "preferences",
    "through_seq",
    "memory_revision",
    "workspace_revision",
    "title",
    "learning_objective",
    "state_md",
    "custom_instructions",
    "learning_state_md",
    "notes_md",
    "memory_md",
)
_MEMORY_KEYS = ("state_md", "notes_md", "learning_state_md", "memory_md")

ESTIMATED_INPUT_TOKENS = Histogram(
    "samebench_tutor_llm_estimated_input_tokens",
    "Estimated LLM input tokens before inference",
    buckets=(500, 1000, 2000, 4000, 8000, 12000, 16000, 20000, 24000, 28000, 32000),
)
ACTUAL_INPUT_TOKENS = Histogram(
    "samebench_tutor_llm_actual_input_tokens",
    "Provider-reported LLM prompt tokens",
    buckets=(500, 1000, 2000, 4000, 8000, 12000, 16000, 20000, 24000, 28000, 32000),
)
OUTPUT_TOKENS = Histogram(
    "samebench_tutor_llm_output_tokens",
    "Provider-reported LLM completion tokens",
    buckets=(16, 32, 64, 128, 256, 512, 1024, 2048),
)
CONTEXT_UTILIZATION = Histogram(
    "samebench_tutor_llm_context_utilization_ratio",
    "Ratio of estimated input tokens to effective input limit",
    buckets=(0.1, 0.25, 0.4, 0.55, 0.7, 0.85, 0.95, 1.0, 1.2),
)
CONTEXT_REDUCTIONS = Counter(
    "samebench_tutor_llm_context_reductions_total",
    "Context budget reduction events by reason",
    ["reason"],
)
ESTIMATION_ABS_ERROR = Histogram(
    "samebench_tutor_llm_token_estimation_abs_error",
    "Absolute difference between actual and estimated prompt tokens",
    buckets=(25, 50, 100, 250, 500, 1000, 2000, 4000, 8000),
)
TOOL_EXECUTION_SECONDS = Histogram(
    "samebench_tutor_tool_execution_seconds",
    "Tool handler execution latency in seconds",
    ["tool"],
)
LLM_TTFT_SECONDS = Histogram(
    "samebench_tutor_llm_ttft_seconds",
    "LLM time to first token in seconds",
)


class ContextBudgetConfig(BaseModel):
    """Configurable allocations targeting Sarvam 105B Conversations (32K total window)."""

    model_context_limit: int = Field(default=32_000, ge=1_024)
    system_and_tools_target: int = Field(default=4_000, ge=256)
    learner_context_target: int = Field(default=3_500, ge=128)
    history_target: int = Field(default=8_000, ge=256)
    retrieval_target: int = Field(default=8_000, ge=256)
    skills_and_tools_target: int = Field(default=3_000, ge=256)
    output_reservation: int = Field(default=2_048, ge=64)
    safety_margin: int = Field(default=3_452, ge=0)
    # Conservative UTF-8 byte divisors (lower = more conservative / higher estimate).
    estimate_bytes_per_token_ascii: float = Field(default=3.2, gt=0.5, le=8.0)
    estimate_bytes_per_token_non_ascii: float = Field(default=2.0, gt=0.5, le=8.0)
    message_overhead_tokens: int = Field(default=6, ge=0)
    tokenizer_path: str | None = None

    @model_validator(mode="after")
    def validate_limits(self) -> "ContextBudgetConfig":
        if self.output_reservation + self.safety_margin >= self.model_context_limit:
            raise ValueError(
                "output_reservation + safety_margin must be less than model_context_limit"
            )
        return self

    @property
    def effective_input_limit(self) -> int:
        return self.model_context_limit - self.output_reservation - self.safety_margin


class TokenEstimator:
    """Zero-network token estimator with optional explicit local `tokenizer.json` support."""

    def __init__(self, config: ContextBudgetConfig):
        self.config = config
        self._tokenizer: object | None = None
        self.estimator_kind: Literal["local_tokenizer", "utf8_byte_estimate"] = "utf8_byte_estimate"
        if config.tokenizer_path:
            path = Path(config.tokenizer_path)
            if not path.is_file():
                raise ValueError(f"Configured tokenizer_path does not exist: {path}")
            from tokenizers import Tokenizer  # local-only optional path, no network

            self._tokenizer = Tokenizer.from_file(str(path))
            self.estimator_kind = "local_tokenizer"

    def estimate_text(self, text: str) -> int:
        if not text:
            return 0
        if self._tokenizer is not None:
            encoding = self._tokenizer.encode(text)  # type: ignore[attr-defined]
            return len(encoding.ids)
        encoded = text.encode("utf-8")
        ascii_bytes = sum(1 for byte in encoded if byte < 128)
        non_ascii_bytes = len(encoded) - ascii_bytes
        raw = (
            ascii_bytes / self.config.estimate_bytes_per_token_ascii
            + non_ascii_bytes / self.config.estimate_bytes_per_token_non_ascii
        )
        return math.ceil(raw)

    def estimate_message(self, message: dict[str, object]) -> int:
        tokens = self.config.message_overhead_tokens
        content = message.get("content")
        if isinstance(content, str):
            tokens += self.estimate_text(content)
        elif content is not None:
            tokens += self.estimate_text(_json_dumps(content))
        tool_calls = message.get("tool_calls")
        if tool_calls:
            tokens += self.estimate_text(_json_dumps(tool_calls))
        for key in ("tool_call_id", "name"):
            value = message.get(key)
            if isinstance(value, str):
                tokens += self.estimate_text(value)
        return tokens

    def estimate_tools(self, tools: object) -> int:
        if not tools:
            return 0
        return self.estimate_text(_json_dumps(tools))


@dataclass
class BudgetReport:
    """Privacy-safe numeric telemetry for one budgeted inference request."""

    estimator_kind: Literal["local_tokenizer", "utf8_byte_estimate"]
    estimated_input_tokens: int
    effective_input_limit: int
    utilization_ratio: float
    system_tokens: int
    tools_tokens: int
    learner_context_tokens: int
    history_tokens: int
    retrieval_tokens: int
    skills_and_tools_tokens: int
    history_turns_dropped: int = 0
    history_turns_truncated: int = 0
    tool_pairs_dropped: int = 0
    chunks_dropped: int = 0
    chunks_truncated: int = 0
    learner_context_trimmed: bool = False
    redundant_memory_deduped: int = 0
    active_language_injected: bool = False
    emergency_retry: bool = False
    reduction_reasons: list[str] = field(default_factory=list)

    @property
    def reductions_applied(self) -> int:
        return len(self.reduction_reasons)


@dataclass
class BudgetedContext:
    messages: list[dict[str, object]]
    report: BudgetReport


class ContextOverflowError(Exception):
    """The current request cannot fit without dropping required context."""


def _json_dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _is_learner_context_message(message: dict[str, object]) -> bool:
    return (
        message.get("role") == "user"
        and isinstance(message.get("content"), str)
        and str(message["content"]).startswith(LEARNER_CONTEXT_PREFIX)
    )


def _parse_learner_context(message: dict[str, object]) -> dict[str, object] | None:
    content = message.get("content")
    if not isinstance(content, str) or not content.startswith(LEARNER_CONTEXT_PREFIX):
        return None
    try:
        parsed = json.loads(content[len(LEARNER_CONTEXT_PREFIX) :])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _language_directive(style: str, switched: bool) -> str:
    if style == "hinglish":
        return (
            "[Active session language: Hinglish — reply in natural Hinglish, "
            "keeping familiar technical terms in English.]"
        )
    if switched:
        label = style.title()
        if style == "english":
            return f"[Active session language: {label} — reply in natural {label}.]"
        return (
            f"[Active session language: {label} — reply in natural {label}, "
            "keeping familiar technical terms in English.]"
        )
    return f"[Active session language: {style.title()}.]"


def _group_messages(messages: list[dict[str, object]]) -> list[list[dict[str, object]]]:
    """Group assistant tool_calls with their matching tool result messages atomically."""
    groups: list[list[dict[str, object]]] = []
    index = 0
    total = len(messages)
    current_user = next(
        (i for i in range(total - 1, -1, -1) if messages[i].get("role") == "user"), -1
    )
    while index < total:
        current = dict(messages[index])
        tool_calls = current.get("tool_calls")
        if current.get("role") == "assistant" and isinstance(tool_calls, list) and tool_calls:
            expected_ids = {
                str(call["id"])
                for call in tool_calls
                if isinstance(call, dict) and call.get("id") is not None
            }
            belongs_to_current_request = index > current_user
            results: dict[str, dict[str, object]] = {}
            index += 1
            while index < total and messages[index].get("role") == "tool":
                tool_msg = messages[index]
                call_id = tool_msg.get("tool_call_id")
                if isinstance(call_id, str) and call_id in expected_ids:
                    results.setdefault(call_id, dict(tool_msg))
                index += 1
            if len(expected_ids) == len(tool_calls) and expected_ids == results.keys():
                groups.append([current, *results.values()])
            elif belongs_to_current_request:
                raise ContextOverflowError("The current tool exchange is incomplete")
            continue
        # Drop stray orphan tool messages only if encountered without a parent call.
        if current.get("role") == "tool":
            index += 1
            continue
        groups.append([current])
        index += 1
    return groups


def _parse_tool_json(message: dict[str, object]) -> dict[str, object] | None:
    content = message.get("content")
    if not isinstance(content, str):
        return None
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _is_retrieval_group(group: list[dict[str, object]]) -> bool:
    for msg in group:
        if msg.get("role") == "tool":
            parsed = _parse_tool_json(msg)
            if parsed is not None and "passages" in parsed and isinstance(parsed["passages"], list):
                return True
    return False


def _is_memory_tool_msg(message: dict[str, object]) -> bool:
    if message.get("role") != "tool":
        return False
    parsed = _parse_tool_json(message)
    return parsed is not None and any(key in parsed for key in _MEMORY_KEYS)


def _chunk_key(chunk: object) -> tuple[str, str, str] | None:
    if not isinstance(chunk, dict):
        return None
    chunk_id = chunk.get("chunk_id")
    source_id = chunk.get("source_id")
    version = chunk.get("version")
    if chunk_id is None and source_id is None:
        return None
    return (str(source_id or ""), str(version or ""), str(chunk_id or ""))


class ContextBudgetManager:
    """Enforces flexible section targets inside the overall input budget before every inference."""

    def __init__(self, config: ContextBudgetConfig | None = None):
        self.config = config or ContextBudgetConfig()
        self.estimator = TokenEstimator(self.config)

    def _truncate_text_to_tokens(self, text: str, max_tokens: int) -> str:
        if max_tokens <= 2:
            return "…"
        if self.estimator.estimate_text(text) <= max_tokens:
            return text
        low, high = 1, len(text)
        best = "…"
        while low <= high:
            mid = (low + high) // 2
            candidate = text[:mid].rstrip() + "…"
            if self.estimator.estimate_text(candidate) <= max_tokens:
                best = candidate
                low = mid + 1
            else:
                high = mid - 1
        return best

    def _truncate_tail_to_tokens(self, text: str, max_tokens: int) -> str:
        if max_tokens <= 2:
            return "…"
        if self.estimator.estimate_text(text) <= max_tokens:
            return text
        low, high = 1, len(text)
        best = "…"
        while low <= high:
            mid = (low + high) // 2
            candidate = "…" + text[-mid:].lstrip()
            if self.estimator.estimate_text(candidate) <= max_tokens:
                best = candidate
                low = mid + 1
            else:
                high = mid - 1
        return best

    def _trim_learner_context(
        self, facts: dict[str, object], target_tokens: int
    ) -> dict[str, object]:
        result: dict[str, object] = {}
        overhead = self.config.message_overhead_tokens + self.estimator.estimate_text(
            LEARNER_CONTEXT_PREFIX
        )
        budget = max(16, target_tokens - overhead)
        ordered_keys = [k for k in _LEARNER_KEY_ORDER if k in facts] + [
            k for k in facts if k not in _LEARNER_KEY_ORDER and k != "truncated"
        ]
        for key in ordered_keys:
            value = facts.get(key)
            if value is None:
                continue
            if key == "initial_instruction":
                # The opening request has the same protection as a spoken turn.
                result[key] = value
                continue
            trial = {**result, key: value}
            if self.estimator.estimate_text(_json_dumps(trial)) <= budget:
                result[key] = value
                continue
            result["truncated"] = True
            if isinstance(value, str) and value:
                remaining = budget - self.estimator.estimate_text(_json_dumps(result)) - 8
                if remaining > 4:
                    result[key] = (
                        self._truncate_tail_to_tokens(value, remaining)
                        if key == "state_md"
                        else self._truncate_text_to_tokens(value, remaining)
                    )
            break
        return result

    def prepare(
        self,
        messages: list[dict[str, object]],
        *,
        tools: object = None,
        active_style: str | None = None,
        language_switched: bool = False,
        budget_override: int | None = None,
        emergency_retry: bool = False,
    ) -> BudgetedContext:
        effective_limit = (
            self.config.effective_input_limit if budget_override is None else budget_override
        )
        tools_tokens = self.estimator.estimate_tools(tools)

        system_msg: dict[str, object] | None = None
        learner_idx: int | None = None
        learner_facts: dict[str, object] | None = None
        body_messages: list[dict[str, object]] = []
        active_language_injected = False

        for raw in messages:
            msg = dict(raw)
            if system_msg is None and msg.get("role") == "system":
                system_msg = msg
            elif learner_idx is None and _is_learner_context_message(msg):
                learner_idx = len(body_messages)
                parsed = _parse_learner_context(msg)
                learner_facts = dict(parsed) if parsed is not None else None
                body_messages.append(msg)
            else:
                body_messages.append(msg)

        # Inject active dynamic conversation language into ephemeral copies only.
        if active_style:
            if learner_facts is not None:
                learner_facts["active_conversation_language"] = active_style
                active_language_injected = True
            directive = _language_directive(active_style, language_switched)
            if directive and system_msg is not None:
                base_sys = str(system_msg.get("content") or "")
                if directive not in base_sys:
                    system_msg["content"] = f"{base_sys}\n\n{directive}"
                    active_language_injected = True

        # Separate learner context message from conversational history + tool groups.
        learner_msg: dict[str, object] | None = None
        if learner_idx is not None:
            learner_msg = body_messages.pop(learner_idx)
            if learner_facts is not None:
                learner_msg["content"] = LEARNER_CONTEXT_PREFIX + _json_dumps(learner_facts)

        groups = _group_messages(body_messages)

        report = BudgetReport(
            estimator_kind=self.estimator.estimator_kind,
            estimated_input_tokens=0,
            effective_input_limit=effective_limit,
            utilization_ratio=0.0,
            system_tokens=self.estimator.estimate_message(system_msg) if system_msg else 0,
            tools_tokens=tools_tokens,
            learner_context_tokens=(
                self.estimator.estimate_message(learner_msg) if learner_msg else 0
            ),
            history_tokens=0,
            retrieval_tokens=0,
            skills_and_tools_tokens=0,
            active_language_injected=active_language_injected,
            emergency_retry=emergency_retry,
        )

        # Locate latest user turn so it stays protected through compaction.
        current_user_group_idx: int | None = None
        for idx in range(len(groups) - 1, -1, -1):
            if len(groups[idx]) == 1 and groups[idx][0].get("role") == "user":
                current_user_group_idx = idx
                break
        if current_user_group_idx is not None and (
            self.estimator.estimate_message(groups[current_user_group_idx][0])
            + report.system_tokens
            + tools_tokens
            > effective_limit
        ):
            raise ContextOverflowError("The current request exceeds the input budget")

        # Pass 1a: deduplicate redundant memory fields already present in learner_context.
        if learner_facts:
            for group in groups:
                for msg in group:
                    if not _is_memory_tool_msg(msg):
                        continue
                    parsed = _parse_tool_json(msg)
                    if parsed is None:
                        continue
                    changed = False
                    for key in _MEMORY_KEYS:
                        if (
                            key in parsed
                            and isinstance(parsed[key], str)
                            and parsed[key]
                            and parsed[key] == learner_facts.get(key)
                        ):
                            parsed[key] = "[already in learner context]"
                            report.redundant_memory_deduped += 1
                            changed = True
                    if changed:
                        msg["content"] = _json_dumps(parsed)
                        report.reduction_reasons.append("redundant_memory_dedup")

        # Pass 1b: deduplicate identical retrieved chunks across tool results (keep latest).
        seen_chunks: set[tuple[str, str, str]] = set()
        for group in reversed(groups):
            for msg in reversed(group):
                if msg.get("role") != "tool":
                    continue
                parsed = _parse_tool_json(msg)
                if parsed is None or not isinstance(parsed.get("passages"), list):
                    continue
                passages = parsed.get("passages")
                if not isinstance(passages, list):
                    continue
                kept: list[object] = []
                removed = 0
                for chunk in passages:
                    key = _chunk_key(chunk)
                    if key is not None and key in seen_chunks:
                        removed += 1
                        continue
                    if key is not None:
                        seen_chunks.add(key)
                    kept.append(chunk)
                if removed:
                    parsed["passages"] = kept
                    msg["content"] = _json_dumps(parsed)
                    report.chunks_dropped += removed
                    report.reduction_reasons.append("chunk_drop")

        # Pass 1c: enforce individual oversized-turn hygiene on older history turns.
        max_single_turn = max(128, self.config.history_target // 2)
        for idx, group in enumerate(groups):
            if idx == current_user_group_idx or len(group) != 1:
                continue
            msg = group[0]
            content = msg.get("content")
            if isinstance(content, str) and self.estimator.estimate_text(content) > max_single_turn:
                msg["content"] = self._truncate_text_to_tokens(content, max_single_turn)
                report.history_turns_truncated += 1
                report.reduction_reasons.append("turn_truncate")

        def total_tokens() -> int:
            total = tools_tokens
            if system_msg is not None:
                total += self.estimator.estimate_message(system_msg)
            if learner_msg is not None:
                total += self.estimator.estimate_message(learner_msg)
            for grp in groups:
                for m in grp:
                    total += self.estimator.estimate_message(m)
            return total

        # Pass 2a: trim retrieval payloads if they alone exceed retrieval_target
        # or if the overall prompt overflows.
        if self._groups_tokens(groups, kind="retrieval") > self.config.retrieval_target:
            self._shrink_retrieval_groups(groups, self.config.retrieval_target, report)

        # Pass 2b: drop oldest complete history turns / tool pairs before recent turns.
        drop_idx = 0
        while total_tokens() > effective_limit and drop_idx < len(groups):
            if current_user_group_idx is not None and drop_idx >= current_user_group_idx:
                break
            removed_group = groups.pop(drop_idx)
            if current_user_group_idx is not None:
                current_user_group_idx -= 1
            if len(removed_group) > 1 or any(m.get("role") == "tool" for m in removed_group):
                report.tool_pairs_dropped += 1
                report.reduction_reasons.append("tool_pair_drop")
            else:
                report.history_turns_dropped += 1
                report.reduction_reasons.append("history_drop")

        # Pass 2c: trim learner_context lower-priority notes while keeping active language & goal.
        if (
            total_tokens() > effective_limit
            and learner_msg is not None
            and learner_facts is not None
        ):
            current_lc = self.estimator.estimate_message(learner_msg)
            overflow = total_tokens() - effective_limit
            target_lc = max(96, min(self.config.learner_context_target, current_lc - overflow))
            trimmed = self._trim_learner_context(learner_facts, target_lc)
            learner_msg["content"] = LEARNER_CONTEXT_PREFIX + _json_dumps(trimmed)
            report.learner_context_trimmed = True
            report.reduction_reasons.append("learner_context_trim")

        # Pass 2d: shrink retrieval payloads further to fit overall budget, preserving provenance.
        if total_tokens() > effective_limit:
            current_ret = self._groups_tokens(groups, kind="retrieval")
            overflow = total_tokens() - effective_limit
            target_ret = max(128, current_ret - overflow)
            self._shrink_retrieval_groups(groups, target_ret, report)

        # Keep the current tool exchange even on retry. Dropping an executed
        # call or its result would invite the model to issue it again.
        if total_tokens() > effective_limit:
            self._shrink_skill_and_tool_groups(groups, total_tokens() - effective_limit, report)

        if total_tokens() > effective_limit:
            raise ContextOverflowError("Required context exceeds the input budget")

        final_messages: list[dict[str, object]] = []
        if system_msg is not None:
            final_messages.append(system_msg)
        if learner_msg is not None:
            final_messages.append(learner_msg)
        for group in groups:
            final_messages.extend(group)

        report.system_tokens = self.estimator.estimate_message(system_msg) if system_msg else 0
        report.learner_context_tokens = (
            self.estimator.estimate_message(learner_msg) if learner_msg else 0
        )
        report.history_tokens = self._groups_tokens(groups, kind="history")
        report.retrieval_tokens = self._groups_tokens(groups, kind="retrieval")
        report.skills_and_tools_tokens = self._groups_tokens(groups, kind="tools")
        report.estimated_input_tokens = total_tokens()
        report.utilization_ratio = round(report.estimated_input_tokens / max(1, effective_limit), 4)
        return BudgetedContext(messages=final_messages, report=report)

    def _groups_tokens(
        self,
        groups: list[list[dict[str, object]]],
        *,
        kind: Literal["history", "retrieval", "tools"],
    ) -> int:
        total = 0
        for group in groups:
            is_ret = _is_retrieval_group(group)
            is_tool = not is_ret and (len(group) > 1 or any(m.get("role") == "tool" for m in group))
            if (
                (kind == "retrieval" and is_ret)
                or (kind == "tools" and is_tool)
                or (kind == "history" and not is_ret and not is_tool)
            ):
                total += sum(self.estimator.estimate_message(m) for m in group)
        return total

    def _shrink_retrieval_groups(
        self,
        groups: list[list[dict[str, object]]],
        target_tokens: int,
        report: BudgetReport,
    ) -> None:
        ret_messages: list[tuple[dict[str, object], dict[str, object]]] = []
        for group in groups:
            for msg in group:
                if msg.get("role") != "tool":
                    continue
                parsed = _parse_tool_json(msg)
                if parsed is not None and isinstance(parsed.get("passages"), list):
                    ret_messages.append((msg, parsed))

        def current_tokens() -> int:
            return sum(self.estimator.estimate_message(m) for m, _ in ret_messages)

        # First drop lowest-ranked chunks from the end while keeping at least the top chunk.
        while current_tokens() > target_tokens:
            dropped_any = False
            for msg, parsed in ret_messages:
                passages = parsed["passages"]
                if isinstance(passages, list) and len(passages) > 1:
                    passages.pop()
                    msg["content"] = _json_dumps(parsed)
                    report.chunks_dropped += 1
                    report.reduction_reasons.append("chunk_drop")
                    dropped_any = True
                    if current_tokens() <= target_tokens:
                        break
            if not dropped_any:
                break

        # If still over target, truncate chunk content while preserving all provenance fields.
        if current_tokens() > target_tokens:
            for msg, parsed in ret_messages:
                passages = parsed["passages"]
                if not isinstance(passages, list) or not passages:
                    continue
                top = passages[0]
                if not isinstance(top, dict) or not isinstance(top.get("content"), str):
                    continue
                overflow = current_tokens() - target_tokens
                content_tokens = self.estimator.estimate_text(top["content"])
                new_budget = max(24, content_tokens - overflow - 8)
                top["content"] = self._truncate_text_to_tokens(top["content"], new_budget)
                top["truncated"] = True
                msg["content"] = _json_dumps(parsed)
                report.chunks_truncated += 1
                report.reduction_reasons.append("chunk_truncate")

    def _shrink_skill_and_tool_groups(
        self,
        groups: list[list[dict[str, object]]],
        overflow: int,
        report: BudgetReport,
    ) -> None:
        for group in groups:
            if _is_retrieval_group(group):
                continue
            for msg in group:
                if overflow <= 0:
                    return
                content = msg.get("content")
                if msg.get("role") != "tool" or not isinstance(content, str):
                    continue
                # Retain small structured results such as {"saved": true}.
                original = self.estimator.estimate_text(content)
                if original <= 128:
                    continue
                target = max(96, original - overflow - 24)
                reduced = _json_dumps(
                    {"truncated": True, "excerpt": self._truncate_text_to_tokens(content, target)}
                )
                saved = original - self.estimator.estimate_text(reduced)
                if saved > 0:
                    msg["content"] = reduced
                    overflow -= saved
                    report.reduction_reasons.append("tool_truncate")


def record_budget_metrics(report: BudgetReport) -> None:
    """Emit privacy-safe Prometheus metrics for a budgeted inference call."""
    ESTIMATED_INPUT_TOKENS.observe(report.estimated_input_tokens)
    CONTEXT_UTILIZATION.observe(report.utilization_ratio)
    for reason in report.reduction_reasons:
        CONTEXT_REDUCTIONS.labels(reason=reason).inc()
