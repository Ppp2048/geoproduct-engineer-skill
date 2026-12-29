# Scoped MCP discovery

Run `geoproduct-mcp --group geography` for address lookup. Repeat the option to
combine sources, geography, records, quality and pipelines. Omitting the option
retains all 21 tools and prompts. Scoped servers keep resources and omit general
prompts. Tool modules load at registration. Groups limit discovery only.
Pipeline tools still run registered stages and retain their normal permissions.
Use host permissions to restrict filesystem and network access.

## Windows measurements

Run `uv run --with psutil --with tiktoken python tools/measure_host.py` and repeat
with `geography` appended. Use a synced checkout. Each observation starts a new
stdio process, initializes the SDK client, lists tools and verifies a fixture geocode.
The tokenizer may download its encoding on first use. It runs after timing.

| Metric | Default | Geography |
|---|---:|---:|
| Tools | 21 | 5 |
| Compact tool JSON bytes | 102742 | 28620 |
| o200k_base tokens | 27460 | 7803 |
| Initialize seconds | 3.737 | 3.047 |
| Through first fixture result, seconds | 3.962 | 3.347 |
| Child RSS after result, bytes | 113717248 | 109572096 |
| Synced development environment bytes | 180650545 | 180650545 |
| Installed distributions | 49 | 49 |

These are individual process starts with uncontrolled OS caches. RSS includes the
launcher. The schema measurement excludes client wrappers. A separate original
baseline recorded 21 tools and 102742 bytes, 12.077 seconds to initialize,
13.555 through first result and 116195328 bytes RSS. Its first setup included
cache warming and the installation probe measured the benchmark overlay, so use
the same-environment comparison above. No general latency or memory gain inferred.
