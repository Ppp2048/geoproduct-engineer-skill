# Configuration

The MCP server (`geoproduct-mcp`) and the CLI (`geoproduct`) read the same environment variables. Nothing needs configuring for the offline `fixture` provider. The live OpenStreetMap providers need one setting: `GEOPRODUCT_USER_AGENT`.

No variable holds a secret: the built-in providers need no keys. A future provider that needs one will read it from the environment, list it under `credentials` in `geoproduct://providers` (the name only, never the value), and never write it to disk, logs or tool results.

## Running the server

The packages are not on PyPI yet ([releasing.md](releasing.md) has the release checklist). Until they are, run the server from a checkout:

```bash
git clone https://github.com/Ppp2048/geoproduct-engineer-skill.git
cd geoproduct-engineer-skill
uv sync
uv run geoproduct-mcp --help
```

| Transport | Command | Use |
|---|---|---|
| stdio (default) | `geoproduct-mcp` | A local client starts the server as a subprocess. This is the normal setup. |
| Streamable HTTP | `geoproduct-mcp --http [--port 8000]` | One long-running server on `http://127.0.0.1:8000/mcp`, shared by local clients |

**HTTP is loopback-only.** The server has no authentication, so `--host` must be a loopback address (`127.0.0.1` or `::1`); any other host exits with code 2. Requests must name the address served in their `Host` header, and in `Origin` if they send one; others are refused (421 or 403), which protects the server from DNS rebinding. `127.0.0.1`, `localhost` and `::1` accept one another. Serving remote users would need the MCP authorization flow (OAuth 2.1), plus per-user workspaces and quotas. None of that exists yet, so remote serving is not offered.

**Command-line options.**

| Option | Default | Meaning |
|---|---|---|
| `--http` | off | Serve Streamable HTTP instead of stdio |
| `--host` | `127.0.0.1` | HTTP host; loopback only |
| `--port` | `8000` | HTTP port |
| `--workspace DIR` | `$GEOPRODUCT_WORKSPACE`, else `.geoproduct` | Workspace folder (overrides the variable) |
| `--allow DIR` | none | A further folder that tools may read from and export to. Repeatable; added to `GEOPRODUCT_ALLOWED_DIRS`. |
| `--log-level` | `WARNING` | `DEBUG`, `INFO` or `WARNING`. Logs go to stderr; with stdio, stdout carries only protocol messages. |

An invalid setting stops the server at start-up with exit code 2 and a message that names the variable. The message never repeats the value.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `GEOPRODUCT_WORKSPACE` | `.geoproduct` in the current folder | Where sources, datasets, runs and the HTTP cache are stored. **Set an absolute path for MCP clients**: desktop clients often start servers in a folder you did not choose. |
| `GEOPRODUCT_ALLOWED_DIRS` | none | Folders, besides the workspace, that tools may read files from and export to. Separate them with `;` on Windows and `:` elsewhere. Every other path is refused with `path_not_allowed`. |
| `GEOPRODUCT_USER_AGENT` | none | Identifies your application to the public OpenStreetMap services, which refuse anonymous clients. Use 3 to 200 printable ASCII characters, and include a way to reach you, for example `my-project/0.1 (you@example.org)`. `geoproduct-core/<version>` is appended. Without it, `nominatim` and `overpass` are listed but return `auth_missing`. `fetch_source_data` also sends it; without it, a default naming this project is sent. |
| `GEOPRODUCT_CACHE_TTL_HOURS` | `168` (7 days) | How long successful provider responses are reused from the cache, from 0 to 8760. `0` turns the cache off. |
| `GEOPRODUCT_NOMINATIM_URL` | `https://nominatim.openstreetmap.org` | A self-hosted or commercial Nominatim instance |
| `GEOPRODUCT_NOMINATIM_RATE` | `1` | Requests per second, above 0 and at most 100. **Ignored for the public instance**, which stays at 1 per second with at most 100 geocodes per run. |
| `GEOPRODUCT_OVERPASS_URL` | `https://overpass-api.de/api/interpreter` | Another Overpass instance |
| `GEOPRODUCT_OVERPASS_TIMEOUT_S` | `90` | The server-side timeout for one Overpass query, from 10 to 900 seconds |

