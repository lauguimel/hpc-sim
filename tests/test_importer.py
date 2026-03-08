"""Tests for ProjectImporter and related DB project methods."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hpc_sim.core.db import CaseDatabase
from hpc_sim.core.state import CaseState
from hpc_sim.importer import ProjectImporter


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def db(tmp_path):
    with CaseDatabase(str(tmp_path / "test.db")) as database:
        yield database


@pytest.fixture()
def importer(db):
    return ProjectImporter(db)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_manifest(tmp_path: Path, filename: str = "manifest.json", data: dict = None) -> Path:
    if data is None:
        data = {
            "project": "proj_alpha",
            "cases": [
                {
                    "case_id": "case_001",
                    "group": "mesh_conv",
                    "parameters": {"resolution_m": 500, "direction_deg": 231},
                    "local_dir": "/data/cases/case_001",
                    "remote_dir": "/scratch/user/case_001",
                    "state": "done",
                    "latest_time": 1000.0,
                },
                {
                    "case_id": "case_002",
                    "group": "mesh_conv",
                    "parameters": {"resolution_m": 250},
                    "state": "running",
                    "latest_time": 500.0,
                },
                {
                    "case_id": "case_003",
                    "parameters": {},
                    "state": "failed",
                },
            ],
        }
    path = tmp_path / filename
    path.write_text(json.dumps(data))
    return path


# ---------------------------------------------------------------------------
# test_from_hpc_manifest_inserts_cases
# ---------------------------------------------------------------------------

def test_from_hpc_manifest_inserts_cases(importer, db, tmp_path):
    """Manifest with 5 cases across 2 projects should insert all of them."""
    manifest1 = make_manifest(tmp_path, "m1.json")
    manifest2_data = {
        "project": "proj_beta",
        "cases": [
            {"case_id": "case_004", "state": "uploaded", "parameters": {"x": 1}},
            {"case_id": "case_005", "state": "submitted", "parameters": {"x": 2}},
        ],
    }
    manifest2 = tmp_path / "m2.json"
    manifest2.write_text(json.dumps(manifest2_data))

    ids1 = importer.from_hpc_manifest(manifest1)
    ids2 = importer.from_hpc_manifest(manifest2)

    assert set(ids1) == {"case_001", "case_002", "case_003"}
    assert set(ids2) == {"case_004", "case_005"}

    # Verify total count
    all_cases = db.list_cases()
    assert len(all_cases) == 5

    # Verify state mapping: "done" -> completed
    c1 = db.get_case("case_001")
    assert c1 is not None
    assert c1["state"] == CaseState.COMPLETED.value

    # Verify state mapping: "running" -> running
    c2 = db.get_case("case_002")
    assert c2 is not None
    assert c2["state"] == CaseState.RUNNING.value

    # Verify parameters stored correctly
    assert c1["parameters"] == {"resolution_m": 500, "direction_deg": 231}
    assert c1["group_name"] == "mesh_conv"
    assert c1["project_id"] == "proj_alpha"

    # Verify local/remote dirs
    assert c1["local_dir"] == "/data/cases/case_001"
    assert c1["remote_dir"] == "/scratch/user/case_001"


# ---------------------------------------------------------------------------
# test_get_project_summary_returns_counts
# ---------------------------------------------------------------------------

def test_get_project_summary_returns_counts(importer, db, tmp_path):
    """get_project_summary should return per-state counts for each project."""
    manifest = make_manifest(tmp_path)
    importer.from_hpc_manifest(manifest)

    summaries = db.get_project_summary()
    assert len(summaries) == 1

    s = summaries[0]
    assert s["project_id"] == "proj_alpha"
    assert s["name"] == "proj_alpha"
    counts = s["counts"]
    # 1 done (completed), 1 running, 1 failed
    assert counts.get(CaseState.COMPLETED.value, 0) == 1
    assert counts.get(CaseState.RUNNING.value, 0) == 1
    assert counts.get(CaseState.FAILED.value, 0) == 1
    assert counts["total"] == 3


def test_get_project_summary_multiple_projects(importer, db, tmp_path):
    """Summary should list each project separately with correct totals."""
    m1 = make_manifest(tmp_path, "m1.json")
    m2_data = {
        "project": "proj_beta",
        "cases": [
            {"case_id": "case_b1", "state": "done", "parameters": {}},
            {"case_id": "case_b2", "state": "done", "parameters": {}},
        ],
    }
    m2 = tmp_path / "m2.json"
    m2.write_text(json.dumps(m2_data))

    importer.from_hpc_manifest(m1)
    importer.from_hpc_manifest(m2)

    summaries = db.get_project_summary()
    assert len(summaries) == 2

    by_id = {s["project_id"]: s for s in summaries}
    assert by_id["proj_alpha"]["counts"]["total"] == 3
    assert by_id["proj_beta"]["counts"]["total"] == 2
    assert by_id["proj_beta"]["counts"].get(CaseState.COMPLETED.value, 0) == 2


# ---------------------------------------------------------------------------
# test_from_directory_detects_foam_cases
# ---------------------------------------------------------------------------

def test_from_directory_detects_foam_cases(importer, db, tmp_path):
    """Directories containing Allrun or *.foam should be detected as cases."""
    # Case with Allrun
    case_a = tmp_path / "case_allrun"
    case_a.mkdir()
    (case_a / "Allrun").touch()

    # Case with .foam sentinel
    case_b = tmp_path / "case_foam"
    case_b.mkdir()
    (case_b / "case_foam.foam").touch()

    # Non-case directory (no markers)
    case_c = tmp_path / "not_a_case"
    case_c.mkdir()
    (case_c / "README.txt").touch()

    # Case with controlDict to test endTime extraction
    case_d = tmp_path / "case_with_controldict"
    case_d.mkdir()
    (case_d / "Allrun").touch()
    system_dir = case_d / "system"
    system_dir.mkdir()
    (system_dir / "controlDict").write_text(
        "application simpleFoam;\n"
        "endTime  2000;\n"
        "deltaT   1;\n"
    )

    inserted = importer.from_directory(tmp_path, project_id="scan_proj")

    assert set(inserted) == {"case_allrun", "case_foam", "case_with_controldict"}
    assert "not_a_case" not in inserted

    # All inserted cases have the correct project_id
    for cid in inserted:
        c = db.get_case(cid)
        assert c is not None
        assert c["project_id"] == "scan_proj"

    # State defaults to created
    ca = db.get_case("case_allrun")
    assert ca["state"] == CaseState.CREATED.value

    # endTime extracted from controlDict
    cd = db.get_case("case_with_controldict")
    assert cd["end_time"] == 2000.0


def test_from_directory_no_project_id(importer, db, tmp_path):
    """from_directory works without a project_id."""
    case_x = tmp_path / "my_case"
    case_x.mkdir()
    (case_x / "Allrun").touch()

    inserted = importer.from_directory(tmp_path)
    assert "my_case" in inserted
    c = db.get_case("my_case")
    assert c["project_id"] is None


# ---------------------------------------------------------------------------
# test_duplicate_import_is_idempotent
# ---------------------------------------------------------------------------

def test_duplicate_import_is_idempotent(importer, db, tmp_path):
    """Re-importing the same manifest should not raise or duplicate cases."""
    manifest = make_manifest(tmp_path)
    ids1 = importer.from_hpc_manifest(manifest)
    ids2 = importer.from_hpc_manifest(manifest)

    # Second import returns empty (all duplicates skipped)
    assert ids1 == ["case_001", "case_002", "case_003"]
    assert ids2 == []
    assert len(db.list_cases()) == 3
