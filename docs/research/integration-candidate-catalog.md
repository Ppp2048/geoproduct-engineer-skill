# Integration candidate catalog — preliminary, 2026-12-02

**Status: screening only.** Unless specifically cited, version compatibility, issue
history, release cadence, dependency licences, OS/Python matrix and commercial-service
terms remain unverified. OSS licence permission does not license map data or grant an API
quota. Commercial use below concerns the software/data licence wording, not legal advice.
No proposed new integration has been approved or tested in GeoProduct Engineer; the
catalog also identifies existing components such as Shapely.

| Candidate | Verified evidence and licence | Proposed placement, operational risk and minimum tests |
|---|---|---|
| [Overture](https://docs.overturemaps.org/getting-data/overturemaps-py/) | Python/CLI reads cloud GeoParquet, bbox → GeoJSON/GeoParquet. [Attribution](https://docs.overturemaps.org/attribution/) varies by source/theme; transportation is ODbL. Client licence and dependency terms not yet checked. | Optional source adapter; pin release/schema; network, data costs and coverage vary. Fixtures: mixed-source attribution, bbox, malformed rows, errors, → QA/export. |
| [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) | Data is public domain per provider, including commercial use; scale is 1:10m–1:110m, not street-level truth. | Optional offline source adapter; test download checksum, schema/version, coverage and attribution metadata → QA/export. |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) / [Nominatim](https://operations.osmfoundation.org/policies/nominatim/) | OSM data ODbL; public Nominatim requires identifying agent and absolute maximum 1 request/s, among other policies. | Existing providers; preserve source attribution, mock throttling/429 and provider envelopes; no assumption of live-service SLA. |
| [GeoPandas](https://github.com/geopandas/geopandas) | [BSD-3-Clause licence](https://raw.githubusercontent.com/geopandas/geopandas/main/LICENSE.txt), commercially usable subject to notices. | Optional Python adapter; overlaps existing Shapely, pulls native stack. Test CRS metadata, empty/multipart geometries and round-trip to checked records. |
| [GDAL/OGR](https://gdal.org/) / [PROJ](https://proj.org/) | [GDAL licence file](https://raw.githubusercontent.com/OSGeo/gdal/master/LICENSE.TXT) describes MIT-style core plus bundled notices. Specific PROJ version and data licences remain unchecked. | Optional format/reprojection worker or service; native binaries/drivers and grids increase packaging and attack surface. Test axis order, unavailable grids, malformed files, output/lineage. |
| [Shapely](https://shapely.readthedocs.io/) | [BSD-3-Clause](https://raw.githubusercontent.com/shapely/shapely/main/LICENSE.txt); already used by the core; GEOS dependency terms need independent checking. | Retain existing checked boundaries; tests for validity, nested geometry and failure semantics. |
| [Rasterio](https://rasterio.readthedocs.io/) | [BSD-style licence](https://raw.githubusercontent.com/rasterio/rasterio/main/LICENSE.txt); GDAL dependency separately reviewed per build. | Future optional raster worker; test nodata, transforms, tiling, bounds, invalid datasets and deterministic small fixtures. |
| [DuckDB Spatial](https://duckdb.org/docs/stable/core_extensions/spatial/overview) | [DuckDB MIT licence](https://raw.githubusercontent.com/duckdb/duckdb/main/LICENSE); extension/dependency terms need verification. | Optional local columnar engine; extension installation/network and resource usage need control. Test pinned offline extension, GeoParquet CRS, filters and deterministic results. |
| [MapLibre GL JS](https://maplibre.org/projects/gl-js/) | [BSD-3-Clause](https://raw.githubusercontent.com/maplibre/maplibre-gl-js/main/LICENSE.txt); map styles, fonts and tiles have separate terms and costs. | Separate browser renderer; pin style/data/fonts; test visual snapshots, attribution, offline behavior and failure states. |
| [PMTiles](https://github.com/protomaps/PMTiles) | [Licence](https://raw.githubusercontent.com/protomaps/PMTiles/main/LICENSE): reference implementations BSD-3; specification public domain/CC0; sample data separate. | Optional tile packaging; HTTP range/CORS and archive integrity tests; compare metadata and rendering with fixtures. |
| [STAC](https://stacspec.org/en/about/stac-spec/) / [GeoParquet](https://geoparquet.org/) | Discovery/catalog and columnar geospatial specifications, not data sources or licences. Individual services/assets impose terms. | Versioned interchange adapters; test schema, CRS, pagination, links and offline fixtures. |
| [GeoLibre](https://github.com/opengeos/GeoLibre) | MIT project; see [third-party terms](https://geolibre.app/third-party-licenses/); pinned skill documentation describes MCP/Python project authoring and warns about viewer-origin data exposure and nonportable local sources. Claims are not source-verified or tested. | Evaluate external optional authoring rather than embedding the entire GIS. Test versioned project/attribution, offline output, data disclosure, process isolation and schema mismatch. |
| [gdal3.js](https://github.com/bugra9/gdal3.js) | GeoLibre's pinned third-party document identifies LGPL 2.1+ for the loader and says WASM/data are fetched from jsDelivr for GeoTIFF/COG export. [Upstream licence](https://github.com/bugra9/gdal3.js/blob/master/LICENSE); precise packaged version and transitive terms unverified. | Optional browser conversion candidate only; test offline failure, pinned assets, CRS conversion and redistribution obligations before choosing. |

**Deferred, not rejected:** PostGIS, H3/S2, Tippecanoe, QGIS, satellite/elevation sources
and third-party MCP servers need independent licensing, maintenance and workload review.
Reject a mandatory all-in-one GIS dependency for now: it duplicates existing processing and
adds operational surface before requirements are known. This is an architectural decision,
not a claim that any specific project is unsuitable.

## TerraLab and SparkGeo: partial continuation, 2026-12-03

Historical checkpoint: the incomplete review statements and candidate observations in
this section describe 2026-12-03. The 2026-12-04 file ledger and later candidate review
below supersede them; no candidate is approved.

TerraLab revision: [`fa3d4f7a7dfd02f7b0324ddd6098811ccafff408`](https://github.com/TerraLabAI/geoai-skills/tree/fa3d4f7a7dfd02f7b0324ddd6098811ccafff408).
Fully read: `skills/gis-data/SKILL.md` (blob `e4054ec390fd007e043872a72057bb213ba2ca57`),
`skills/crs-and-measurements/SKILL.md` (blob `86315bf6d67dd198a9b88c9437966c108777abbd`),
and the following GIS data files:

| Path under `skills/gis-data/` | Blob ID | Review relevance |
| --- | --- | --- |
| `references/crs.md` | `04d57265b0b5f89f3da46990253170edb9b24593` | CRS and measurement guidance. |
| `references/formats.md` | `2807e03cca9a5901131523a66970537c41535002` | Format-selection guidance. |
| `references/attribution.md` | `a9a05606f8c4642965a8754a696a92920f8fc4af` | Source attribution; verify current primary terms independently. |
| `references/national-crs.md` | `d79336fd3e168fafe4f04652678925c14865bb4e` | National CRS guidance; jurisdiction and version require verification. |
| `scripts/attribution.py` | `9892d8f7a0172829916be2c54c5a9551049fda74` | Static lookup, not a live terms registry. |
| `scripts/check_measurement_crs.py` | `3ce9f0c00020f8ee761082f65f672b8ba935ae74` | Useful screening idea; projected status alone does not guarantee measurement suitability. |
| `scripts/utm_epsg.py` | `f9b80066915e399b83c9a8ad8b46d59b633741e7` | UTM suggestion requires area, polar and special-zone checks. |
| `evals/evals.json` | `77a1f179a028b2cafa36b30e17c178f2d27512fd` | Acquisition, attribution, format and CRS evaluation examples. |

The CRS pointer refers to GIS data and spatial analysis; linked spatial-analysis material
has not yet been reviewed. The other substantive skill directories are `spatial-analysis`,
`qgis`, `cartography`, `remote-sensing`, `object-detection` and `spatial-sql`; the remaining
pointer directories are `geoprocessing-checklist`, `imagery-for-object-detection`,
`map-export-qa`, `open-imagery-finder`, `open-map-data`, `pyqgis-qgis4` and
`sentinel2-indices`. Their full content, references, scripts and evaluations remain to be
reviewed. Do not infer third-party or data licensing from the skills repository.

SparkGeo registry revision: [`5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4`](https://github.com/sparkgeo/geo-mcp-servers/tree/5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4);
`servers.yaml` blob `da357f023b11edc5c1d11faeb5fec871dd19edb0`. A lexical scan found
125 entries; category and access-label totals are recorded in the main report. A proper
YAML/schema validation and reconciliation with README, analysis and health data remain.

| Lead | Independently observed | Missing before shortlist approval |
| --- | --- | --- |
| [GDAL MCP](https://github.com/JordanGunn/gdal-mcp) | Repository page describes a Python geospatial MCP server and displays MIT for that repository. | Pin commit, inspect license text, implementation and tools; verify Python/OS, native dependencies, releases, transport, filesystem/network permissions and offline tests. |
| [OpenStreetMap MCP](https://github.com/cyanheads/openstreetmap-mcp-server) | Repository page describes geocoding and Overpass with stdio or streamable HTTP and displays Apache-2.0 for that repository. | Pin commit, inspect license text and implementation; verify runtime, auth, Nominatim/Overpass service policies, privacy, releases and tests. |
| [Overture MCP](https://github.com/srivinod1/overture-mcp-server) | Registry lead only. | Independently inspect repository, licence, implementation and data/service terms. |
| [Planetary Computer MCP](https://github.com/isaaccorley/planetary-computer-mcp) | Registry lead only. | Independently inspect repository, licence, implementation and STAC/service terms. |
| [PostGIS MCP](https://github.com/receptopalak/postgis-mcp) | Registry lead only. | Independently inspect repository, licence, database privileges and deployment. |
| [Terra Lab hosted MCP](https://terra-lab.ai/mcp) | Registry lead only; hosted/commercial classification is a registry claim. | Independently verify service terms, pricing, authentication, privacy and operations. |

The two landing-page observations are preliminary, not full candidate assessments. A
registry's licence does not license listed servers, their transitive dependencies, their
data, or remote services. No integration or commercial-use conclusion is established.

## TerraLab spatial-SQL and pointer continuation — 2026-12-03

Historical checkpoint: later in-tree reading is recorded in the 2026-12-04 ledger. Script
execution, independent dependency, runtime and licensing checks remain incomplete.

The pinned tree has 15 skill directories: seven substantive skills and eight legacy
pointers. The following complete instructions were inspected in this continuation; only
`spatial-sql` has had every file in its own directory read in this batch. The GIS-data
and CRS pointer evidence from the preceding batch remains above. The other substantive
skills' supporting files remain unreviewed; their instructions are not claimed fully read
because the retrieved batch was truncated.

| Skill | `SKILL.md` blob | Status and remaining work |
| --- | --- | --- |
| `spatial-sql` | `5a0f1b14d0d8b637f3370a4c3a69b14c2d9839c1` | Complete directory read: three references and evaluation file below. Examples are documentation, not independently executed. |
| `geoprocessing-checklist` | `7c1b681424151faee2f4e16dc3f9175723f0fc5d` | Pointer read; `scripts/layer_report.py` blob `2a61642b6b5060cb2e9f4bf8ee95f354f67e0f59` remains unreviewed. |
| `imagery-for-object-detection` | `830d6438088be9a6112b43632fd64993a185d387` | Pointer read; target skill and supporting material remain incomplete. |
| `map-export-qa` | `e0edb3438a40065705d251c803f3afe20bb85451` | Pointer read; target cartography review remains incomplete. |
| `open-imagery-finder` | `a76c0a09f6328f0868bc67e05100ecb9b5be03ca` | Pointer read; remote-sensing target remains incomplete. |
| `open-map-data` | `f2b5184670bd0a8a5c8aaf9a0ab5de148a4a18f2` | Pointer read; distinct `references/attribution.md` blob `16ee0f132c079d61c5c7c68c3ced66d79ee25df1` and `scripts/attribution.py` blob `f59040c0fb7b9ca47145e396aadc9b4b3fb2ff10` remain unreviewed. |
| `pyqgis-qgis4` | `11b6bbfec1bc6571a1b81eb402ad11e5644e722d` | Pointer read; QGIS target review remains incomplete. |
| `sentinel2-indices` | `3f87ed249c376d74f78900f442319f77b387703a` | Pointer read; scripts `indices.py` blob `34c1d26c7f67c19467671b071a97abeb81449a02` and `s2_offset_check.py` blob `33f7c28dda2347d95f54dd856ea2f55efa4a2b50` remain unreviewed. |

The CRS pointer's local script/reference blobs match those previously read under GIS-data,
but its spatial-analysis target is not fully reviewed. GIS-data's own directory was read in
the earlier batch; external dependencies and linked resources are not exhaustively reviewed.
All pointers identify themselves as legacy entry points; do not execute their installation
commands as part of research.

Spatial SQL supporting files fully read at the pinned revision:

| Path under `skills/spatial-sql/` | Blob ID | Evidence |
| --- | --- | --- |
| `references/duckdb.md` | `14009ba77e54e3f5122c09a6c243ed2cac72740d` | Axis order, GeoParquet, spatial extension and Overture examples; authors report local DuckDB 1.5.5 tests but not a rerun of the remote Overture query. |
| `references/loading.md` | `4012d053df013778ab18c2acdc8e8deb396d360a` | PostGIS loading examples including transformations, `-makevalid`, credentials and post-load counts. |
| `references/postgis-recipes.md` | `aa0a49a8f22ca0afabecc74136a5a31423b66ac6` | Clustering, dissolve, clipping, geography buffers and line lengths. |
| `evals/evals.json` | `93e18fef4a04658525a8640898b9e4663a04cdc2` | Five cases test distance units, zero-count joins, axis order, query performance and loading. |

The skill recommends inspecting SRID, counts and indexes, explicitly selecting boundary
predicates, checking unmatched rows, and comparing measurements. Its in-place repair SQL,
polygon-only collection extraction, and `ogr2ogr -makevalid` example can alter or discard
geometry and must not be adopted as an implicit repair policy. Its bounding-box example
filters minima within the AOI and can exclude geometries crossing into it from outside;
an adapter should test overlap predicates, including enclosing and edge-touching features.
Neither examples nor evaluations have been run against DuckDB or PostGIS in this review.

Dependency evidence is distinct from the skills repository: [DuckDB's 1.5 release notes](https://duckdb.org/2026/03/09/announcing-duckdb-150)
discuss explicitly configuring axis order, and [DuckDB's spatial reference](https://duckdb.org/docs/stable/extensions/spatial/functions)
describes transform axis options. The [DuckDB releases page](https://github.com/duckdb/duckdb/releases)
shows a 2.0.1 release dated 2026-11-20; do not assume 1.5.5 behavior is unchanged in 2.x.
The catalog's earlier DuckDB MIT finding concerns DuckDB itself, not every extension and
dependency. [PostGIS's own FAQ](https://postgis.net/documentation/faq/gpl-license/)
identifies its GPL licence; precise obligations and the terms of PostgreSQL, GDAL, services,
and linked libraries require separate review for any distribution. No adoption is approved.

## TerraLab in-tree file ledger — 2026-12-04

This supersedes earlier status statements. At revision [`fa3d4f7a7dfd02f7b0324ddd6098811ccafff408`](https://github.com/TerraLabAI/geoai-skills/tree/fa3d4f7a7dfd02f7b0324ddd6098811ccafff408)
all 67 paths in 15 skill directories have been read, including duplicate blobs. None of
the examples or evaluation cases was executed. This records in-tree reading only; linked
services, dependencies, licenses, versions and actual runtime behavior remain incompletely
verified. There are seven substantive and eight legacy pointer directories.

| Pinned path | Git blob ID | Reading | Subject |
| --- | --- | --- | --- |
| `skills/cartography/SKILL.md` | `3e13f4f79d7d94554ecdbd74b72a2d2e468d88ed` | Read | Workflow instructions |
| `skills/cartography/evals/evals.json` | `0136668d736183c370fe796c6771c9a626f1c11d` | Read | Evaluation prompts |
| `skills/cartography/references/print-layout.md` | `10158da312b62f207a77dd009ffeaf2033c6c028` | Read | Reference: print-layout |
| `skills/cartography/references/recipes.md` | `5422e733c1b827be5b49895d06728125e5f3cf76` | Read | Reference: recipes |
| `skills/cartography/references/symbology-pyqgis.md` | `03c22ef360a3031c0e887324fb065899c92759aa` | Read | Reference: symbology-pyqgis |
| `skills/cartography/references/web-maps.md` | `dfcf49cbfa4000e4fad74e9405533b23ce23c5ae` | Read | Reference: web-maps |
| `skills/cartography/scripts/choropleth_layout.py` | `125ebc31483acb355a67f9968a3a70bd0bc9452b` | Read | Helper script |
| `skills/crs-and-measurements/SKILL.md` | `86315bf6d67dd198a9b88c9437966c108777abbd` | Read | Workflow instructions |
| `skills/crs-and-measurements/references/national-crs.md` | `d79336fd3e168fafe4f04652678925c14865bb4e` | Read | Reference: national-crs |
| `skills/crs-and-measurements/scripts/check_measurement_crs.py` | `3ce9f0c00020f8ee761082f65f672b8ba935ae74` | Read | Helper script |
| `skills/crs-and-measurements/scripts/utm_epsg.py` | `f9b80066915e399b83c9a8ad8b46d59b633741e7` | Read | Helper script |
| `skills/geoprocessing-checklist/SKILL.md` | `7c1b681424151faee2f4e16dc3f9175723f0fc5d` | Read | Workflow instructions |
| `skills/geoprocessing-checklist/scripts/layer_report.py` | `2a61642b6b5060cb2e9f4bf8ee95f354f67e0f59` | Read | Helper script |
| `skills/gis-data/SKILL.md` | `e4054ec390fd007e043872a72057bb213ba2ca57` | Read | Workflow instructions |
| `skills/gis-data/evals/evals.json` | `77a1f179a028b2cafa36b30e17c178f2d27512fd` | Read | Evaluation prompts |
| `skills/gis-data/references/attribution.md` | `a9a05606f8c4642965a8754a696a92920f8fc4af` | Read | Reference: attribution |
| `skills/gis-data/references/crs.md` | `04d57265b0b5f89f3da46990253170edb9b24593` | Read | Reference: crs |
| `skills/gis-data/references/formats.md` | `2807e03cca9a5901131523a66970537c41535002` | Read | Reference: formats |
| `skills/gis-data/references/national-crs.md` | `d79336fd3e168fafe4f04652678925c14865bb4e` | Read | Reference: national-crs |
| `skills/gis-data/scripts/attribution.py` | `9892d8f7a0172829916be2c54c5a9551049fda74` | Read | Helper script |
| `skills/gis-data/scripts/check_measurement_crs.py` | `3ce9f0c00020f8ee761082f65f672b8ba935ae74` | Read | Helper script |
| `skills/gis-data/scripts/utm_epsg.py` | `f9b80066915e399b83c9a8ad8b46d59b633741e7` | Read | Helper script |
| `skills/imagery-for-object-detection/SKILL.md` | `830d6438088be9a6112b43632fd64993a185d387` | Read | Workflow instructions |
| `skills/map-export-qa/SKILL.md` | `e0edb3438a40065705d251c803f3afe20bb85451` | Read | Workflow instructions |
| `skills/object-detection/SKILL.md` | `aa1a5670939d35f5cfa0bea05a7cc17b93d72261` | Read | Workflow instructions |
| `skills/object-detection/evals/evals.json` | `a14c984e3dad0f179c12da0bd5425ebbac133b5b` | Read | Evaluation prompts |
| `skills/object-detection/references/cleaning-validation.md` | `2889e2b93eca1686aad7f371d5de87b56cd8fec4` | Read | Reference: cleaning-validation |
| `skills/object-detection/references/models.md` | `2ec01ff70f4555cd62093725730d26ccda6a404d` | Read | Reference: models |
| `skills/object-detection/scripts/clean_detections.py` | `1773a24b1d6622234839c6229c63d437380e5937` | Read | Helper script |
| `skills/object-detection/scripts/score_detections.py` | `28ff933fbdb492e2fbae9870ac00a0735b1b42a5` | Read | Helper script |
| `skills/open-imagery-finder/SKILL.md` | `a76c0a09f6328f0868bc67e05100ecb9b5be03ca` | Read | Workflow instructions |
| `skills/open-map-data/SKILL.md` | `f2b5184670bd0a8a5c8aaf9a0ab5de148a4a18f2` | Read | Workflow instructions |
| `skills/open-map-data/references/attribution.md` | `16ee0f132c079d61c5c7c68c3ced66d79ee25df1` | Read | Reference: attribution |
| `skills/open-map-data/scripts/attribution.py` | `f59040c0fb7b9ca47145e396aadc9b4b3fb2ff10` | Read | Helper script |
| `skills/pyqgis-qgis4/SKILL.md` | `11b6bbfec1bc6571a1b81eb402ad11e5644e722d` | Read | Workflow instructions |
| `skills/qgis/SKILL.md` | `0fce9426d60a0690ea3e33aa29412cefd3008d6b` | Read | Workflow instructions |
| `skills/qgis/evals/evals.json` | `3373b8df8d27f562de1d4456d5171a2dfcbcdb2e` | Read | Evaluation prompts |
| `skills/qgis/references/geoprocessing.md` | `56730ee156dee8d9327e6cd8b4b7cd28df325756` | Read | Reference: geoprocessing |
| `skills/qgis/references/pyqgis.md` | `cbbd2cdbb405c16ba83b49762b003696661f6818` | Read | Reference: pyqgis |
| `skills/qgis/references/troubleshooting.md` | `59954fddbf52c85b2fd959fd9725d22e6aa67560` | Read | Reference: troubleshooting |
| `skills/qgis/scripts/layer_report.py` | `2a61642b6b5060cb2e9f4bf8ee95f354f67e0f59` | Read | Helper script |
| `skills/remote-sensing/SKILL.md` | `a2d1c7036f6335f55bb2aa85f9234fcba343b7fc` | Read | Workflow instructions |
| `skills/remote-sensing/evals/evals.json` | `5e242fc5d95b45cffc87f5d7f93b91e9f80b8a47` | Read | Evaluation prompts |
| `skills/remote-sensing/references/change-and-sar.md` | `40440f60d44ed2a167e955a112b1a47623d8101f` | Read | Reference: change-and-sar |
| `skills/remote-sensing/references/classification.md` | `b8a6679b0453caab58332bffbd8c13a1b7849188` | Read | Reference: classification |
| `skills/remote-sensing/references/earth-engine.md` | `91f3106912c889fd798587d27bfd5be737232ad3` | Read | Reference: earth-engine |
| `skills/remote-sensing/references/imagery-sources.md` | `eaf35efad48e7ea01ced020f9ad6e54b70170906` | Read | Reference: imagery-sources |
| `skills/remote-sensing/references/optical-reflectance.md` | `8a3eb9b02304801ffba3d4a3ade5d848a2f86156` | Read | Reference: optical-reflectance |
| `skills/remote-sensing/scripts/accuracy.py` | `3918c9a53be31977a037f56f3e806eab605733ae` | Read | Helper script |
| `skills/remote-sensing/scripts/indices.py` | `34c1d26c7f67c19467671b071a97abeb81449a02` | Read | Helper script |
| `skills/remote-sensing/scripts/s2_offset_check.py` | `33f7c28dda2347d95f54dd856ea2f55efa4a2b50` | Read | Helper script |
| `skills/sentinel2-indices/SKILL.md` | `3f87ed249c376d74f78900f442319f77b387703a` | Read | Workflow instructions |
| `skills/sentinel2-indices/scripts/indices.py` | `34c1d26c7f67c19467671b071a97abeb81449a02` | Read | Helper script |
| `skills/sentinel2-indices/scripts/s2_offset_check.py` | `33f7c28dda2347d95f54dd856ea2f55efa4a2b50` | Read | Helper script |
| `skills/spatial-analysis/SKILL.md` | `33a451951e0add711578863cc7432d0369823089` | Read | Workflow instructions |
| `skills/spatial-analysis/evals/evals.json` | `ff0efc8251ffab25a6a644cc3c27995fb885e803` | Read | Evaluation prompts |
| `skills/spatial-analysis/references/recipes.md` | `2b870746b769667c84c488eb751520dd62c0cfdb` | Read | Reference: recipes |
| `skills/spatial-analysis/references/statistics-and-networks.md` | `fec55ad720a86a28d8dd327d61eed38747a27b61` | Read | Reference: statistics-and-networks |
| `skills/spatial-analysis/references/terrain-hydrology.md` | `fd85dbea8cd05ae3fff00d38b0c83f4f7d4cd478` | Read | Reference: terrain-hydrology |
| `skills/spatial-analysis/scripts/check_measurement_crs.py` | `3ce9f0c00020f8ee761082f65f672b8ba935ae74` | Read | Helper script |
| `skills/spatial-analysis/scripts/layer_report.py` | `2a61642b6b5060cb2e9f4bf8ee95f354f67e0f59` | Read | Helper script |
| `skills/spatial-analysis/scripts/utm_epsg.py` | `f9b80066915e399b83c9a8ad8b46d59b633741e7` | Read | Helper script |
| `skills/spatial-sql/SKILL.md` | `5a0f1b14d0d8b637f3370a4c3a69b14c2d9839c1` | Read | Workflow instructions |
| `skills/spatial-sql/evals/evals.json` | `93e18fef4a04658525a8640898b9e4663a04cdc2` | Read | Evaluation prompts |
| `skills/spatial-sql/references/duckdb.md` | `14009ba77e54e3f5122c09a6c243ed2cac72740d` | Read | Reference: duckdb |
| `skills/spatial-sql/references/loading.md` | `4012d053df013778ab18c2acdc8e8deb396d360a` | Read | Reference: loading |
| `skills/spatial-sql/references/postgis-recipes.md` | `aa0a49a8f22ca0afabecc74136a5a31423b66ac6` | Read | Reference: postgis-recipes |

The five substantive continuation skills document:

* Spatial analysis: predicate-aware joins, suitability, raster alignment, terrain,
  hydrology and network accessibility, with five evaluation prompts. Reprojection,
  DEM conditioning, feature filtering and geometry repair change data and require explicit
  provenance. Flood screening is not a validated hazard model.
* QGIS: GUI and headless Processing, PyQGIS, packaging and Qt migration; five evaluations.
  The shared layer-report script labels values as metres even for projected CRSs in other
  units or unknown CRSs; midpoint UTM selection may not suit the full extent. These are
  code-review observations, not executed tests.
* Cartography: classification, labels, print and web layouts, with five evaluations.
  The helper allows empty credits, uses the input CRS, and prints export errors without
  explicitly returning failure. CDN examples depend on the network; popup values require
  safe handling. No renderer or example was run.
* Remote sensing: STAC, masks, scale, indices, composites, SAR and classification, with
  five evaluations. The indices script reads unmasked bands and checks grid dimensions and
  transform but not CRS; nodata and differing CRSs can contaminate output. NBR uses B08 in
  the script and B8A in another recipe: band choice and resampling require explicit policy.
  The offset helper fetches caller-supplied URLs; protect any network boundary. The accuracy
  helper checks matrix dimensions but does not compare row and column labels.
* Object detection: resolution and held-out scoring, with five evaluations. The cleaner
  repairs, explodes, filters and suppresses geometry and can replace outlines with
  rectangles. The scorer includes objects intersecting the labelled boundary and greedily
  matches IoU; evaluation policy must state these choices. Model weights and imagery have
  separate licences.

The old open-map-data reference and script are distinct snapshots; source and licence
claims must be verified per release. The Sentinel pointer scripts share the reviewed remote
sensing blobs. The seven pointer instructions were previously read; their targets and
supporting files have now been read in-tree. External links remain separately unverified.

Primary evidence: [QGIS describes its GPL licence](https://qgis.org/license/), separately
from the skill repository. [USGS confirms the Landsat Collection 2 surface-reflectance
scale and offset](https://www.usgs.gov/faqs/how-do-i-use-a-scale-factor-landsat-level-2-science-products?qt-news_science_products=0)
but lists valid DN 7273–43636, differing from the range in the skill's optical reference;
verify the specific product before use. [Earth Engine access](https://developers.google.com/earth-engine/guides/access)
requires a registered Cloud project and permissions; [commercial use requires a paid plan](https://developers.google.com/earth-engine/guides/transition_to_commercial).
Exact candidate versions, runtime compatibility, model weights, transitive licences, current
data and service terms, rates, authentication and costs remain unverified. No integration
or commercial-use conclusion is approved.

## SparkGeo candidate review — 2026-12-04

Source: SparkGeo registry revision [`5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4`](https://github.com/sparkgeo/geo-mcp-servers/tree/5cdbd527fdfac1fc9636d16b3c4bd79d95d0cdb4).
The following is a partial candidate assessment, not an audit or approval. GitHub metadata
and pinned READMEs were inspected for all five repositories, with selected source files
inspected where noted; no server or candidate tests were run. Last-push timestamps are
repository metadata, not independent proof of release quality. Repository licences do not
cover dependencies, datasets, services or model weights.

| Candidate and inspected revision | Evidence and recommendation | Gaps and acceptance tests |
| --- | --- | --- |
| [GDAL MCP](https://github.com/JordanGunn/gdal-mcp/tree/418f401c7987e388eaaee6ad13289798a1ff69b6) `418f401c7987e388eaaee6ad13289798a1ff69b6` | GitHub labels repository MIT; pushed 2026-05-25. README states Python 3.11+, stdio and raster/vector conversion, reprojection, clip and buffer. Source review identified a permissive default filesystem scope. **Retain as research lead** for an optional isolated format adapter. | Review the pinned licence text noted below, full source, native/transitive terms, runtime on Windows, path confinement, output size, timeouts and sandboxing. Require deny-by-default filesystem policy, offline conversion and CRS/geometry/provenance round trips. |
| [OSM MCP](https://github.com/cyanheads/openstreetmap-mcp-server/tree/fcb92f5470ea33b12fd7363e13404c5238bd0fee) `fcb92f5470ea33b12fd7363e13404c5238bd0fee` | GitHub labels repository Apache-2.0; pushed 2026-11-23. README describes six geocoding/Overpass tools, stdio/HTTP, hosted endpoint, optional auth, upstream throttling and response caps. Existing product already has Nominatim/Overpass providers. **Defer**: overlapping functionality, possible external integration only with a demonstrated gap. | Independently test actual controls, concurrency across processes, redirects, raw queries, provider limits, attribution, ODbL, authentication and retention. Public [Nominatim policy](https://operations.osmfoundation.org/policies/nominatim/) includes an application-wide 1 request/s limit, identification and restrictions on generic LLM/no-code offerings; throttling alone is not compliance. |
| [Overture MCP](https://github.com/srivinod1/overture-mcp-server/tree/07bf66fdaba5c8567c0a3655787852b73dfef5df) `07bf66fdaba5c8567c0a3655787852b73dfef5df` | GitHub labels repository MIT; pushed 2026-03-12. README describes Python 3.10+, 13 analytics tools, DuckDB/S3, stdio and HTTP/SSE; it supports local fixture overrides. Source review raised an authentication failure-handling concern; runtime exposure has not been established. **Research lead**, not an approved connector. | Test fail-closed authentication, bounded requests, concurrency, output contracts and offline fixtures. Pin actual release/schema and [per-source attribution](https://docs.overturemaps.org/attribution/); inspect data completeness and costs. |
| [Planetary Computer MCP](https://github.com/isaaccorley/planetary-computer-mcp/tree/7f729e1edfd1c43e3672cf16845261d6edee2817) `7f729e1edfd1c43e3672cf16845261d6edee2817` | GitHub labels repository Apache-2.0; pushed 2026-04-16. README describes imagery and geometry downloads; [server source](https://github.com/isaaccorley/planetary-computer-mcp/blob/7f729e1edfd1c43e3672cf16845261d6edee2817/src/planetary_computer_mcp/server.py) exposes caller-selected output directory and reports exceptions as text. **Research lead** for an optional imagery adapter. | Review output path enforcement, quotas, size and cancellation, per-collection terms, Planetary Computer and Nominatim policies, raster CRS/nodata, logs and privacy. Offline STAC and signed-URL expiry fixtures needed. |
| [PostGIS MCP](https://github.com/receptopalak/postgis-mcp/tree/f8c00f2092be72245004b47a709c01030d845efa) `f8c00f2092be72245004b47a709c01030d845efa` | Pushed 2026-04-21; README and package.json declare ISC, but GitHub reports no detected licence and the pinned tree has no LICENSE file. README describes TypeScript/Node and credentials in environment variables. **Do not adopt pending licence clarification**, least-privilege and query review. | Verify actual grant with maintainer, query/write privileges, TLS, secret storage, multi-connection isolation and tests. PostGIS and PostgreSQL licences are separate. |
| [TerraLab hosted MCP](https://terra-lab.ai/mcp) | Vendor page describes hosted HTTP MCP, sign-in and GIS files with source/licence; SparkGeo labels the service commercial. No server implementation revision or operational test was available. **Potential future service**, subject to further review. | Obtain current written pricing, quotas, data retention, ownership, privacy, OAuth scopes, subprocessors, service terms and export guarantees; test failure, validation, provenance and consent. |

Inspecting selected files does not verify all listed features, security controls or licences.
For every candidate, external outputs must pass GeoProduct validation, provenance,
attribution and coordinated publishing checks. Credentials and requests must have explicit
permissions; bound file paths, network destinations, processing resources and timeouts.

## Selective implementation and licence follow-up — 2026-12-05

Pinned [GDAL MCP licence](https://github.com/JordanGunn/gdal-mcp/blob/418f401c7987e388eaaee6ad13289798a1ff69b6/LICENSE)
and [Overture MCP licence](https://github.com/srivinod1/overture-mcp-server/blob/07bf66fdaba5c8567c0a3655787852b73dfef5df/LICENSE)
are MIT; [Planetary Computer MCP licence](https://github.com/isaaccorley/planetary-computer-mcp/blob/7f729e1edfd1c43e3672cf16845261d6edee2817/LICENSE)
is Apache-2.0. These cover the respective repositories, not their dependencies or data.
[GDAL explains](https://gdal.org/en/stable/development/building_from_source.html) that
drivers can depend on libraries with different terms; review the actual binary build.
[DuckDB Spatial's v1.5 source licence](https://github.com/duckdb/duckdb-spatial/blob/v1.5-variegata/LICENSE)
is MIT; bundled libraries and a selected binary still need separate review.

Overture's pinned server implementation raises a question about authentication failure
handling that warrants fail-closed testing; actual HTTP exposure was not tested and an
exploitable vulnerability has not been established. Its direct mode registers operations;
progressive mode registers discovery and execution tools. The Planetary Computer server
accepts an output directory; its vector code references remote STAC and a CartoDB basemap.
Network, path constraints and incomplete geographic coverage require focused tests.
GDAL MCP's default filesystem scope warrants review. These source observations
do not establish complete exploitability, safety or a runnable integration.

The SparkGeo generator was inspected but generated README freshness was not independently
run or verified. The pinned health snapshot omits one current registry entry. PostGIS
licence-file discrepancy, detailed service terms, dependency inventories, and all candidate
runtime and security tests remain open.

## Rust library screening — 2026-12-05

Version snapshots below come from the linked primary project/crate documentation and are
research leads, not selected dependencies. Their transitive licences, MSRV, security
maintenance and actual Windows/Python 3.14 wheel matrix require verification for a
specific pinned build. No crates were installed or executed.

| Candidate | Evidence and possible use | Constraint |
| --- | --- | --- |
| [geo 0.34.0](https://docs.rs/crate/geo/0.34.0) | Geometry primitives and algorithms; MIT OR Apache-2.0. | Compare topology and geodesic semantics to GEOS; operation coverage and platform builds need testing. |
| [rstar 0.14.0](https://docs.rs/crate/rstar/0.14.0) | R*-tree spatial indexing; MIT OR Apache-2.0. | Existing STRtree is native; prove candidate filtering and performance parity before use. |
| [geojson 1.0.0](https://docs.rs/crate/geojson/1.0.0) | GeoJSON types/read-write; MIT OR Apache-2.0. | Streaming behavior, invalid input handling and memory limits are unverified. |
| [PyO3 0.30.1](https://docs.rs/crate/pyo3/0.30.1) | Python native bindings, MIT OR Apache-2.0; [build guidance](https://pyo3.rs/main/building-and-distribution) describes distribution options. | Match Python 3.14 and Windows/Linux target support for the selected release; wheel signing and crash isolation remain open. |
| [proj 0.32.0](https://docs.rs/crate/proj/0.32.0) | Rust bindings, MIT/Apache-2.0; [requirements](https://docs.rs/proj/latest/proj/) include libproj and potentially CMake, SQLite and TIFF for bundled builds. | Native library, CRS database and grids are separately licensed and versioned; optional network grids require explicit policy. |
| [Arrow Rust Parquet 60.1.0](https://arrow.apache.org/rust/parquet/) | Apache Arrow project's native Parquet implementation. | Verify exact release licence, supported targets, metadata and dependency matrix; Parquet alone does not guarantee GeoParquet semantics. |
| [GeoArrow Rust](https://geoarrow.org/geoarrow-rs/) | Rust/Python bindings for GeoArrow arrays; repository displays MIT and Apache-2.0 licences. | Pin release and Arrow compatibility; maturity, versions, platform wheels, CRS metadata and transitive terms unverified. |

[Arrow C data interface](https://arrow.apache.org/docs/format/CDataInterface.html) enables
in-process exchange; it does not make cross-process transfers automatically zero-copy.
Evaluate serialisation, memory lifetime and malformed schemas explicitly.