Endpoint URLs must be `http` or `https` with a host, and carry no user name, password, query or fragment: the URL is shown in `geoproduct://providers` and recorded in run manifests. The public instances are recognised by their host, however the URL is written, so a trailing slash or upper-case letters cannot lift their limits.

`.env.example` in the repository root lists these variables. The server does not read `.env` files itself; set the variables in your MCP client's configuration or your shell.

## Overture Maps

Install the optional extra on a platform with matching DuckDB, spatial and httpfs
wheels. In the repository, run the synthetic example from the workspace root.

```sh
uv sync --all-packages --extra overture
uv run --locked --all-packages --extra overture geoproduct run examples/pipelines/overture-osm-crosscheck.yaml
```

The bundled `sample-town-v1` release and `fixture` records use synthetic CC0 data.
No network configuration is required. To use actual data, replace **all three**
example parameters together. Set `release` to a published `YYYY-MM-DD.N` version,
`osm_provider` to `overpass`, and `area` to a WGS84 bbox for your study area.
Check that the class filters are equivalent before comparing categories.

The operator sets `GEOPRODUCT_OVERTURE_CATALOG` to a JSON object. Review
[Overture's terms for each theme](https://docs.overturemaps.org/attribution/) and
the contributor notices for the selected release before configuring it. The following
illustrates the structure with an intentionally empty allowlist.

```json
{"release":"2026-01-01.0","directory":"./.geoproduct/overture","themes":{}}
```

* Replace the illustrative release. Add an entry under `themes` for each approved
  theme with the two strings `licence` and `attribution`. Use `ODbL-1.0` for buildings,
  transportation and divisions. Include the required supplier credits and notices.
  Places can include multiple licences. Record all applicable terms for that release.
  The operator must verify actual rights, suitability and compatibility. The catalogue
  is a declaration. No source data or credentials belong in it.
* For an immutable local mirror, place files under
  `<directory>/<release>/theme=<theme>/type=<type>/*.parquet` within the workspace
  or an allowed directory. Relative paths start at the process working directory.
  Use the partition pairs `places/place`, `buildings/building`,
  `transportation/segment` and `divisions/division_area`.
* For public S3 access, remove `directory`, set `"network":true` and provide
  `GEOPRODUCT_USER_AGENT`. The provider uses a fixed public Overture bucket.
  The optional spatial index below also queries Overture's STAC host.
  The MCP run requires confirmation. The CLI uses the operator's prior approval.
  Each remote scan counts as one logical provider request. The metered reader
  makes multiple HTTP requests under a shared budget. The shared throttle serializes remote scans within the process.
  Eligible results use the workspace cache and configured TTL. A stage checkpoint
  can outlive cache entries. Start a fresh run after changing catalogue terms or files.

Remote scans list partitions once. Each key must name a direct Parquet file
under the approved prefix with a simple ASCII name (letters, digits, underscores,
hyphens and interior dots). Metadata and rows use the same file list. This
assumes the release remains immutable during the read. The provider cache key
has changed. Existing run checkpoints are unaffected.

Remote safety limits apply even to a tiny query. The provider rejects listings
above 1,024 files after listing, more than 32 selected files, or results above
the provider byte budget (default 50 MiB, including the lookahead record).
Oversized queries fail instead of returning a partial selection. The optional Overture extra now includes fsspec. Re-sync it after upgrading.

Set two optional integer fields in the operator catalogue, alongside `network`.
For example, `"max_download_bytes":134217728, "timeout_seconds":180` sets
128 MiB and three minutes per public scan. Defaults are 512 MiB and 600 seconds.
Allowed ranges are 1 byte through 8 GiB and 1 through 1,800 seconds.

- One counter covers up to two S3 listing pages (1 MiB each), all STAC items
  and every requested Parquet byte range, including repeated reads and read-ahead.
  Unknown-length metadata reserves the full item allowance before consuming the
  body and returns unused capacity on success. Small budgets can refuse such
  responses early. Over-budget requests fail with `too_large`. This limits
  application payload, excluding headers, TLS framing and socket buffering.
- A monotonic deadline starts before queueing. The parent kills and reaps the
  scan process on expiry, including during DNS, transfer, native queries and
  result serialization. Expiry returns a non-retryable `timeout`. No partial
  result from the worker becomes a cache entry. The OS can delay process creation,
  reaping, parent file IO and cleanup. This is a scan deadline, not a real-time
  guarantee on caller return, downstream publication or an entire pipeline.
- Cache hits do not spend download bytes. Each new scan has its own limits.
  Local mirrors and Sample Town retain their in-process offline path.

To enable spatial pruning, add `"spatial_index":true` alongside `"network":true`
in the operator catalogue. This authorizes HTTPS metadata reads from
`stac.overturemaps.org` for each listed partition. The host receives the release,
theme and partition numbers, user agent and normal connection metadata.
The query coordinates stay local. S3 access patterns may still suggest the area.
The provider uses the pinned release layout, ignores returned links and rejects
redirects, mismatched AWS paths and invalid bounds. Each item is limited to
32 KiB, with four concurrent requests, 12-second network timeouts and a
cooperative five-minute indexing budget. Slots refill independently. A transient
connection or read failure, or HTTP 502/503/504 without Retry-After, allows one
retry after 250 ms under the original deadline and byte budget. The worker
reuses up to 64 verified identical ranges of up to 256 KiB within a single
listing. It never reuses them across scans. Reads over 512 KiB reserve the
full byte cost before dispatch and use up to four concurrent 512 KiB chunks.
Each chunk must match the listed ETag and exact requested interval.
On a connection or read failure or HTTP 502/503/504 without Retry-After,
a range may retry once after 250 ms. The retry reserves its entire length
again and shares the original worker deadline. No invalid range, changed
ETag or over-budget read is accepted. For predictable offline work, use
the pinned local project mirror. See [live checks](live-checks.md). Indexed candidates must total at most
8 GiB in declared object sizes. Metadata errors stop the query. No unfiltered
fallback occurs. Use an approved local mirror for unsupported releases or larger jobs.

To exercise public divisions collection and reopen its output, review the
[theme credits](https://docs.overturemaps.org/attribution/), configure the network
catalogue above with a current pinned release, ODbL-1.0 and full attribution for
`divisions`, and set a contact user agent. Then run in a dedicated shell:

```sh
GEOPRODUCT_LIVE_OVERTURE=1 uv run --locked --all-packages --extra overture pytest -s -m live tests/live/test_overture.py
```

For places, transportation and buildings, approve each theme separately in the
same indexed catalogue and use the following command. Review contributor-specific
terms, including the mixed places licences and notices. A divisions approval
does not cover these themes.

```sh
GEOPRODUCT_LIVE_OVERTURE_INDEX=1 uv run --locked --all-packages --extra overture pytest -s -m live tests/live/test_overture.py -k live_index
```

This requests a small area in Monaco and rejects truncated results. Allow for
minutes of network activity even with a small output. The ordinary live-service
flag alone does not authorize this scan.

The reader accepts GeoParquet 1.0 or 1.1 with planar WKB, a `geometry` column in
longitude/latitude CRS84, and Overture's `bbox` index. It trusts index bounds and
tests actual intersections including boundary contacts. Use explicitly split shapes
at the antimeridian. Query bounds can wrap. Returned geometries remain whole.
The `category` filter uses primary taxonomy, legacy primary category, basic category,
class or subtype in order. See [the places guide](https://docs.overturemaps.org/guides/places/).
Source confidence is preserved as `overture_confidence` separately from the engine
score. Use `site_keys: []` to disable the default `gers` identifier rule.

### Project acquisition with Overture

Use the network catalogue above and an EPSG:4326 project with a bounding box,
`offline: false` and external services allowed or subject to approval. If
`source_ids` is nonempty it must include your source ID. Register a source
with connector `overture`, publisher, name, ID, category matching the theme,
declared `coverage_bbox` covering the project, `crs: "EPSG:4326"` and
`formats: ["geojson"]` for the connector output. For example, these fields
identify the tested places partition. Substitute a retained, reviewed release.

```json
{
  "connector": "overture",
  "category": "places",
  "location": "s3://overturemaps-us-west-2/release/2026-12-16.0/theme=places/type=place/",
  "metadata": {
    "release": "2026-12-16.0",
    "spatial_index": "true",
    "aoi_selection": "within"
  }
}
```

Use the theme/type pairs above. Metadata values are strings. The index setting
must match the operator's boolean. Only the project mirror and source-update
window described below extend these fields. Custom endpoints and arbitrary
queries are unsupported. The source licence identifier and
attribution text must match the approved theme exactly. Record the actual
permission declarations after reviewing the applicable terms. Unknown access,
credentials or required rights stop acquisition. Declare derivatives and credit,
plus any commercial or redistribution use. Do not authorize undeclared uses.

For an existing project and complete source record, run in the same workspace:

```sh
geoproduct source register source.json
geoproduct source associate PROJECT_ID SOURCE_ID
# Copy snapshot.digest into request.json.
geoproduct acquire PROJECT_ID request.json --allow-network --usage '{"derivatives":true,"attribution_provided":true}'
geoproduct artifact PROJECT_ID ARTIFACT_ID
```

`request.json` needs `project_id`, `source_id`, `snapshot_digest`,
`connector_id: "overture"`, `deadline_seconds` (at most 60) and optionally
`max_bytes` (default 100000, maximum 1000000). Supply a stable
`request_id` of the form `request_` followed by 32 lowercase hex characters
to reuse a completed operation. MCP `acquire_source` requires both `confirm`
and `allow_network`. Python callers use `acquire_source` or `execute_source`.

Each new operation uses the metered scan worker without the pipeline response
cache. The smaller remaining project or operator time budget governs the worker.
The catalogue controls HTTP payload bytes. The request byte limit separately
bounds the normalized capture and output GeoJSON. More than 1000 intersecting
records fails before selection. Choose a smaller area for oversized acquisitions.
Only whole geometries within the project are selected. No clipping occurs.
A division larger than the project may therefore leave an empty selection,
which fails QA. The bundle retains the full normalized record capture, including
cross-boundary records, so review storage and privacy constraints before use.
Reopening replays selection locally. It does not download the original Parquet
partitions or reauthorize a new acquisition.

#### Offline project mirror

Use a reviewed local subset of an Overture release. Supply the files yourself.
For places, put only regular, nonempty GeoParquet files under the project's
`inputs/overture/2026-12-16.0/theme=places/type=place/`. Use simple ASCII names
like `part-01.parquet`. No links or nested folders. Limit the inventory to 32
files and 512 MiB combined. Allow space for a temporary copy of the same size.

1. Run `geoproduct overture-digest PROJECT_ID 2026-12-16.0 places`. Verify the
   inventory independently before trusting the digest. It pins bytes and names,
   without proving origin, redistribution rights or geographic completeness.
2. Use `overture-mirror` for both the source field `connector` and the request
   field `connector_id`. Set the source location to
   `project:inputs/overture/2026-12-16.0/theme=places/type=place/`. Keep
   `release` and `aoi_selection`, set metadata `spatial_index` to the string
   `"false"` and add `mirror_sha256` from the digest command.
3. In the operator catalogue set `directory` to `project:inputs/overture` and
   both `network` and `spatial_index` to boolean false. Use the same release
   and reviewed theme credits. This directory token is for projects only.
4. Register, associate and acquire as above, omitting `--allow-network`.
   The worker verifies its private copy before querying it. Changed inputs
   require review and a new snapshot. Reopening uses captured evidence alone.

#### Optional update window

For either project connector, add `"temporal_basis":"any_source_update_utc"`
to source metadata before association. Supply both `"temporal_start":"2026-12-07"`
and `"temporal_end":"2026-12-07"` in the request for one UTC day. Dates are
inclusive. Each whole feature inside the AOI must have parseable offset-aware
`sources[].update_time` values for all contributors. Any matching contributor
qualifies the feature. Unknown times fail the operation. Omit all three fields
for an undated scan. Filtering happens after capture and cannot reduce download
cost. Excluded records remain in evidence. This says when a contributor updated
data, without establishing real-world validity, observation time or licence dates.

## Client configuration

Most clients take a JSON block like the one below (Claude Desktop's `claude_desktop_config.json`, Cursor's `.cursor/mcp.json`, and others use the same `mcpServers` shape). Replace the paths and the contact address with your own.

```json
{
  "mcpServers": {
    "geoproduct": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/geoproduct-engineer-skill", "geoproduct-mcp"],
      "env": {
        "GEOPRODUCT_WORKSPACE": "/path/to/my-research/.geoproduct",
        "GEOPRODUCT_ALLOWED_DIRS": "/path/to/my-research/data",
        "GEOPRODUCT_USER_AGENT": "my-research/0.1 (you@example.org)"
      }
    }
  }
}
```

On Windows, write paths with forward slashes or doubled backslashes (`"D:/research/.geoproduct"`), and separate allowed folders with `;`.

**Claude Code:**

```bash
claude mcp add geoproduct -e GEOPRODUCT_USER_AGENT="my-research/0.1 (you@example.org)" -e GEOPRODUCT_WORKSPACE=/path/to/my-research/.geoproduct -- uv run --directory /path/to/geoproduct-engineer-skill geoproduct-mcp
```

**Shared HTTP server.** Start `geoproduct-mcp --http` yourself, with the variables set in that shell, then point clients at the URL. For Claude Code:

```bash
claude mcp add --transport http geoproduct http://127.0.0.1:8000/mcp
```

**After publication**, `uv run --directory â€¦` becomes `uvx geoproduct-mcp`.

## Installing the Agent Skill

The skill is the folder `skills/geoproduct-engineer/`. It is self-contained: every link in it points inside the folder, and its two scripts need only the Python standard library. Copy the folder whole, keeping its name, since a skill's folder name must match the `name` in its `SKILL.md`. The `evals/` subfolder only tests the skill and can be left out.

**Claude Code** looks for skills in two places:

| Scope | Copy the folder to |
|---|---|
| You, in every project | `~/.claude/skills/geoproduct-engineer/` |
| One project, shared through its repository | `<project>/.claude/skills/geoproduct-engineer/` |

```bash
mkdir -p ~/.claude/skills
cp -r /path/to/geoproduct-engineer-skill/skills/geoproduct-engineer ~/.claude/skills/
```

Other agents that support the Agent Skills format take the same folder; put it where that agent looks for skills.

The skill tells the agent how to research, match and validate; the MCP server (above) or the `geoproduct` CLI does the work. Without either, the skill still guides the method and its scripts still check files, but nothing is collected or exported.

## What the server can reach

| Access | Limits |
|---|---|
| Files | Reads and writes inside the workspace; reads from and exports to `GEOPRODUCT_ALLOWED_DIRS` and `--allow` folders. Path traversal and links pointing outside are refused. |
| Provider endpoints | Configured Nominatim and Overpass endpoints and opt-in Overture public S3 scans. |
| `fetch_source_data` | `http` and `https` URLs on public addresses only: private, loopback, link-local and other special addresses are refused at connection time, after DNS resolution and on every redirect, as are IPv6 addresses that carry one (IPv4-mapped, NAT64 `64:ff9b::/96`, IPv4-compatible). It honours `robots.txt`, accepts HTML, text, CSV, JSON, GeoJSON, XML and PDF (PDF text checks require the [pdf extra](onboarding.md#pdf-evidence), including for local reports), and stops at 20 MB, 30 seconds and 5 redirects. |
| Large workloads | A pipeline estimated at more than 25 external requests, or with no upper bound, needs `confirm: true` (see `run_geo_pipeline`), and so does `geocode_records` on more than 25 records with an online geocoder. |

## Workspace layout

```
<workspace>/
  sources/<source_id>/      source.json, plus content.*, text.txt and fetch.json once fetched
  datasets/<dataset_id>/    dataset.json, the stage output (GeoJSON plus provenance.json, a report or exported files) and rejects.jsonl
  runs/<run_id>/            run.json, spec.json, events.jsonl and one folder per stage
  cache/http/<provider>/    cached provider responses (keyed by a SHA-256 of the request)
```

The workspace is safe to delete when no run is active. Deleting `cache/` only means the next queries are sent again.
