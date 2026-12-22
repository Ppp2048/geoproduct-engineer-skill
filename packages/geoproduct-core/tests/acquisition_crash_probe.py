"""Controlled, independent-process interruption of acquisition boundaries."""

import json
import sys
import threading
from pathlib import Path

import geoproduct.acquisition as acquisition
import geoproduct.publication as publication
from geoproduct.artifact_migration import migrate_artifact
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.source_registry import UsageRequest


def main() -> None:
    config = json.loads(Path(sys.argv[1]).read_text())
    marker = Path(config["marker"])
    phase = config["phase"]

    def block() -> None:
        marker.write_text("reached", encoding="utf-8")
        if config.get("release"):
            sys.stdin.readline()
        else:
            threading.Event().wait(120)

    prepared = False

    def boundary(name: str) -> None:
        nonlocal prepared
        if name == "prepared":
            prepared = True
        if name == phase:
            block()

    acquisition._acquisition_boundary = boundary
    if phase == "migration_installed":

        def migration_boundary(name: str) -> None:
            if name == "installed":
                block()

        publication._boundary = migration_boundary
        migrate_artifact(Path(config["project"]), config["artifact_id"])
        return
    if phase == "recovery_required":
        acquisition.recover_operation(Path(config["project"]), config["operation_id"])
        return
    if phase == "artifact_staging":

        def staging_boundary(name: str) -> None:
            if prepared and name == "staged":
                block()

        publication._boundary = staging_boundary
    if phase in {"lifecycle_install", "lifecycle_final_install"}:
        count = 0

        def publication_boundary(name: str) -> None:
            nonlocal count
            if name == "installed":
                count += 1
                if count == (6 if phase == "lifecycle_final_install" else 2):
                    block()

        publication._boundary = publication_boundary
    if config.get("started"):
        Path(config["started"]).touch()
    result = acquisition.acquire_offline(
        Path(config["project"]),
        ExecutionRequest.model_validate(config["request"]),
        UsageRequest(attribution_provided=True),
    )
    print(json.dumps({"artifact_id": result.artifact_id}), flush=True)


if __name__ == "__main__":
    main()
