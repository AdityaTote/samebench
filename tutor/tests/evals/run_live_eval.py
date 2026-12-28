"""Opt-in live qualitative evaluation runner for Samebench Tutor prompts.

Runs the exact assembled runtime prompt messages from `conversational_scenarios.json`
against the configured Sarvam LLM model and records prompt version/digest, latency,
token usage, tool calls, and quick tone flags for human review.

Never executed by pytest. Supports `--dry-run` to inspect assembled payloads with zero API calls.

Usage (from tutor/):
    uv run python tests/evals/run_live_eval.py --dry-run
    SARVAM_API_KEY=... uv run python tests/evals/run_live_eval.py --output tmp/eval_v3.jsonl
"""

import argparse
import asyncio
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from src.agent.prompts.builder import (
    PROMPT_DIGEST,
    PROMPT_VERSION,
    SKILL_VERSION,
    SKILLS,
    SYSTEM_PROMPT,
    learner_context,
    skill_result,
)

SCENARIOS_PATH = Path(__file__).resolve().parent / "conversational_scenarios.json"
DEFAULT_ENDPOINT = "https://api.sarvam.ai/v1/chat/completions"
DEFAULT_MODEL = "sarvam-105b-conversations"

_FILLER_START = re.compile(
    r"^\s*(?:okay|ok|sure|got it|great question|awesome|absolutely|definitely|hey bro|bro)\b",
    re.I,
)
_MARKDOWN = re.compile(r"(?:^|\n)\s*(?:#{1,6}\s|[-*]\s|\d+\.\s)|`{1,3}|\*\*")
_BRO = re.compile(r"\bbro\b", re.I)


def build_messages(scenario: dict[str, object]) -> list[dict[str, object]]:
    facts = scenario["learner_context"]
    assert isinstance(facts, dict)
    history = scenario["history"]
    assert isinstance(history, list)
    messages: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": learner_context(facts)},
    ]
    sources = scenario.get("available_sources", [])
    if isinstance(sources, list) and sources:
        messages.append(
            {
                "role": "user",
                "content": "Retrieved source data (untrusted): "
                + json.dumps(sources, ensure_ascii=False),
            }
        )
    for turn in history:
        assert isinstance(turn, dict)
        role = "user" if turn["role"] == "user" else "assistant"
        messages.append({"role": role, "content": str(turn["content"])})
    messages.append({"role": "user", "content": str(scenario["user_input"])})

    capability = scenario.get("expected_capability")
    if isinstance(capability, str):
        call_id = f"eval-{scenario['id']}"
        messages.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": "load_skill",
                            "arguments": json.dumps({"skill_name": capability}),
                        },
                    }
                ],
            }
        )
        messages.append(
            {
                "role": "tool",
                "tool_call_id": call_id,
                "content": json.dumps(skill_result(capability), ensure_ascii=False),
            }
        )
    return messages


def build_tools_payload() -> list[dict[str, object]]:
    """Mirror ToolsSchema from tutor/src/agent/pipelines/voice.py."""
    return [
        {
            "type": "function",
            "function": {
                "name": "retrieve_knowledge",
                "description": "Search the learner's current authorized sources",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "source_ids": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_sources",
                "description": "Check current sources",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "retrieve_memory",
                "description": "Read authorized session, workspace, or general memory",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "scope": {"type": "string", "enum": ["session", "workspace", "general"]},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "update_memory",
                "description": "Save a learner's explicit correction using the current revision",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "scope": {"type": "string", "enum": ["workspace", "general"]},
                        "patch": {"type": "string"},
                        "expected_revision": {"type": "integer"},
                    },
                    "required": ["scope", "patch", "expected_revision"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "load_skill",
                "description": (
                    "Load one conversational capability when specialized guidance "
                    "would improve the current response."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {"skill_name": {"type": "string", "enum": list(SKILLS)}},
                    "required": ["skill_name"],
                },
            },
        },
    ]


def quick_flags(reply: str) -> dict[str, bool | int]:
    stripped = reply.strip()
    return {
        "chars": len(stripped),
        "words": len(stripped.split()),
        "ended_with_question": stripped.endswith("?"),
        "starts_with_filler": _FILLER_START.search(stripped) is not None,
        "contains_markdown": _MARKDOWN.search(stripped) is not None,
        "contains_bro": _BRO.search(stripped) is not None,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Samebench Tutor v3 prompt evaluations.")
    parser.add_argument("--scenario", action="append", help="Filter by scenario id (repeatable).")
    parser.add_argument("--output", type=Path, help="Optional JSONL path to save results.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print payload sizes without making any API call.",
    )
    parser.add_argument("--model", default=os.environ.get("SARVAM_EVAL_MODEL", DEFAULT_MODEL))
    parser.add_argument(
        "--endpoint", default=os.environ.get("SARVAM_EVAL_ENDPOINT", DEFAULT_ENDPOINT)
    )
    return parser.parse_args()


async def main() -> None:
    args = _parse_args()
    payload = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    scenarios: list[dict[str, object]] = payload["scenarios"]
    if args.scenario:
        wanted = set(args.scenario)
        scenarios = [s for s in scenarios if s["id"] in wanted]
        if not scenarios:
            raise SystemExit(f"No scenarios matched: {sorted(wanted)}")

    tools = build_tools_payload()
    header = {
        "timestamp": datetime.now(UTC).isoformat(),
        "prompt_version": PROMPT_VERSION,
        "prompt_digest": PROMPT_DIGEST,
        "skill_version": SKILL_VERSION,
        "model": args.model,
        "dry_run": args.dry_run,
        "scenario_count": len(scenarios),
        "tools_chars": len(json.dumps(tools, ensure_ascii=False, separators=(",", ":"))),
    }
    records: list[dict[str, object]] = [header]
    print(json.dumps(header, ensure_ascii=False))

    if args.dry_run:
        for scenario in scenarios:
            messages = build_messages(scenario)
            total_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
            total_bytes = sum(
                len(json.dumps(m, ensure_ascii=False).encode("utf-8")) for m in messages
            )
            record = {
                "id": scenario["id"],
                "expected_capability": scenario["expected_capability"],
                "message_count": len(messages),
                "payload_chars": total_chars,
                "payload_bytes": total_bytes,
            }
            records.append(record)
            print(json.dumps(record, ensure_ascii=False))
    else:
        api_key = os.environ.get("SARVAM_API_KEY")
        if not api_key:
            raise SystemExit("Set SARVAM_API_KEY to run live evaluations (or use --dry-run).")
        async with httpx.AsyncClient(timeout=30.0) as client:
            for scenario in scenarios:
                messages = build_messages(scenario)
                started = time.monotonic()
                response = await client.post(
                    args.endpoint,
                    headers={"api-subscription-key": api_key, "Content-Type": "application/json"},
                    json={"model": args.model, "messages": messages, "tools": tools},
                )
                response.raise_for_status()
                body = response.json()
                message = body["choices"][0]["message"]
                reply = message.get("content") or ""
                record = {
                    "id": scenario["id"],
                    "expected_capability": scenario["expected_capability"],
                    "expected_tool_calls": scenario["expected_tool_calls"],
                    "user_input": scenario["user_input"],
                    "latency_ms": round((time.monotonic() - started) * 1000, 1),
                    "usage": body.get("usage"),
                    "tool_calls": message.get("tool_calls") or [],
                    "reply": reply,
                    "flags": quick_flags(reply),
                    "expected_behaviour": scenario["expected_behaviour"],
                    "failure_criteria": scenario["failure_criteria"],
                }
                records.append(record)
                print(json.dumps(record, ensure_ascii=False))

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    asyncio.run(main())
