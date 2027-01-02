"""The ``geoproduct`` command: list stages, check, run, resume and inspect pipelines.

Exit codes: 0 success, 1 failed run or error, 2 usage error, 3 run cancelled,
130 interrupted (Ctrl+C; the run is recorded as cancelled and can be resumed).
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from geoproduct.acquisition import (
    AcquisitionError,
    ArtifactCompatibilityError,
    available_connectors,
    execute_offline,
    execute_source,
    inspect_operation,
    list_operations,
    read_artifact,
    recover_acquisition_publication,
    recover_operation,
)
from geoproduct.acquisition_lifecycle import OperationRecordError
from geoproduct.artifact_migration import migrate_artifact, read_migration
from geoproduct.connector_contract import ExecutionRequest
from geoproduct.engine import Runner, load_spec_file
from geoproduct.engine.spec import with_params
from geoproduct.errors import GeoProductError
from geoproduct.project import (
    ProjectSpec,
    answer,
    create_project,
    load_spec,
    open_project,
    questions,
)
from geoproduct.project_paths import project_path
from geoproduct.providers.registry import builtin_providers
from geoproduct.schemas import ErrorCode, RunRecord, RunStatus
from geoproduct.source_registry import (
    SourceRegistry,
    UsageRequest,
    associate_source,
    check_usage,
    parse_source,
)
from geoproduct.source_snapshots import read_snapshot, snapshot_source
from geoproduct.workspace import DEFAULT_WORKSPACE, ENV_ALLOWED_DIRS, ENV_WORKSPACE, Workspace

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_CANCELLED, EXIT_INTERRUPTED = 0, 1, 2, 3, 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="geoproduct",
        description="Run evidence-backed geospatial data pipelines.",
        epilog=(
            "examples:\n"
            "  geoproduct stages\n"
            "  geoproduct plan examples/pipelines/hospitals.yaml\n"
            "  geoproduct run examples/pipelines/hospitals.yaml --param output_name=clinics\n"
            "  geoproduct run examples/pipelines/csv-enrich.yaml --allow examples/data\n"
            "  geoproduct status RUN_ID"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--workspace",
        help=f"folder for runs and outputs (default: ${ENV_WORKSPACE} or {DEFAULT_WORKSPACE})",
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="DIR",
        help=f"also allow reading and exporting in DIR (repeatable; adds to ${ENV_ALLOWED_DIRS})",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    diff = commands.add_parser("diff", help="compare two successful runs by stable record id")
    diff.add_argument("before")
    diff.add_argument("after")
    diff.add_argument("--stage", required=True, help="records stage in both runs")
    diff.add_argument("--after-stage", help="override stage for the second run")
    commands.add_parser("stages", help="list the registered stages")
    describe = commands.add_parser("stage", help="describe one stage and its parameters")
    describe.add_argument("name")

    for name, text in (("plan", "check a pipeline without running it"), ("run", "run a pipeline")):
        command = commands.add_parser(name, help=text)
        command.add_argument("spec", help="pipeline file (YAML or JSON)")
        _param_option(command)

    resume = commands.add_parser("resume", help="continue a failed or cancelled run")
    resume.add_argument("run_id")
    _param_option(resume)

    for name, text in (("status", "show a run"), ("cancel", "ask a run to stop")):
        commands.add_parser(name, help=text).add_argument("run_id")
    commands.add_parser("runs", help="list runs in the workspace")
    project = commands.add_parser("project", help="prepare and create a project")
    project_commands = project.add_subparsers(dest="project_command", required=True)
    build_local = project_commands.add_parser(
        "build", help="Preview or approve an offline GeoJSON project"
    )
    build_local.add_argument("goal")
    build_local.add_argument("--brief", type=Path)
    build_local.add_argument("--approve")
    replay_local = project_commands.add_parser(
        "replay", help="Rebuild a verified local project package"
    )
    replay_local.add_argument("package", type=Path)
    replay_local.add_argument("--sha256", required=True)
    draft = project_commands.add_parser("draft", help="print a new project draft as JSON")
    draft.add_argument("--name", required=True)
    draft.add_argument("--description", required=True)
    pending = project_commands.add_parser("questions", help="list unresolved requirements")
    pending.add_argument("spec")
    respond = project_commands.add_parser("answer", help="print an updated draft as JSON")
    respond.add_argument("spec")
    respond.add_argument("field")
    respond.add_argument("value", help="JSON answer, for example true or a quoted string")
    create = project_commands.add_parser("create", help="create a project in the workspace")
    create.add_argument("spec")
    show = project_commands.add_parser("show", help="load and validate a project")
    show.add_argument("project_id")
    source = commands.add_parser("source", help="manage local source and licence metadata")
    source_commands = source.add_subparsers(dest="source_command", required=True)
    register = source_commands.add_parser("register", help="register a source JSON record")
    register.add_argument("record")
    inspect = source_commands.add_parser("show", help="show a registered source")
    inspect.add_argument("source_id")
    source_commands.add_parser("list", help="list registered sources")
    validate = source_commands.add_parser("validate", help="check a source and optional usage")
    validate.add_argument("source_id")
    validate.add_argument("--usage", help="JSON usage request")
    attach = source_commands.add_parser("associate", help="snapshot a source in a project")
    attach.add_argument("project_id")
    attach.add_argument("source_id")
    for name in ("snapshots", "refresh"):
        command = source_commands.add_parser(name, help=f"{name} project source snapshots")
        command.add_argument("project_id")
        command.add_argument("source_id")
    inspect_snapshot = source_commands.add_parser("snapshot", help="inspect a project snapshot")
    inspect_snapshot.add_argument("project_id")
    inspect_snapshot.add_argument("source_id")
    inspect_snapshot.add_argument("digest")
    artifact = commands.add_parser("artifact", help="inspect an acquired project artifact")
    artifact.add_argument("project_id")
    artifact.add_argument("artifact_id")
    mirror = commands.add_parser("overture-digest", help="Hash the local project Overture mirror")
    mirror.add_argument("project_id")
    mirror.add_argument("release")
    mirror.add_argument("theme", choices=["places", "buildings", "transportation", "divisions"])
    commands.add_parser("connectors", help="list built-in acquisition connector capabilities")
    acquire = commands.add_parser("acquire", help="acquire a registered project source")
    acquire.add_argument("project_id")
    acquire.add_argument("request", help="path to a JSON execution request")
    acquire.add_argument("--usage", required=True, help="JSON usage declaration")
    acquire.add_argument("--allow-network", action="store_true", help="allow network connectors")
    migration = commands.add_parser("artifact-migrate", help="reassess a legacy artifact")
    migration.add_argument("project_id")
    migration.add_argument("artifact_id")
    migrated = commands.add_parser("artifact-migration", help="inspect a migrated representation")
    migrated.add_argument("project_id")
    migrated.add_argument("digest")
    operations = commands.add_parser(
        "acquisition-operations", help="list acquisition operation records"
    )
    operations.add_argument("project_id")
    operation = commands.add_parser(
        "acquisition-operation", help="inspect an acquisition operation"
    )
    operation.add_argument("project_id")
    operation.add_argument("operation_id")
    recovery = commands.add_parser("acquisition-recover", help="recover an interrupted acquisition")
    recovery.add_argument("project_id")
    recovery.add_argument("operation_id")
    publication_recovery = commands.add_parser(
        "acquisition-recover-publication", help="recover acquisition publication journals"
    )
    publication_recovery.add_argument("project_id")
    return parser


def _param_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="set a declared pipeline parameter; VALUE is JSON, or text if not valid JSON",
    )


def parse_params(items: Sequence[str]) -> dict[str, JsonValue]:
    params: dict[str, JsonValue] = {}
    for item in items:
        name, sep, raw = item.partition("=")
        if not sep or not name.strip():
            raise GeoProductError(
                ErrorCode.invalid_input,
                f"--param needs NAME=VALUE, got '{item}'.",
                hint="For example --param area='{\"bbox\": [0, 0, 1, 1]}' or --param name=text.",
            )
        try:
            value: JsonValue = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        params[name.strip()] = value
    return params


def make_workspace(args: argparse.Namespace) -> Workspace:
    env = Workspace.from_env()
    root = args.workspace or os.environ.get(ENV_WORKSPACE) or DEFAULT_WORKSPACE
    return Workspace(root, [*env.allowed_dirs, *args.allow])


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except GeoProductError as exc:
        _print_error(exc, args.json)
        return EXIT_FAILED
    except (AcquisitionError, ArtifactCompatibilityError, OperationRecordError) as exc:
        if args.json:
            _emit({"error": {"code": exc.code, "message": str(exc)}})
        else:
            print(f"{exc.code}: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except (ValueError, OSError) as exc:
        _print_error(GeoProductError(ErrorCode.invalid_input, str(exc)), args.json)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("\nInterrupted. The run was recorded as cancelled; resume it to continue.")
        return EXIT_INTERRUPTED


def _dispatch(args: argparse.Namespace) -> int:
    workspace = make_workspace(args)
    if args.command == "overture-digest":
        from geoproduct.overture_mirror import mirror_digest

        folder = workspace.path("projects", args.project_id)
        if open_project(folder).project_id != args.project_id:
            raise ValueError("Project mismatch")
        digest, _ = mirror_digest(folder, args.release, args.theme)
        return _emit({"mirror_sha256": digest})
    if args.command == "connectors":
        return _emit([item.model_dump(mode="json") for item in available_connectors()])
    if args.command == "acquire":
        folder = workspace.path("projects", args.project_id)
        execution_request = ExecutionRequest.model_validate(
            json.loads(Path(args.request).read_text(encoding="utf-8"))
        )
        usage = UsageRequest.model_validate(json.loads(args.usage))
        execute = execute_source if args.allow_network else execute_offline
        execution_result = execute(folder, execution_request, usage)
        _emit(execution_result.model_dump(mode="json"))
        return EXIT_OK if execution_result.status == "succeeded" else EXIT_FAILED
    if args.command in {"artifact-migrate", "artifact-migration"}:
        folder = workspace.path("projects", args.project_id)
        result = (
            migrate_artifact(folder, args.artifact_id)
            if args.command == "artifact-migrate"
            else read_migration(folder, args.digest)
        )
        return _emit(result.model_dump(mode="json"))
    if args.command in {
        "acquisition-operations",
        "acquisition-operation",
        "acquisition-recover",
        "acquisition-recover-publication",
    }:
        folder = workspace.path("projects", args.project_id)
        if args.command == "acquisition-operations":
            return _emit([item.model_dump(mode="json") for item in list_operations(folder)])
        if args.command == "acquisition-recover-publication":
            return _emit(
                [item.model_dump(mode="json") for item in recover_acquisition_publication(folder)]
            )
        operation = (
            recover_operation if args.command == "acquisition-recover" else inspect_operation
        )(folder, args.operation_id)
        return _emit(operation.model_dump(mode="json"))
    if args.command == "artifact":
        folder = workspace.path("projects", args.project_id)
        artifact = read_artifact(folder, args.artifact_id, require_validated=False)
        artifact_details = artifact.model_dump(mode="json")
        artifact_details["compatibility_status"] = (
            "current" if artifact.schema_version == "geoproduct-artifact/v3" else "legacy_supported"
        )
        artifact_details["migration_status"] = (
            "not_applicable"
            if artifact.schema_version == "geoproduct-artifact/v3"
            else "not_migrated"
        )
        if artifact.schema_version != "geoproduct-artifact/v3":
            artifact_path = project_path(
                folder, "data", "artifacts", f"{artifact.artifact_id}.json"
            )
            digest = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
            target = project_path(folder, "data", "artifact-migrations", f"{digest}.json")
            if target.exists():
                read_migration(folder, digest)
                artifact_details["migration_status"] = "migrated"
        return _emit(artifact_details)
    if args.command == "source":
        registry = SourceRegistry(workspace.path("source-registry"))
        if args.source_command == "register":
            source = parse_source(json.loads(Path(args.record).read_text(encoding="utf-8")))
            registry.register(source)
            return _emit(source.model_dump(mode="json"))
        if args.source_command == "list":
            return _emit([source.model_dump(mode="json") for source in registry.list()])
        if args.source_command in ("snapshots", "snapshot"):
            folder = workspace.path("projects", args.project_id)
            if args.source_command == "snapshot":
                return _emit(
                    read_snapshot(folder, args.source_id, args.digest).model_dump(mode="json")
                )
            registry._path(args.source_id)
            root = project_path(folder, "metadata", "source-snapshots", args.source_id)
            return _emit(
                [
                    read_snapshot(folder, args.source_id, p.stem).model_dump(mode="json")
                    for p in sorted(root.glob("*.json"))
                ]
            )
        if args.source_command == "refresh":
            folder = workspace.path("projects", args.project_id)
            return _emit(snapshot_source(folder, registry, args.source_id).model_dump(mode="json"))
        source = registry.get(args.source_id)
        if args.source_command == "show":
            return _emit(source.model_dump(mode="json"))
        if args.source_command == "validate":
            request = (
                UsageRequest.model_validate(json.loads(args.usage))
                if args.usage
                else UsageRequest()
            )
            decision = check_usage(source, request)
            _emit(decision.model_dump(mode="json"))
            return EXIT_OK if decision.allowed else EXIT_FAILED
        folder = workspace.path("projects", args.project_id)
        snapshot = snapshot_source(folder, registry, source.source_id)
        path = associate_source(folder, source)
        return _emit(
            {
                "source_id": source.source_id,
                "path": str(path),
                "snapshot": snapshot.model_dump(mode="json"),
            }
        )
    if args.command == "project":
        if args.project_command in {"build", "replay"}:
            from geoproduct import builder
            from geoproduct.local_geojson import _reject_nonfinite, _unique_object

            if args.project_command == "replay":
                return _emit(
                    builder.replay(
                        workspace.root, builder.load_json(args.package), args.sha256
                    ).model_dump(mode="json")
                )
            values = (
                json.loads(
                    builder.load_json(args.brief),
                    object_pairs_hook=_unique_object,
                    parse_constant=_reject_nonfinite,
                )
                if args.brief
                else {}
            )
            if not isinstance(values, dict) or "goal" in values:
                raise ValueError("Brief must be an object. Supply goal on the command line.")
            brief = builder.Brief.model_validate(dict(values, goal=args.goal))
            if args.approve is None:
                return _emit(builder.preview(brief).model_dump(mode="json"))
            return _emit(builder.build(workspace.root, brief, args.approve).model_dump(mode="json"))
        if args.project_command == "draft":
            return _emit(ProjectSpec(name=args.name, description=args.description).model_dump())
        if args.project_command == "show":
            folder = workspace.path("projects", args.project_id)
            return _emit(open_project(folder).model_dump(mode="json"))
        project_spec = load_spec(Path(args.spec))
        if args.project_command == "questions":
            return _emit([q.model_dump() for q in questions(project_spec)])
        if args.project_command == "answer":
            return _emit(
                answer(project_spec, args.field, json.loads(args.value)).model_dump(mode="json")
            )
        folder = create_project(workspace.path("projects"), project_spec)
        return _emit({"project_id": project_spec.project_id, "path": str(folder)})
    runner = Runner(workspace, providers=builtin_providers(workspace))
    match args.command:
        case "diff":
            from geoproduct.stages.changes import compare, markdown, saved_snapshot

            current = args.after_stage or args.stage
            report = compare(
                saved_snapshot(runner, args.before, args.stage),
                saved_snapshot(runner, args.after, current),
                baseline=f"{args.before}/{args.stage}",
                current=f"{args.after}/{current}",
            )
            if args.json:
                return _emit(report)
            print(markdown(report), end="")
            return EXIT_OK
        case "stages":
            if args.json:
                return _emit([d.describe() for d in runner.registry])
            for d in runner.registry:
                flow = f"{d.input or '-'} -> {d.output}"
                print(f"{d.name:22} {flow:22} {_first_sentence(d.summary)}")
            return EXIT_OK
        case "stage":
            return _emit(runner.registry.get(args.name).describe())
        case "plan":
            spec = with_params(load_spec_file(args.spec), parse_params(args.param))
            plan = runner.plan(spec)
            if args.json:
                return _emit(plan.describe())
            print(f"Pipeline '{spec.name}' is valid: {len(plan.stages)} stage(s).")
            for planned in plan.stages:
                after = ", ".join(planned.dependencies) or "-"
                print(f"  {planned.id:16} {planned.definition.name:22} after: {after}")
            return EXIT_OK
        case "run":
            spec = with_params(load_spec_file(args.spec), parse_params(args.param))
            record = runner.create(spec)
            if not args.json:
                print(f"Run {record.run_id} started ({spec.name}).", flush=True)
            return _report(runner, runner.execute(record.run_id), args.json)
        case "resume":
            record = runner.resume(args.run_id, params=parse_params(args.param) or None)
            return _report(runner, record, args.json)
        case "status":
            return _report(runner, runner.status(args.run_id), args.json)
        case "cancel":
            record = runner.cancel(args.run_id)
            if args.json:
                return _emit(record.model_dump(mode="json"))
            print(f"Cancellation requested for {record.run_id} (status: {record.status.value}).")
            return EXIT_OK
        case "runs":
            records = [runner.status(run_id) for run_id in runner.store.run_ids()]
            if args.json:
                return _emit([_run_summary(r) for r in records])
            for r in records:
                created = f"{r.created_at:%Y-%m-%d %H:%M}"
                print(f"{r.run_id}  {r.status.value:10} {r.pipeline_name:24} {created}")
            return EXIT_OK
    raise AssertionError(args.command)


def _report(runner: Runner, record: RunRecord, as_json: bool) -> int:
    code = {RunStatus.succeeded: EXIT_OK, RunStatus.cancelled: EXIT_CANCELLED}.get(
        record.status, EXIT_FAILED
    )
    if record.status in (RunStatus.pending, RunStatus.running):
        code = EXIT_OK
    if as_json:
        _emit(record.model_dump(mode="json"))
        return code
    print(f"Run {record.run_id} ({record.pipeline_name}): {record.status.value}")
    for state in record.stages:
        counts = state.counts
        line = f"  {state.stage_id:16} {state.status.value:10}"
        if state.status.value in ("succeeded", "skipped"):
            line += f" in {counts.input:>6}  out {counts.output:>6}"
            if counts.rejected:
                line += f"  rejected {counts.rejected}"
        print(line)
        if state.error is not None:
            print(f"      {state.error.code.value}: {state.error.message}")
            for problem in _listed(state.error.details):
                print(f"        - {problem}")
            if state.error.hint:
                print(f"      hint: {state.error.hint}")
    if record.error is not None and not any(s.error for s in record.stages):
        print(f"  {record.error.code.value}: {record.error.message}")
    print(f"  folder: {runner.store.run_dir(record.run_id)}")
    if record.status in (RunStatus.failed, RunStatus.cancelled):
        print(f"  resume: geoproduct resume {record.run_id}")
    return code


_SENTENCE_END = re.compile(r"(?<!\be\.g)(?<!\bi\.e)\.(\s|$)")


def _first_sentence(text: str) -> str:
    return _SENTENCE_END.split(text, maxsplit=1)[0]


def _listed(details: dict[str, Any]) -> list[str]:
    items = details.get("problems") or details.get("violations") or []
    return [str(item) for item in items] if isinstance(items, list) else []


def _run_summary(record: RunRecord) -> dict[str, Any]:
    return {
        "run_id": record.run_id,
        "pipeline": record.pipeline_name,
        "status": record.status.value,
        "created_at": record.created_at.isoformat(),
    }


def _print_error(exc: GeoProductError, as_json: bool) -> None:
    if as_json:
        _emit({"error": exc.error.model_dump(mode="json", exclude_none=True)})
        return
    error = exc.error
    print(f"error [{error.code.value}]: {error.message}", file=sys.stderr)
    for problem in _listed(error.details):
        print(f"  - {problem}", file=sys.stderr)
    if error.hint:
        print(f"hint: {error.hint}", file=sys.stderr)


def _emit(value: Any) -> int:
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
