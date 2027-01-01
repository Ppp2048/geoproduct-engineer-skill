"""Prepare matched, text-only skill trials and summarize reviewed paired grades.

No model calls or automatic grading. Raw outputs belong outside version control.
"""

import argparse
import hashlib
import json
from pathlib import Path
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=sorted(p.name for p in CASES.iterdir() if p.is_dir()))
    parser.add_argument("--arm", choices=ARMS)
    args = parser.parse_args()
    if args.case and args.arm:
        print(prepare(CASES / args.case, args.arm))
    elif args.case or args.arm:
        parser.error("Specify both --case and --arm")
    else:
        results_file = ROOT / "docs/skill-evaluation-results.json"
        print("\n".join(summary(json.loads(results_file.read_text(encoding="utf8")))))
