# Build and replay a local geographic project

Try this with a host that can read the repository and run the CLI.

> Use GeoProduct Engineer to find clinics within 2 km of [72.83,18.95]
> in my supplied data. Use the area [72,18,73,20]. Keep everything offline.
> Show me the source, proposed use and exclusions before creating anything.
> After approval, validate the data, export the matches and replay the result.

The host translates the request into a structured brief. The builder recognizes
a short English layer vocabulary, explicit `bbox [west,south,east,north]` and
distances such as `within 2 km`. For other languages or ambiguous names pass
`layer`, `area: {"bbox":[...]}`, `center` and `radius_m` explicitly. Do not
infer rights, geographic coverage, the intended audience or an address from
a place name. The user must supply one layer and its actual terms. The area
declares the supplied coverage and project extent. Out-of-area input fails QA.

## Run the included synthetic example

From the checkout, in PowerShell, preview without creating a project.

```powershell
$goal = 'Validate clinics bbox [72,18,73,20]'
$brief = 'examples/builder-brief.json'
uv run geoproduct --workspace work project build $goal --brief $brief
```

For a nearby query use a copy of the example, add the top-level JSON field
`"center": [72.83,18.95]` and set the goal to
`Find clinics within 2 km bbox [72,18,73,20]`. Run preview again. The
inclusive spherical distance filter accepts points only and does not measure
road access. The example is fictional. Never reuse its CC0 declaration as
evidence of permission for another source.

If questions remain, update the brief before continuing. Review the goal,
area, input digest, licence, intended use, output and exclusions. After the
user agrees, supply the exact preview digest. Changes invalidate approval.

```powershell
uv run geoproduct --workspace work project build $goal --brief $brief --approve REVIEWED_DIGEST
```

The receipt names a new project under `work/projects`. Its metadata includes
a v1 spec and an immutable local source snapshot. The acquisition record
includes QA and provenance for the **whole input**. The output directory
contains the selected `data.geojson` plus `replay.json`. Zero matches is
possible. Compare the receipt feature count with the output, not the input.

## Replay on another installed checkout

Copy the replay file and obtain its SHA-256 separately from a trusted receipt.
Review it before sharing. It contains the original goal, full source data
(including excluded points), attribution and terms, along with a fixed event
log without host paths. It is neither anonymized nor signed. Only share with
permission. Use the same software revision and locked dependencies.

```powershell
uv run --offline geoproduct --workspace other project replay replay.json --sha256 TRUSTED_PACKAGE_SHA256
```

Replay rebuilds from the embedded input without accepting remote URLs, loading
code or resolving paths from the package. New project and artifact IDs are
allocated. The regenerated source digest, versions, QA summary, output hash
and count must agree. A failure can leave a reserved project with diagnostic
records. A successful build publishes the two outputs through the existing
publication coordinator. Keep its registry private and shared between writers.

## MCP

Start the existing server with `--group builder` to expose just
`preview_local_project` and `build_local_project`. Send the brief inline
including `goal`. Show the preview to the user. Call the second tool with
the unchanged brief and approved digest only after consent. The digest binds
the request, but cannot prove human consent. MCP clients may impose tighter
limits. Never send private data to an unapproved host.

## Limits

The canonical brief must fit 900,000 bytes and replay must fit 1 MB.
Use a declared EPSG:4326 FeatureCollection with stable IDs. Unknown necessary
permissions block approval. Portable output requires declared redistribution
and derivative rights even when running locally. This checks declarations,
not their legal validity. No live discovery, automatic geocoding, basemap,
network requests or rendering are included. Use the existing project tools
for other workflows.
