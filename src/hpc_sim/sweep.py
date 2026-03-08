"""
Sweep generator: expand parameter combinations and bulk-insert into CaseDatabase.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import yaml

from .core.db import CaseDatabase


class SweepGenerator:
    """Generate all parameter combinations from a YAML sweep config.

    The YAML file must have a ``parameters`` block mapping parameter names
    to lists of values.  All combinations are expanded via
    ``itertools.product`` and bulk-inserted into *db* as cases with state
    ``"created"``.

    Args:
        config_path: Path to the YAML sweep configuration file.
        db: :class:`~hpc_sim.core.db.CaseDatabase` instance to write into.
        group_name: Optional group name applied to all generated cases.
        case_id_prefix: Prefix for auto-generated case IDs (default: ``"case"``).
    """

    def __init__(
        self,
        config_path: Path | str,
        db: CaseDatabase,
        *,
        group_name: str | None = None,
        case_id_prefix: str = "case",
    ) -> None:
        self.config_path = Path(config_path)
        self.db = db
        self.group_name = group_name
        self.case_id_prefix = case_id_prefix

    def _load_config(self) -> dict[str, list[Any]]:
        with self.config_path.open() as f:
            raw = yaml.safe_load(f)
        parameters: dict[str, list[Any]] = raw["parameters"]
        return parameters

    def generate(self) -> list[str]:
        """Expand all combinations and insert them into the database.

        Returns:
            List of generated case IDs.
        """
        parameters = self._load_config()
        keys = list(parameters.keys())
        value_lists = [parameters[k] for k in keys]

        cases: list[dict] = []
        case_ids: list[str] = []

        for i, combo in enumerate(itertools.product(*value_lists)):
            params = dict(zip(keys, combo))
            case_id = f"{self.case_id_prefix}_{i:04d}"
            cases.append(
                {
                    "case_id": case_id,
                    "parameters": params,
                    "group_name": self.group_name,
                }
            )
            case_ids.append(case_id)

        self.db.add_cases(cases)
        return case_ids
