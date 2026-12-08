"""Run the six Correction Cascade v0 scenarios five times against local Pixi.

Each agent run is sequential and receives an idempotency key. Reusing --batch-id
resumes/replays the same 30 requests without creating duplicate runs. A new batch-id
starts a new set of executions.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

from app.correction_cascade.project_setup import (
    ensure_project_and_scenarios,
    require_loopback_base_url,
)
from app.correction_cascade.scenarios import correction_cascade_scenarios, scenario_key

REPETITIONS = 5
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--project-name", default="Correction Cascade v0")
    parser.add_argument("--batch-id", default=None, help="Reuse this ID to resume the same idempotent batch.")
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="Required because each request invokes the configured LiveKit model.",
    )
    args = parser.parse_args()

    require_loopback_base_url(args.base_url)
    if not args.confirm_live:
        parser.error("Add --confirm-live to explicitly allow LiveKit model calls.")
    expected_version = os.getenv("PIXI_LIVEKIT_AGENT_VERSION", "").strip()
    if not expected_version:
        parser.error("Set PIXI_LIVEKIT_AGENT_VERSION in this process to the immutable baseline identifier.")

    batch_id = args.batch_id or f"ccv0-{uuid4().hex[:12]}"
    rows: list[dict[str, object]] = []
    statuses: Counter[str] = Counter()
    started_at = datetime.now(UTC).isoformat()

    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=45.0) as client:
        project_id, scenario_ids = ensure_project_and_scenarios(
            client,
            project_name=args.project_name,
        )
        scenarios = correction_cascade_scenarios()
        planned = len(scenarios) * REPETITIONS
        print(f"Project: {project_id}")
        print(f"Batch: {batch_id}")
        print(f"Plan: {len(scenarios)} scenarios × {REPETITIONS} repetitions = {planned} sequential LiveKit runs")
        print(f"Expected agent version: {expected_version}")

        run_number = 0
        for scenario in scenarios:
            key = scenario_key(scenario)
            scenario_id = scenario_ids[key]
            for repetition in range(1, REPETITIONS + 1):
                run_number += 1
                idempotency_key = f"{batch_id}:{key}:rep-{repetition}"
                response = client.post(
                    f"/api/v1/projects/{project_id}/scenarios/{scenario_id}/agent-runs",
                    headers={"Idempotency-Key": idempotency_key},
                )
                response.raise_for_status()
                run = response.json()
                version = run.get("agent_version")
                if run.get("evidence_mode") != "live":
                    raise RuntimeError(
                        f"{key} repetition {repetition} did not return live evidence; "
                        "stopping the batch."
                    )
                if version != expected_version:
                    raise RuntimeError(
                        f"{key} repetition {repetition} returned agent_version={version!r}, "
                        f"expected {expected_version!r}; stopping the batch."
                    )

                status = str(run.get("status", "unknown"))
                statuses[status] += 1
                row = {
                    "batch_id": batch_id,
                    "project_id": project_id,
                    "scenario_key": key,
                    "scenario_id": scenario_id,
                    "repetition": repetition,
                    "run_id": run.get("id"),
                    "status": status,
                    "evidence_mode": run.get("evidence_mode"),
                    "variant": run.get("variant"),
                    "agent_version": version,
                    "checks": run.get("checks", []),
                    "observations": run.get("observations", []),
                    "idempotency_replay_status_code": response.status_code,
                }
                rows.append(row)
                print(f"[{run_number:02d}/{planned}] {key} rep {repetition}: {status}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    result_path = RESULTS_DIR / f"{batch_id}.jsonl"
    _write_jsonl(result_path, rows)
    summary = {
        "experiment": "correction-cascade-v0",
        "batch_id": batch_id,
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "project_id": project_id,
        "agent_version": expected_version,
        "scenario_count": len(correction_cascade_scenarios()),
        "repetitions_per_scenario": REPETITIONS,
        "planned_runs": len(correction_cascade_scenarios()) * REPETITIONS,
        "recorded_rows": len(rows),
        "status_counts": dict(statuses),
        "results_jsonl": str(result_path),
        "results_are_observed": True,
    }
    summary_path = RESULTS_DIR / f"{batch_id}.summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
