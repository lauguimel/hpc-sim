"""Solver adapters — one per simulation code (OpenFOAM, Plume.jl, ...)."""

from hpc_sim.solvers.base import SolverAdapter, SolverLog, CaseStatus
from hpc_sim.solvers.openfoam import OpenFOAMAdapter

__all__ = ["SolverAdapter", "SolverLog", "CaseStatus", "OpenFOAMAdapter"]
