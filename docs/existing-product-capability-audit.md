# Existing product capability audit — 2026-12-02

## 1. Executive summary

The current product is a pre-release geographic **dataset engineering** toolkit, not yet
the proposed universal-data and map-making platform. Its offline fixture workflows ran
from collection through matching, quality checks, persistence and export. A separate
three-region local GeoJSON pipeline also ran. This is evidence for the tested inputs,
not a production-readiness certification or proof that live provider services work.

Assessment is against `fix/rr04-cross-process-recovery`, HEAD
`db581d0be52790b471894a5e33de78c05b30e3a4`, with the existing untracked RR-04 lock
prototype and tests present. That prototype is not integrated into publishing.

## 2. Existing architecture and packages

- `geoproduct-core`: contracts, providers, in-memory transformations, 18 registered
  pipeline stages, persistence and the `geoproduct` CLI.
- `geoproduct-mcp`: tools, prompts and resources for clients, backed by the core engine;
  local dataset handles are stored in a workspace.
- `skills/geoproduct-engineer`: methodology and workflow instructions for an agent, not
  an autonomous research or rendering service.
- Provider choices implemented in the core include synthetic `fixture`, Nominatim,
  Overpass and local files. The agent, not the server, discovers research sources.

## 3. Verified end-to-end capabilities

**Verified** means the specific offline interface and inputs below ran in this audit.
Artifacts were generated in an isolated temporary workspace and removed after inspection.
Sample Town is synthetic near 0°, 0°; it is not live OpenStreetMap data.

| Input and interface | Expected and observed result | Output and checks |
|---|---|---|
| `uv run geoproduct --workspace <temp>/hospitals run examples/pipelines/hospitals.yaml` | Fixture hospitals/clinics: 5 collected, 60 buildings, 5 matched/scored, 1 quality finding, gate succeeded. | 5-feature GeoJSON, 2 sources, 5 evidence items; geometry valid, coordinate validator passed, record reloads 5/5, manifest count and SHA-256 matched. |
| `uv run geoproduct --workspace <temp>/commercial run examples/pipelines/commercial-buildings.yaml` | Fixture shops/offices/services combine to 5; 60 buildings; matching, measurement, district lookup, quality and exports succeeded; 0 validation findings. | 5 GeoJSON features and 5 CSV rows; 4 sources and 9 evidence items; geometries valid, range checks and 5 record reloads passed, manifest count and hash matched. |
| `uv run geoproduct --workspace <temp>/transport run examples/pipelines/transport.yaml` | Fixture stops, streets, parks and districts produced 5 records; spatial validation reported 2 findings; default gate succeeded. | Quality JSON/Markdown and 5-row CSV produced. |
| `uv run geoproduct --workspace <temp>/csv --allow examples/data run examples/pipelines/csv-enrich.yaml --param file=examples/data/sample-facilities.csv` | 10 rows read, 1 rejected, 9 retained, 8 after resolution; fixture geocoding, matching, spatial enrichment and validation completed; 3 findings. | 8 GeoJSON features and 8 CSV rows; 3 sources, 15 evidence items; geometry validity, coordinate checks, 8 record reloads, manifest count and hash passed. |
| Synthetic WGS84 GeoJSON with London point, Sydney polygon and Tokyo line; CLI `collect.file` → `normalize.records` → `validate.dataset` → both exports | 3 inputs and 3 outputs. Validation reported zero coordinate, CRS or geometry errors and 2 outlier warnings for widely separated features. All 3 retained unresolved status. | Point, Polygon and LineString remained valid and within range; 3 records reloaded, 1 source and 3 evidence entries, manifest count and SHA-256 matched. |
| Transport with `--param max_stop_distance_m=5`, then `resume <run_id> --param max_stop_distance_m=30` | Initial run exited 1 at the quality gate: 80% error share exceeded 25%; CSV remained pending. Resume exited 0, reused 9 preceding stages, then reran validation, report, gate and CSV. | Failure and corrected recovery exercised through the CLI. |

The inspected fixture GeoJSON exports contained no `crs` member, as expected for RFC 7946.
Coordinates were checked recursively and Shapely reported non-null geometries valid. This
does not independently prove every feature attribute or the completeness of real data.

The offline `tests/e2e` and MCP test suites passed **62 tests**. In particular,
`test_research_to_export.py` exercises fixture/mock source research through MCP tool
functions, persistence, GeoJSON and CSV output, provenance/manifest checks and GeoJSON
reload; `test_pipelines.py` exercises background pipeline status, preview and resume;
`test_server.py` checks tool schemas and transport guards in process. These are automated
tests, not a fresh interactive external MCP-client session. Provider HTTP responses there
are controlled fixtures/mocks, not evidence of live-provider availability.

## 4. Partially verified capabilities

| Capability | Evidence and limit |
|---|---|
| **Partially verified:** CSV, JSON and GeoJSON ingestion | CSV and local GeoJSON completed the workflows above. Existing tests cover JSON, malformed geometry and rejection of declared EPSG:3857 GeoJSON, but no separate JSON-file end-to-end run was performed in this audit. |
| **Partially verified:** geographic validation and CRS | Tested WGS84 longitude/latitude values, several geometry types and invalid input regressions. There is no general input reprojection demonstrated; projected data must be transformed before RFC 7946 import. Geometry and CRS diagnostics do not establish authoritative spatial accuracy. |
| **Partially verified:** OSM collection and geocoding | Fixture-provider workflows and mocked Nominatim/Overpass tests exercise adapter-shaped behavior. No live public-service smoke test ran. Fixture data is not an OSM download. |
| **Partially verified:** cleaning, entity resolution, building and spatial processing | The four fixture pipelines exercise these stages, but only their synthetic scenarios and defined matching rules. Real-world completeness, accuracy and all geographic edge cases remain unproven. |
| **Partially verified:** sources, licensing and evidence | Fixture sources, evidence and output manifest were inspected; the end-to-end tests check citation links and licence fields. This does not verify legal rights or automatically discover all restrictions or costs. |
| **Partially verified:** MCP | Offline tool and server tests passed, including a research-to-export scenario; no separate live desktop client or remote deployment was exercised. |
| **Partially verified:** resume and cancellation | Controlled tests and the deliberate gate/resume run pass; arbitrary hard-kill recovery of the new publication transaction is not established. |

