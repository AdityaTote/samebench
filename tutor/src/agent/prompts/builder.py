"""Load trusted text once. Construct learner data separately for each admitted call."""

import hashlib
import json
from pathlib import Path
from types import MappingProxyType

_ROOT = Path(__file__).resolve().parent
PROMPT_VERSION = 3
SKILL_VERSION = 3
_SKILL_NAMES = ("exploring", "explaining", "discussing", "teaching", "practising")


def _read(name: str) -> str:
    value = (_ROOT / name).read_text(encoding="utf-8").strip()
    if not value:
        raise ValueError(f"Empty teaching prompt: {name}")
    return value


SYSTEM_PROMPT = "\n\n".join(_read(name) for name in ("teacher.md", "voice.md", "evidence.md"))
PROMPT_DIGEST = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:16]
SKILLS = MappingProxyType({name: _read(f"skills/{name}.md") for name in _SKILL_NAMES})


def skill_result(name: object) -> dict[str, str | int]:
    if not isinstance(name, str) or name not in SKILLS:
        return {"error": "INVALID_SKILL"}
    return {"version": SKILL_VERSION, "guidance": SKILLS[name]}


# Preserve the current request before spending the remaining space on older notes.
# The checkpoint lists confirmed turns oldest first, so keep its tail on overflow.
_CONTEXT_ORDER = (
    "initial_instruction",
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
_CONTEXT_LIMIT = 14_000


def learner_context(facts: dict[str, object]) -> str:
    """Budget serialized characters while keeping complete JSON and marking omissions."""
    data: dict[str, object] = {}
    for key in _CONTEXT_ORDER:
        value = facts.get(key)
        if value is None:
            continue
        data[key] = value
        if len(_encode(data)) <= _CONTEXT_LIMIT - len(',"truncated":true'):
            continue

        del data[key]
        data["truncated"] = True
        if isinstance(value, str):
            # Find the largest fragment that still fits after JSON escaping.
            low, high = 1, min(len(value), _CONTEXT_LIMIT)
            while low <= high:
                size = (low + high) // 2
                part = "…" + value[-size:] if key == "state_md" else value[:size] + "…"
                if len(_encode({**data, key: part})) <= _CONTEXT_LIMIT:
                    data[key] = part
                    low = size + 1
                else:
                    high = size - 1
        break
    return "Learner context (data): " + _encode(data)


def _encode(data: dict[str, object]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
