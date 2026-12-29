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
