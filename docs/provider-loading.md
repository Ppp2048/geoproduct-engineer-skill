# Provider loading decision

The registry snapshots validated HTTP settings, endpoint choices, rates and
timeouts at construction. Invalid endpoints still fail immediately. The catalog
stores attribution, licence and capability descriptions separately from provider
implementations. Both the registry and the instantiated provider use the same
description builders. Existing configuration helpers remain importable.

Names, detached descriptions, the MCP provider resource and pipeline estimates
need no provider instance. Permission and capability checks can use require_info.
Explicit get or a successful require initializes the selected runtime under a
registry lock and checks its description before caching. Failed initialization
leaves the entry available for retry. No network operation runs under the lock.
A single instance shares its throttle within that registry. Separate registries
or processes do not share a throttle. Custom providers supplied as objects
retain their own behavior.

This is a module and construction boundary. Other engine paths can still load
geometry or networking dependencies. No new dependency, geographic data change,
global rate limit or measured latency improvement is implied.

Run the two fresh-process checks from the repository root with
`uv run pytest packages/geoproduct-core/tests/test_lazy_providers.py packages/geoproduct-mcp/tests/test_provider_discovery.py`.

### Optional Overture

The lazy registry captures the operator catalogue at creation. Invalid JSON
or invalid typed settings fail closed. Metadata checks use module discovery
for DuckDB and both extensions. The provider remains listed when a module is
missing. Only a scan opens DuckDB. Discovery cannot verify binary compatibility.
Release and theme rights are checked separately from module availability.

The routing descriptor reads operator settings without importing the graph
client. Only a routing lookup loads geoproduct.providers.routing. The
dependency-free geoproduct.routing module is the separate task planner.

STAC discovery checks for the optional rasterio module without importing GDAL.
The provider HTTP runtime loads on selection. Rasterio loads only for decoding.
A configured descriptor does not prove service access or a working native build.
