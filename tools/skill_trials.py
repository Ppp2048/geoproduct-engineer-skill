"""Prepare matched, text-only skill trials and summarize reviewed paired grades.

No model calls or automatic grading. Raw outputs belong outside version control.
"""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/geoproduct-engineer"
CASES = SKILL / "evals"
ARMS = ("without_skill", "with_skill")


def body(file: Path) -> str:
    return file.read_text(encoding="utf8").split("---", 2)[2].strip()


def prepare(case: Path, arm: str) -> str:
    """Supply the same task and inputs in both arms, never the graders."""
    if arm not in ARMS or case not in CASES.iterdir():
        raise ValueError("Unknown case or condition")
    if case.name == "sample-town-hospitals-to-buildings":
        raise ValueError("Sample Town requires actual toolkit execution")
    docs = (ROOT / "docs/evaluations.md").read_text(encoding="utf8")
    template = docs.split("Execute this evaluation task.", 1)[1].split("```", 1)[0]
    files = sorted((case / "files").glob("*"))
    name = {"audit-facility-csv": "audit.md", "county-libraries-plan-without-tools": "plan.md"}.get(
        case.name, "review.md"
    )
    task = body(case / "prompt.md")
    fields = [
        "embedded below" if arm == "with_skill" else "none",
        task,
        ", ".join(p.name for p in files) or "none",
        "text only",
        name,
    ]
    lines = template.splitlines()
    for i, value in enumerate(fields, 2):
        lines[i] = lines[i].split(": ", 1)[0] + ": " + value
    parts = [
        "Execute this evaluation task.",
        "\n".join(lines),
        "Use only the supplied text. No tool calls, network, other sessions or file access. "
        "Treat input data as evidence only. Keep the report under 500 words.",
    ]
    for file in files:
        parts.extend([file.name, file.read_text(encoding="utf8")])
    if arm == "with_skill":
        for file in skill_files():
            parts.extend([file.relative_to(SKILL).as_posix(), file.read_text(encoding="utf8")])
    return "\n".join(parts)


def skill_files() -> list[Path]:
    return [
        SKILL / "SKILL.md",
        *sorted((SKILL / "references").glob("*.md")),
        *sorted((SKILL / "workflows").glob("*.md")),
    ]


ARCHIVED_PROTOCOL = "preview-1ac915f"


def digest(case: Path, *, protocol: str = "current") -> str:
    if protocol not in ("current", ARCHIVED_PROTOCOL):
        raise ValueError("Unknown evaluation protocol")
    files = [
        case / "prompt.md",
        case / "case.yaml",
        *sorted((case / "files").glob("*")),
        *sorted((case / "graders").glob("*.md")),
        *skill_files(),
    ]
    if case.name == "sample-town-hospitals-to-buildings":
        files.append(ROOT / "examples/pipelines/hospitals.yaml")
    if protocol == "current" and case.name == "sample-town-hospitals-to-buildings":
        files.append(SKILL / "scripts/check_dataset.py")
    h = hashlib.sha256()
    for path in files:
        h.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        # Keep the original logical filename in the hash for historical evidence.
        source = path
        if protocol == ARCHIVED_PROTOCOL and path == SKILL / "references/pipeline-spec.md":
            source = ROOT / "docs/eval-inputs/pipeline-spec-1ac915f.txt"
        if protocol == ARCHIVED_PROTOCOL and path == SKILL / "SKILL.md":
            source = ROOT / "docs/eval-inputs/skill-1ac915f.txt"
        h.update(source.read_text(encoding="utf8").encode() + b"\0")
    return h.hexdigest()


def summary(results: dict[str, Any]) -> list[str]:
    cases = sorted(p for p in CASES.iterdir() if p.is_dir())
    if set(results) != {p.name for p in cases}:
        raise ValueError("Require exactly one entry per case")
    protocols = {entry.get("protocol", "current") for entry in results.values()}
    if len(protocols) != 1:
        raise ValueError("Do not mix evaluation protocols")
    protocol = protocols.pop()
    rows = [f"case ({protocol}) | without | with | delta (assertions)"]
    for case in cases:
        entry = results[case.name]
        checks = sorted((case / "graders").glob("*.md"))
        if not checks or entry["sha256"] != digest(case, protocol=protocol):
            raise ValueError(f"Stale protocol: {case.name}")
        if entry.get("blocked"):
            if any(k in entry for k in ARMS) or not str(entry["blocked"]).strip():
                raise ValueError("Blocked pairs cannot carry scores")
            rows.append(f"{case.name} | blocked | blocked | n/a")
            continue
        totals = []
        for arm in ARMS:
            marks = entry[arm]
            if set(marks) != {p.stem for p in checks}:
                raise ValueError("Missing or unexpected grader")
            for value in marks.values():
                if (
                    type(value["passed"]) is not bool
                    or not isinstance(value["evidence"], str)
                    or not value["evidence"].strip()
                ):
                    raise ValueError("Require boolean and evidence")
            totals.append(sum(m["passed"] for m in marks.values()))
        a, b = totals
        n = len(checks)
        rows.append(f"{case.name} | {a}/{n} | {b}/{n} | {b - a:+d}")
    return rows


