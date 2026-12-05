from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5


class StaleLease(Exception):
    """The attempt no longer owns the task."""


class Conflict(Exception):
    """A requested state transition is not valid."""


class Retryable(Exception):
    def __init__(self, message: str, delay: float | None = None):
        super().__init__(message)
        self.delay = delay


class Terminal(Exception):
    pass


class Uncertain(Exception):
    """An external side effect might already have happened."""


@dataclass(frozen=True)
class Claim:
    task_id: UUID
    workflow_id: UUID
    key: str
    kind: str
    payload: dict[str, Any]
    generation: int
    worker_id: str
    profile: str
    remote_mode: str
    provider: str
    attempt_count: int


def digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def task_id(workflow_id: UUID, key: str) -> UUID:
    return uuid5(workflow_id, f"task:{key}")


def effect_id(task: UUID, key: str) -> UUID:
    return uuid5(task, f"effect:{key}")


def retry_delay(attempt: int, suggested: float | None = None) -> float:
    if suggested is not None:
        return max(0.0, min(300.0, suggested))
    return min(60.0, 2.0 ** min(max(attempt - 1, 0), 6))


# Stable keys make planner replay deterministic. Edges point to prerequisites.
SOFTWARE_GRAPH = {
    "developer": ("developer", ["planner"]),
    "tests": ("tests", ["planner"]),
    "review": ("review", ["developer", "tests"]),
    "approval": ("approval", ["review"]),
    "publish": ("publish", ["approval"]),
}
RESEARCH_GRAPH = {
    "research-a": ("research", ["planner"]),
    "research-b": ("research", ["planner"]),
    "review": ("synthesis", ["research-a", "research-b"]),
    "approval": ("approval", ["review"]),
    "publish": ("publish", ["approval"]),
}


def validate_graph(graph: dict[str, tuple[str, list[str]]], roots: set[str]) -> None:
    if roots & graph.keys():
        raise ValueError("graph redeclares existing roots")
    pending = set(graph)
    visited = set(roots)
    while pending:
        ready = {k for k in pending if set(graph[k][1]) <= visited}
        if not ready:
            raise ValueError("cycle or unknown prerequisite")
        visited.update(ready)
        pending.difference_update(ready)
