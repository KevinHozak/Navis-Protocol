"""Operator-only synthetic benchmark. No production provider selection or Vault inputs."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any


from services import online_ai


PROMPT_SET_VERSION = "navis-synthetic-v1"
OUTPUT_LIMIT = 512
TEMPERATURE = 0.0
SEED = 95
MAX_EXPERIMENT_USD = 0.10
MONTHLY_CAP_FRACTION = 0.95
TIMEOUT_SECONDS = 90


@dataclass(frozen=True)
class Task:
    identifier: str
    prompt: str
    expected_json: str


# These fictional tasks are intentionally unrelated to the Keeper, companions or Vault.
TASKS = (
    Task("arithmetic", 'Return only a JSON object with keys total and unit. Three boxes hold 7 bolts each. Unit must be "bolts". No extra keys.', '{"total":21,"unit":"bolts"}'),
    Task("ordering", 'Return only a JSON object with key order. Sort these fictional tasks by ascending priority: amber=3, blue=1, green=2. The order must be a list of names. No extra keys.', '{"order":["blue","green","amber"]}'),
    Task("constraints", 'Return only a JSON object with keys name, kind, approved. Describe a fictional proposed tool: name "Copper Kite", kind "tool", approved false. No extra keys.', '{"name":"Copper Kite","kind":"tool","approved":false}'),
)


def rubric(task: Task, output: str) -> dict[str, int]:
    """Three binary criteria: JSON-only, exact schema/types, correct synthetic facts."""
    expected = json.loads(task.expected_json)
    try:
        parsed = json.loads(output)
    except (ValueError, TypeError):
        return {"json_only": 0, "schema": 0, "correctness": 0}
    schema = (isinstance(parsed, dict) and set(parsed) == set(expected)
              and all(type(parsed[key]) is type(expected[key]) for key in expected))  # noqa: E721 - bool is not an integer answer
    return {"json_only": 1, "schema": int(schema),
            "correctness": int(schema and parsed == expected)}


def _validate(repeats: int, experiment_limit: float) -> None:
    if not isinstance(repeats, int) or isinstance(repeats, bool) or not 2 <= repeats <= 3:
        raise online_ai.OnlineAIError("Benchmark repeats must be 2 or 3.")
    if not math.isfinite(experiment_limit) or not 0 < experiment_limit <= MAX_EXPERIMENT_USD:
        raise online_ai.OnlineAIError("Benchmark limit must be positive and at most $0.10.")


def plan(repeats: int = 2, experiment_limit: float = 0.05) -> dict[str, Any]:
    """No credentials, configuration, Vault or ledger access; no network calls."""
    _validate(repeats, experiment_limit)
    from services.ai_provider import MODEL, ENDPOINT
    return {
        "prompt_set_version": PROMPT_SET_VERSION,
        "prompt_set_sha256": hashlib.sha256("\n".join(task.prompt for task in TASKS).encode()).hexdigest(),
        "prompt_ids": [task.identifier for task in TASKS],
        "candidate": {"model": MODEL, "endpoint": ENDPOINT},
        "execution_blocker": "Portal synthetic benchmark grant unavailable.",
        "requests_per_model": repeats * len(TASKS),
        "maximum_online_cost_usd": None,
        "experiment_limit_usd": experiment_limit,
        "settings": {"repeats": repeats, "output_limit_tokens": OUTPUT_LIMIT,
                     "temperature": TEMPERATURE, "seed": SEED, "timeout_seconds": TIMEOUT_SECONDS,
                     "monthly_cap_fraction": MONTHLY_CAP_FRACTION, "online_thinking_level": "minimal", "local_thinking": False},
        "rubric": {"json_only": "1: parses as JSON without surrounding prose",
                   "schema": "1: exact keys and value types",
                   "correctness": "1: exact fictional facts, arithmetic or ordering"},
        "production_activation": False,
    }


async def run(*, enable_online, repeats=2, experiment_limit=0.05, checkpoint=None):
    _validate(repeats, experiment_limit)
    raise online_ai.OnlineAIError(
        "Benchmark execution is blocked. Portal has no approved Navis-Protocol synthetic benchmark grant."
    )
