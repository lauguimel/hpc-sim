#!/usr/bin/env python3
"""Seed the hpc-sim database with real convergence data from downscalewind.

Reads the convergence manifest and OpenFOAM logs to populate cases.db
with 8 completed cases including residual data for the convergence drawer.

Usage:
    conda run -n hpc-sim python scripts/seed_db.py [--db cases.db]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Allow running from project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from hpc_sim.core.db import CaseDatabase
from hpc_sim.core.state import CaseState

DOWNSCALEWIND = Path(__file__).resolve().parent.parent.parent / "downscalewind"
CASES_DIR = DOWNSCALEWIND / "data" / "convergence" / "cases"
MANIFEST = CASES_DIR / "convergence_study_manifest.json"

# Remote base on HPC
REMOTE_BASE = "/home/maitreje/rheotool_bbSF/convergence"


def parse_residuals(log_path: Path, max_iters: int = 1000) -> dict[str, list[float]]:
    """Parse OpenFOAM log to extract initial residuals per field.

    Returns dict like {"Ux": [1.0, 0.38, ...], "p": [1.0, 0.53, ...], ...}
    Only keeps the first "Solving for" line per field per timestep.
    """
    residuals: dict[str, list[float]] = {}
    current_time = None
    seen_fields: set[str] = set()

    pattern = re.compile(
        r"Solving for (\w+), Initial residual = ([\d.e+-]+)"
    )

    with open(log_path) as f:
        for line in f:
            if line.startswith("Time = "):
                try:
                    current_time = int(line.split("=")[1].strip())
                except ValueError:
                    continue
                if current_time > max_iters:
                    break
                seen_fields.clear()
                continue

            m = pattern.search(line)
            if m and current_time is not None:
                field = m.group(1)
                if field in seen_fields:
                    continue  # skip inner corrector iterations (e.g. multiple p solves)
                seen_fields.add(field)
                val = float(m.group(2))
                residuals.setdefault(field, []).append(val)

    return residuals


def seed(db_path: str = "cases.db") -> None:
    if not MANIFEST.exists():
        print(f"ERROR: Manifest not found: {MANIFEST}")
        sys.exit(1)

    manifest = json.loads(MANIFEST.read_text())
    db = CaseDatabase(db_path)

    # Create project
    db.add_project(
        project_id="convergence_study",
        name="Mesh Convergence Study",
        profile_path="configs/aqua.yaml",
        local_base=str(CASES_DIR),
        remote_base=REMOTE_BASE,
    )

    count = 0
    for case_id, params in manifest.items():
        # Skip if already exists
        if db.get_case(case_id):
            print(f"  skip {case_id} (already exists)")
            continue

        local_dir = str(CASES_DIR / case_id)
        remote_dir = f"{REMOTE_BASE}/{case_id}"

        db.add_case(
            case_id,
            parameters=params,
            group_name=f"res_{params['resolution_m']}m",
            local_dir=local_dir,
            remote_dir=remote_dir,
            end_time=1000.0,
            solver="simpleFoam",
            project_id="convergence_study",
        )

        # Advance through state machine to COMPLETED
        for state in [
            CaseState.GENERATED,
            CaseState.UPLOADED,
            CaseState.SUBMITTED,
            CaseState.RUNNING,
            CaseState.COMPLETED,
        ]:
            db.update_state(case_id, state)

        # Parse residuals from log
        log_path = CASES_DIR / case_id / "log.simpleFoam"
        results: dict = {"latest_time": 1000.0}
        if log_path.exists():
            residuals = parse_residuals(log_path)
            results["residuals"] = residuals
            n_iters = max(len(v) for v in residuals.values()) if residuals else 0
            results["n_iterations"] = n_iters
            print(f"  {case_id}: {n_iters} iterations, fields={list(residuals.keys())}")
        else:
            print(f"  {case_id}: no log found")

        db.set_results(case_id, results)
        db.update_state(case_id, CaseState.COMPLETED, latest_time=1000.0)
        count += 1

    db.close()
    print(f"\nSeeded {count} cases into {db_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed hpc-sim DB")
    parser.add_argument("--db", default="cases.db", help="Database path")
    args = parser.parse_args()
    seed(args.db)