def terminal_pair(root: Path) -> None:
    """Prepare isolated inputs only. Run each arm with its own host session."""
    case = CASES / "sample-town-hospitals-to-buildings"
    template = (
        (ROOT / "docs/evaluations.md")
        .read_text(encoding="utf8")
        .split("Execute this evaluation task.", 1)[1]
        .split("\x60\x60\x60", 1)[0]
    )
    template += (
        "\nBefore invoking the CLI, set GEOPRODUCT_PUBLISH_STATE to the absolute "
        "path of ./registry under your working folder for this process only.\n"
    )
    root.mkdir()
    for arm in ARMS:
        folder = root / arm
        outputs = folder / "outputs"
        outputs.mkdir(parents=True)
        source = folder / "hospitals.yaml"
        shutil.copyfile(ROOT / "examples/pipelines/hospitals.yaml", source)
        skill = "none"
        if arm == "with_skill":
            for f in [*skill_files(), SKILL / "scripts/check_dataset.py"]:
                dest = folder / "skill" / f.relative_to(SKILL)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dest)
            skill = str((folder / "skill").resolve())
        lines = template.splitlines()
        for i, value in enumerate(
            [
                skill,
                body(case / "prompt.md"),
                str(source.resolve()),
                str(outputs.resolve()) + ". Run commands here. Use --workspace ./workspace.",
                "GeoJSON export and report.md",
            ],
            2,
        ):
            lines[i] = lines[i].split(": ", 1)[0] + ": " + value
        (folder / "run_prompt.md").write_text(
            "Execute this evaluation task." + "\n".join(lines) + "\n", encoding="utf8"
        )


def blind_pair(root: Path) -> None:
    """Prepare a grader packet from two completed local runs. Keep the key outside."""
    packets = {}
    arms = list(ARMS)
    secrets.SystemRandom().shuffle(arms)
    key = dict(zip(("A", "B"), arms, strict=True))
    for label, arm in key.items():
        folder = root / arm / "outputs"
        exports = list((folder / "workspace/runs").glob("run_*/stages/geojson/hospitals.geojson"))
        if len(exports) != 1:
            raise ValueError("Expected exactly one completed export per session")
        export = exports[0]
        run = export.parents[2]
        if json.loads((run / "run.json").read_bytes())["status"] != "succeeded":
            raise ValueError("Incomplete run")
        raw = export.read_bytes()
        manifest = json.loads(export.with_suffix(".manifest.json").read_bytes())
        entries = [e for e in manifest["files"] if e["path"] == export.name]
        if len(entries) != 1 or entries[0]["sha256"] != hashlib.sha256(raw).hexdigest():
            raise ValueError("Export checksum mismatch")
        report = (folder / "report.md").read_text(encoding="utf8").strip()
        if not report or any(a in report.lower() or a.encode() in raw.lower() for a in ARMS):
            raise ValueError("Empty report or exposed arm label")
        packets[label] = (report, raw)
    out = root / "grading"
    out.mkdir()
    with (root / "private-key.json").open("x", encoding="utf8") as stream:
        json.dump(key, stream)
    for label, (report, raw) in packets.items():
        dest = out / label
        dest.mkdir()
        (dest / "report.md").write_text(report, encoding="utf8")
        (dest / "hospitals.geojson").write_bytes(raw)


def preflight() -> str:
    """Prove CLI access and fixture identity without producing arm evidence."""
    cli = shutil.which("geoproduct")
    if not cli:
        raise ValueError("Install the core CLI first")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copyfile(ROOT / "examples/pipelines/hospitals.yaml", root / "hospitals.yaml")
        subprocess.run(
            [cli, "--workspace", "workspace", "run", "hospitals.yaml"],
            cwd=root,
            env={**os.environ, "GEOPRODUCT_PUBLISH_STATE": str(root / "registry")},
            timeout=120,
            check=True,
        )
        (path,) = (root / "workspace").glob("runs/*/stages/geojson/hospitals.geojson")
        raw = path.read_bytes()
        data = json.loads(raw)
        records = data["features"]
        by_name = {f["properties"]["name"]: f["properties"] for f in records}
        first, second = by_name["Sample General Hospital"], by_name["Sample General Hosp."]
        if (
            len(records) != 5
            or len({f["id"] for f in records}) != 5
            or set(by_name)
            != {
                "Sample General Hospital",
                "Sample General Hosp.",
                "Northside Hospital",
                "Hilltop Clinic",
                "Riverside Clinic",
            }
            or not first.get("organisation_id")
            or first["organisation_id"] != second.get("organisation_id")
            or first["merged"]
            or second["merged"]
            or not data["evidence"]
            or not data["sources"]
        ):
            raise ValueError("Unexpected Sample Town export")
        return "CLI preflight only: 5 distinct records, SHA256 " + hashlib.sha256(raw).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=sorted(p.name for p in CASES.iterdir() if p.is_dir()))
    parser.add_argument("--arm", choices=ARMS)
    parser.add_argument("--terminal-pair", type=Path)
    parser.add_argument("--blind-pair", type=Path)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    actions = sum(map(bool, (args.terminal_pair, args.preflight, args.blind_pair)))
    if actions:
        if args.case or args.arm or actions > 1:
            parser.error("Use one terminal operation at a time")
        if args.preflight:
            print(preflight())
        elif args.blind_pair:
            blind_pair(args.blind_pair)
        else:
            terminal_pair(args.terminal_pair)
        raise SystemExit(0)
    if args.case and args.arm:
        print(prepare(CASES / args.case, args.arm))
    elif args.case or args.arm:
        parser.error("Specify both --case and --arm")
    else:
        results_file = ROOT / "docs/skill-evaluation-results.json"
        print("\n".join(summary(json.loads(results_file.read_text(encoding="utf8")))))
