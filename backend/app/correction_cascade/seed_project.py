"""Seed the six Correction Cascade v0 scenarios into a local Pixi project.

Run from backend/: python -m app.correction_cascade.seed_project
"""
from __future__ import annotations

import argparse

import httpx

from app.correction_cascade.project_setup import (
    ensure_project_and_scenarios,
    require_loopback_base_url,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--project-name", default="Correction Cascade v0")
    args = parser.parse_args()

    require_loopback_base_url(args.base_url)
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=10.0) as client:
        project_id, scenarios = ensure_project_and_scenarios(
            client,
            project_name=args.project_name,
        )
    print(f"Pixi project: {project_id}")
    print("Correction Cascade v0 scenarios:")
    for key, scenario_id in scenarios.items():
        print(f"  {key}: {scenario_id}")


if __name__ == "__main__":
    main()
