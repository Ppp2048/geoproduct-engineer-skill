# Project platform implementation status

The architecture reference is the research branch at commit
`fef9d8bf77d5ffce7cacd2b7c89f068ace896c33`. Its
[`implementation-roadmap.md`](https://github.com/Ppp2048/geoproduct-engineer-skill/blob/fef9d8bf77d5ffce7cacd2b7c89f068ace896c33/docs/research/implementation-roadmap.md)
and
[`geospatial-ecosystem-research.md`](https://github.com/Ppp2048/geoproduct-engineer-skill/blob/fef9d8bf77d5ffce7cacd2b7c89f068ace896c33/docs/research/geospatial-ecosystem-research.md)
recommend versioned intake, explicit constraints and provenance, followed by sources,
connectors, QA and separate renderers. The research threat model describes fetch boundaries;
this milestone does not change fetch or publication.

| Decision | Milestone | Status and acceptance |
| --- | --- | --- |
| Python orchestration and typed project requirements | Project intake | Implemented: v1 model, stable UUID, validation and deterministic serialization. |
| Ask unresolved questions and separate assumptions | Project intake | Implemented: deterministic questions and validated answers; no LLM dependency. |
| Isolate metadata, data and outputs | Project creation | Implemented: exclusive ID-named folder, validated reopening and no overwrite. |
| Source/licence registry and connectors | Source foundation | Implemented: immutable v1 local source records, conservative usage checks, CLI and project metadata snapshots; connector contracts are declarative only. |
| Provenance-bearing validated data and renderers | Later | Planned; professional, artistic and thematic renderers remain separate. |
| MCP project orchestration | Later | Deferred pending bounded contracts and permissions. |
| Rust | Later | Deferred pending measured performance evidence. |

Intake currently requires explicit answers to the listed project questions before creation;
it does not infer requirements from natural language, validate provider availability or
licence terms, transform CRS, or render maps. Only version 1 is supported; unknown versions
are rejected and there is no historical version to migrate. Creation reserves a new
directory; failures can leave the newly reserved directory for manual inspection.

Registry records describe supplied metadata and are not legal advice. Unknown permissions
never authorize the corresponding use; restrictions and geographic or product limits require
review. `geoproduct source register RECORD.json`, `source list`, `source show ID`, and
`source validate ID --usage JSON` operate on workspace metadata. `source associate PROJECT_ID ID`
copies a validated immutable source snapshot into project metadata. Project specifications may
also list `source_ids`; these references do not automatically create or verify snapshots.
Atomic exclusive installation uses hard links and requires filesystem support; this is not a
power-loss durability guarantee. No live connector is included. The next milestone is a
policy-aware connector integration with validated data and provenance propagation.

Publication tests that intentionally leave corrupt records use test-scoped registries. Ordinary
publication and independent-process tests continue to share the configured registry. Baseline
Windows verification: 824 passed, 5 skipped (one live test and four symlink restrictions);
focused publication/project/recovery tests: 61 passed, 3 skipped. Strict mypy checked 70
source files, Ruff lint and formatting, and `git diff --check` passed.
After the registry changes, the shared-registry full suite passed 830 tests with the same five
skips; focused registry/project/publication/recovery checks passed 67 with three symlink skips.
Strict mypy checked 72 source files; Ruff lint and formatting passed.

## Offline acquisition prototype (partially verified)

The Python APIs `snapshot_source` and `read_snapshot` resolve a source against
the registry and preserve content-addressed snapshot versions. `acquire_offline` evaluates
declared licence policy before invoking a built-in synthetic point fixture; it writes a single
exclusive artifact bundle containing GeoJSON, QA and provenance. `read_artifact` verifies
the checksum, source snapshot and key provenance fields, and repeats QA before returning a
validated artifact. Hashes detect accidental modification, not authenticity. The fixture is
synthetic, not an authoritative dataset. No live provider, renderer or legal interpretation
is included.

This is not the complete acquisition milestone: CLI association now creates a verified
digest-addressed snapshot, while retaining the legacy copy for compatibility. `source snapshots`,
`source snapshot` and `source refresh` list, inspect and refresh versioned snapshots. The legacy
copy is never accepted as a verified snapshot. The source must declare a WGS84 bounding box
containing the project AOI; unknown or incompatible coverage is rejected. Temporal queries are
unsupported and temporal prose requires review. `execute_offline` returns structured error codes.
Cancellation and deadlines are cooperative checks around a bounded in-memory fixture, not
hard limits on blocking filesystem calls. Temporal restrictions, richer coverage and CRS checks,
structured failure persistence, and complete
provenance and lifecycle coverage remain open. Output is limited to WGS84 GeoJSON and the
fixture's point geometry. Artifacts use exclusive hard-link installation and require a local
filesystem supporting it; multi-file atomicity and power-loss durability are not claimed.
Project paths reject traversal and existing symlinks but do not defend against a hostile process
changing directories between checks and use.
The connector requires an explicitly registered `offline-fixture` synthetic source and refuses
temporal conditions rather than guessing their meaning. Offline QA tests use synthetic points
near Delhi, London and Sydney (EPSG:4326); they are not real observations.

CLI example: `geoproduct project draft --name "Facilities" --description "Map clinics"`
prints a JSON draft. Save it to a UTF-8 file, run `geoproduct project questions draft.json`,
then use `geoproduct project answer draft.json FIELD JSON_VALUE` to print each updated draft.
Save the resulting JSON after each answer. Once no questions remain, run
`geoproduct --workspace WORKSPACE project create draft.json` and reopen with
`geoproduct --workspace WORKSPACE project show PROJECT_ID`.