## 5. Unsupported or unverified capabilities

- **Unverified:** live Nominatim/Overpass availability and current response envelopes;
  live tests were deliberately not run. No claim is made about public service uptime.
- **Unsupported:** built-in Overture Maps, Natural Earth, national-dataset connectors,
  general third-party provider plugins, arbitrary source discovery or PDF text extraction.
- **Unsupported:** professional cartographic rendering, artistic maps, thematic/heatmap or
  3D rendering as product workflows; the current product exports data, not finished maps.
- **Unsupported:** a complete question-driven project-scaffolding experience. The agent
  skill provides methodology and prompts; it is not a verified end-to-end project wizard.
- **Unverified:** multi-user deployment, authenticated remote MCP access, production
  throughput, broad regional datasets, and live licence/freshness/cost metadata.

## 6. Bugs and operational risks

1. **High — cross-process publication and recovery:** RR-04 remains open. The checked-in
   transaction uses an in-process lock, trusts journal paths during recovery, and has not
   established abrupt-termination recovery. The untracked destination-lock prototype is
   not integrated; do not infer publication safety from its isolated tests.
2. **High — fetch deadline:** RR-03 remains open; the documented audit reports blocking DNS
   and per-read timeouts do not establish a whole-lifecycle deadline. No new fetch test or
   security policy change was made here.
3. **Medium — quality and coverage:** fixture success cannot establish the completeness,
   recency, suitability or licence compliance of actual provider datasets. Live Overpass
   remains unverified in this audit.
4. **Medium — local verification environment:** `uv run python -m mypy` failed before type
   checking with `ImportError: DLL load failed while importing 6ec57f84c680d3a3778b__mypyc:
   An Application Control policy has blocked this file.` This is an environment restriction;
   no policy bypass or project change was attempted. A historical pass is not a current pass.
5. **Medium — deployment and scale:** the documented server is single-user and loopback-only;
   stages hold datasets in memory. Geographic outputs and correctness should be reviewed
   before external reliance.

## 7. Test coverage gaps and regression results

- Full offline suite: `uv run python -m pytest -p no:cacheprovider -q`: **712 passed,
  2 skipped** in 151.13 seconds. Skips: opt-in live-provider tests and Windows symlink
  creation not permitted. The two standalone untracked lock-prototype tests are included;
  they do not test integration with the publishing transaction.
- E2E plus MCP: `uv run python -m pytest -p no:cacheprovider -q tests/e2e
  packages/geoproduct-mcp/tests`: **62 passed** in 98.49 seconds.
- `uv run ruff check .`: passed. Final `uv run ruff format --check .`: passed, 155 files.
  `git diff --check`: passed; it does not examine untracked files.
- `uv run python -m mypy`: **blocked**, with the Application Control error above.
- Remaining gaps: production-like multiple regions and source schemas; live provider
  envelopes and faults; independent-process publication and recovery; external-client MCP
  interoperability; different operating systems; accessibility/cartographic output; and
  repeatable large-data benchmarks. Tests on one Windows environment cannot establish POSIX
  or macOS behavior.

## 8. Performance and scalability observations

No benchmark or load test was performed. Observed suite wall times include Windows startup,
filesystem, and concurrent test execution and are not product performance measurements.
The README states that datasets are held in memory and a stage defaults to at most 100,000
records; these are implementation limits, not a validated capacity or latency target.

## 9. Readiness assessment and roadmap

The offline dataset workflows are useful for development and controlled evaluation.
They are not evidence of a production-ready multi-user service or of the future mapping
platform. Before expansion, resolve or explicitly accept RR-03/RR-04, verify provider
behavior, establish a repeatable clean-environment type-check and test on supported OSes.

Recommended feature sequence after reliability review:

1. **Universal Data Connector:** build on current file/OSM paths; add Overture, Natural
   Earth and national datasets with reproducible ingestion and clear spatial/format limits.
2. **Source and License Registry:** extend source metadata to coverage, freshness,
   attribution, restrictions, costs and reviewable licensing decisions.
3. **Automated Geospatial QA:** deepen current validation with source-specific checks and
   explicit pass/fail policies before downstream mapping.
4. **Normal Map Skill:** render professional roads, buildings, labels, transport,
   facilities and boundaries from validated inputs.
5. **Artistic Map Skill:** add styles such as vintage, minimalist, watercolor and poster,
   with legibility and attribution controls.
6. **Data Visualization Skill:** add thematic, heatmap, population, traffic, land-use and
   3D outputs with appropriate data and uncertainty checks.
7. **MCP integration:** expose the verified end-to-end connector, QA and rendering
   operations to assistants, with stable contracts and explicit permission boundaries.

Across these phases, design a question-driven setup that captures region, purpose,
layers, style, output, data availability, CRS, licensing and other relevant requirements
before generating a project scaffold. None of these proposed additions was implemented here.
