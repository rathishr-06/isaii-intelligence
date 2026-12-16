"""Records what really happened during each pipeline run.

Every ingestion or query gets a *run* with a unique ``run_id``. Code that does
real work wraps it in ``tracker.stage(run_id, "chunking")``. The stage is
marked ``running`` when the block is entered and ``completed`` or ``failed``
only when the block actually exits. The UI polls ``GET /api/runs/{run_id}``
and shows exactly these records. There are no simulated progress bars.

Runs are kept in memory (bounded by ``max_runs``), so history resets when the
server restarts. That is stated in the UI.
"""

from __future__ import annotations

import copy
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

INGESTION_STAGES = [
    "extraction",
    "preprocessing",
    "chunking",
    "embedding",
    "vector_storage",
]

QUERY_STAGES = [
    "question_received",
    "input_validation",
    "question_classification",
    "query_embedding",
    "semantic_retrieval",
    "relevance_filtering",
    "duplicate_filtering",
    "context_construction",
    "llm_generation",
    "citation_extraction",
    "final_answer",
]

PENDING, RUNNING, COMPLETED, FAILED, SKIPPED = "pending", "running", "completed", "failed", "skipped"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class StageHandle:
    """Lets the code inside a ``with tracker.stage(...)`` block attach output."""

    def __init__(self, record: dict):
        self._record = record

    def set_output(self, **output: Any) -> None:
        self._record["output"].update(output)


class PipelineTracker:
    def __init__(self, max_runs: int = 200):
        self._runs: "OrderedDict[str, dict]" = OrderedDict()
        self._lock = threading.RLock()
        self._max_runs = max_runs

    # ------------------------------------------------------------------ runs
    def create_run(self, kind: str, stages: list[str], label: str = "") -> str:
        run_id = uuid.uuid4().hex
        run = {
            "run_id": run_id,
            "kind": kind,
            "label": label[:200],
            "status": RUNNING,
            "created_at": _now_iso(),
            "finished_at": None,
            "duration_ms": None,
            "error": None,
            "stages": [
                {
                    "name": s,
                    "status": PENDING,
                    "started_at": None,
                    "finished_at": None,
                    "duration_ms": None,
                    "output": {},
                    "error": None,
                }
                for s in stages
            ],
            "result": None,
            "_t0": time.perf_counter(),
        }
        with self._lock:
            self._runs[run_id] = run
            while len(self._runs) > self._max_runs:
                self._runs.popitem(last=False)
        return run_id

    def finish_run(self, run_id: str, result: Any = None, error: str | None = None) -> None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                return
            run["finished_at"] = _now_iso()
            run["duration_ms"] = round((time.perf_counter() - run["_t0"]) * 1000, 2)
            run["result"] = result
            if error:
                run["status"] = FAILED
                run["error"] = error
            else:
                run["status"] = COMPLETED
            # Stages that never started are reported as skipped, not completed.
            for st in run["stages"]:
                if st["status"] == PENDING:
                    st["status"] = SKIPPED
                elif st["status"] == RUNNING:  # should not happen, but never lie
                    st["status"] = FAILED
                    st["error"] = st["error"] or "Stage did not report completion"

    def get_run(self, run_id: str) -> dict | None:
        with self._lock:
            run = self._runs.get(run_id)
            return self._public(run) if run else None

    def list_runs(self, kind: str | None = None, limit: int = 50) -> list[dict]:
        with self._lock:
            runs = [r for r in reversed(self._runs.values()) if kind is None or r["kind"] == kind]
            return [self._summary(r) for r in runs[:limit]]

    # ---------------------------------------------------------------- stages
    def _stage_record(self, run: dict, name: str) -> dict:
        for st in run["stages"]:
            if st["name"] == name:
                return st
        st = {"name": name, "status": PENDING, "started_at": None, "finished_at": None,
              "duration_ms": None, "output": {}, "error": None}
        run["stages"].append(st)
        return st

    @contextmanager
    def stage(self, run_id: str | None, name: str) -> Iterator[StageHandle]:
        """Time a real block of work and record its outcome."""
        if run_id is None:
            yield StageHandle({"output": {}})
            return
        with self._lock:
            run = self._runs[run_id]
            record = self._stage_record(run, name)
            record["status"] = RUNNING
            record["started_at"] = _now_iso()
        t0 = time.perf_counter()
        handle = StageHandle(record)
        try:
            yield handle
        except Exception as exc:
            with self._lock:
                record["status"] = FAILED
                record["error"] = f"{type(exc).__name__}: {exc}"[:500]
                record["finished_at"] = _now_iso()
                record["duration_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            raise
        else:
            with self._lock:
                record["status"] = COMPLETED
                record["finished_at"] = _now_iso()
                record["duration_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    def skip_stage(self, run_id: str | None, name: str, reason: str) -> None:
        if run_id is None:
            return
        with self._lock:
            record = self._stage_record(self._runs[run_id], name)
            record["status"] = SKIPPED
            record["output"]["reason"] = reason

    # --------------------------------------------------------------- metrics
    def metrics(self) -> dict:
        """Aggregate timings from runs still held in memory."""
        with self._lock:
            runs = copy.deepcopy(list(self._runs.values()))
        agg: dict[str, dict] = {}
        totals = {"query": [], "ingestion": []}
        failures = {"query": 0, "ingestion": 0}
        for run in runs:
            kind = "query" if run["kind"] == "query" else "ingestion"
            if run["status"] == RUNNING:
                continue
            if run["status"] == FAILED:
                failures[kind] += 1
            if run["duration_ms"] is not None:
                totals[kind].append(run["duration_ms"])
            for st in run["stages"]:
                a = agg.setdefault(st["name"], {"count": 0, "failed": 0, "durations": []})
                if st["status"] == COMPLETED and st["duration_ms"] is not None:
                    a["count"] += 1
                    a["durations"].append(st["duration_ms"])
                elif st["status"] == FAILED:
                    a["failed"] += 1

        def summarise(values: list[float]) -> dict:
            if not values:
                return {"count": 0, "avg_ms": None, "min_ms": None, "max_ms": None}
            return {
                "count": len(values),
                "avg_ms": round(sum(values) / len(values), 2),
                "min_ms": round(min(values), 2),
                "max_ms": round(max(values), 2),
            }

        return {
            "scope": "In-memory history since the server started (most recent runs only).",
            "runs_held": len(runs),
            "stages": {
                name: {**summarise(a["durations"]), "failed": a["failed"]} for name, a in agg.items()
            },
            "totals": {k: {**summarise(v), "failed": failures[k]} for k, v in totals.items()},
        }

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _public(run: dict) -> dict:
        return copy.deepcopy({k: v for k, v in run.items() if not k.startswith("_")})

    @staticmethod
    def _summary(run: dict) -> dict:
        return {
            "run_id": run["run_id"],
            "kind": run["kind"],
            "label": run["label"],
            "status": run["status"],
            "created_at": run["created_at"],
            "duration_ms": run["duration_ms"],
            "error": run["error"],
            "stage_durations": {s["name"]: s["duration_ms"] for s in run["stages"]},
        }
