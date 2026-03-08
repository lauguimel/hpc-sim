"""
Explicit state machine for OpenFOAM case lifecycle.

Each case transitions through well-defined states from creation to archival.
Transitions are validated to prevent illegal state changes (e.g. submitting
a case that hasn't been uploaded yet).
"""

from __future__ import annotations

from enum import Enum


class CaseState(str, Enum):
    """Lifecycle state of an OpenFOAM simulation case."""

    CREATED = "created"
    GENERATED = "generated"
    UPLOADED = "uploaded"
    SUBMITTED = "submitted"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    WALLTIME = "walltime"
    DOWNLOADED = "downloaded"
    ARCHIVED = "archived"


class InvalidTransition(ValueError):
    """Raised when attempting an illegal state transition."""

    def __init__(self, current: CaseState, target: CaseState) -> None:
        self.current = current
        self.target = target
        super().__init__(
            f"Invalid transition: {current.value!r} -> {target.value!r}"
        )


VALID_TRANSITIONS: dict[CaseState, list[CaseState]] = {
    CaseState.CREATED: [CaseState.GENERATED],
    CaseState.GENERATED: [CaseState.UPLOADED, CaseState.CREATED],
    CaseState.UPLOADED: [CaseState.SUBMITTED, CaseState.GENERATED],
    CaseState.SUBMITTED: [CaseState.QUEUED, CaseState.RUNNING, CaseState.FAILED],
    CaseState.QUEUED: [CaseState.RUNNING, CaseState.FAILED],
    CaseState.RUNNING: [CaseState.COMPLETED, CaseState.FAILED, CaseState.WALLTIME],
    CaseState.COMPLETED: [CaseState.DOWNLOADED],
    CaseState.FAILED: [CaseState.CREATED, CaseState.GENERATED, CaseState.UPLOADED],
    CaseState.WALLTIME: [CaseState.SUBMITTED, CaseState.FAILED],
    CaseState.DOWNLOADED: [CaseState.ARCHIVED],
    CaseState.ARCHIVED: [],
}

# States where a PBS job is expected to be active
ACTIVE_JOB_STATES = frozenset({
    CaseState.SUBMITTED,
    CaseState.QUEUED,
    CaseState.RUNNING,
})

# Terminal states (no further transitions possible or meaningful)
TERMINAL_STATES = frozenset({
    CaseState.ARCHIVED,
})


def validate_transition(current: CaseState, target: CaseState) -> bool:
    """Check whether a state transition is allowed.

    Args:
        current: The current state.
        target: The desired target state.

    Returns:
        ``True`` if the transition is valid.
    """
    return target in VALID_TRANSITIONS.get(current, [])


def transition(current: CaseState, target: CaseState) -> CaseState:
    """Perform a validated state transition.

    Args:
        current: The current state.
        target: The desired target state.

    Returns:
        The new state (same as *target*).

    Raises:
        InvalidTransition: If the transition is not allowed.
    """
    if not validate_transition(current, target):
        raise InvalidTransition(current, target)
    return target
