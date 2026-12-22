"""Durable acquisition records, serialized using the publication coordinator."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from geoproduct.project_paths import project_path
from geoproduct.schemas._base import Contract
from geoproduct.workspace import Workspace


class OperationRecordError(ValueError):
    """A persisted acquisition operation cannot be trusted."""

    code = "invalid_operation_record"


State = Literal[
    "requested",
    "acquiring",
    "prepared",
    "published",
    "validated",
    "rejected",
    "recovery_required",
    "abandoned",
]
TRANSITIONS: dict[str, set[str]] = {
    "requested": {"acquiring", "recovery_required"},
    "acquiring": {"prepared", "recovery_required"},
    "prepared": {"published", "recovery_required"},
    "published": {"validated", "rejected", "recovery_required"},
    "recovery_required": {"validated", "rejected", "abandoned"},
    "validated": set(),
    "rejected": set(),
    "abandoned": set(),
}


class Transition(Contract):
    previous: State | None
    state: State
    timestamp: datetime
    reason: str | None = None


class Operation(Contract):
    version: Literal["geoproduct-acquisition-operation/v1"] = "geoproduct-acquisition-operation/v1"
    operation_id: str = Field(pattern=r"^operation_[0-9a-f]{32}$")
    request_id: str = Field(pattern=r"^request_[0-9a-f]{32}$")
    project_id: str = Field(pattern=r"^project_[0-9a-f]{32}$")
    artifact_id: str = Field(pattern=r"^artifact_[0-9a-f]{32}$")
    request_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    state: State = "requested"
    bundle_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    transitions: list[Transition]

    def advance(self, state: State, reason: str | None = None) -> None:
        if state not in TRANSITIONS[self.state]:
            raise ValueError(f"invalid operation transition: {self.state} to {state}")
        self.transitions.append(
            Transition(previous=self.state, state=state, timestamp=datetime.now(UTC), reason=reason)
        )
        self.state = state


def operation_path(project: Path, operation_id: str) -> Path:
    if not re.fullmatch(r"operation_[0-9a-f]{32}", operation_id):
        raise ValueError("invalid operation identifier")
    return project_path(project, "metadata", "acquisition-operations", f"{operation_id}.json")


def journal_dir(project: Path) -> Path:
    return project_path(project, "metadata", "acquisition-journals")


def save_operation(project: Path, operation: Operation) -> None:
    path = operation_path(project, operation.operation_id)
    Workspace.publish_files(
        journal_dir(project),
        {
            path: json.dumps(
                operation.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            ).encode()
        },
    )


def load_operation(project: Path, operation_id: str, project_id: str) -> Operation:
    path = operation_path(project, operation_id)
    try:
        return _load_operation(path, operation_id, project_id)
    except ValueError as exc:
        raise OperationRecordError(str(exc)) from exc


def _load_operation(path: Path, operation_id: str, project_id: str) -> Operation:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != "geoproduct-acquisition-operation/v1":
        raise ValueError("unsupported acquisition operation record")
    operation = Operation.model_validate(data)
    if operation.operation_id != operation_id or operation.project_id != project_id:
        raise ValueError("acquisition operation identity mismatch")
    if (
        not operation.transitions
        or operation.transitions[0].previous is not None
        or operation.transitions[0].state != "requested"
    ):
        raise ValueError("invalid operation history")
    for previous, current in zip(operation.transitions, operation.transitions[1:], strict=False):
        if (
            current.previous != previous.state
            or current.state not in TRANSITIONS[previous.state]
            or current.timestamp < previous.timestamp
        ):
            raise ValueError("invalid operation history")
    if operation.transitions[-1].state != operation.state:
        raise ValueError("operation state does not match history")
    if (
        any(item.state == "prepared" for item in operation.transitions)
        and not operation.bundle_digest
    ):
        raise ValueError("prepared operation is missing its bundle digest")
    return operation
