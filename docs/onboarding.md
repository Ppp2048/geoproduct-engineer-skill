# Start with the task

Paste the [README prompt](../README.md) into your assistant. Give it a reviewed
checkout or the [skill](../skills/geoproduct-engineer/SKILL.md) if it cannot open
the link. The host interprets language and decides when to call tools. A URL
cannot grant filesystem, command or network permissions.

## Choose only what you need

- “Explain how to spot duplicate clinics.” Read the skill only. No installation.
- “Check this file, supplied in WGS84.” Use the one-shot check below. For an
  existing server dataset, use a discovered validate_dataset instead.
- “Locate five addresses.” Confirm permission to transmit them, applicable terms
  and identification before using geocode. Keep ambiguous results unresolved.
- “Buffer these roads by 100 metres.” Require a registered operation and suitable
  metric projection. Stop if unavailable in this checkout.
- “Refresh the school inventory weekly.” Save a pipeline specification and verify
  one run before arranging a scheduler separately.
- “Verify hospitals nationwide.” Establish boundaries, inclusion rules, acceptable
  dates, source rights and resource limits. Register sources and review conflicts
  before publishing. Never extrapolate fixture results.

From the repository root, use Python 3.12–3.14. The first three commands need
only Python. Review the locked environment changes before applying them.

```sh
python tools/start.py doctor
python tools/start.py plan "Verify hospitals nationwide" --intent research
python tools/start.py setup core
python tools/start.py setup core --apply
.venv/bin/python tools/start.py demo
.venv/bin/python tools/start.py check sites.geojson --crs EPSG:4326
```

On Windows replace `.venv/bin/python` with `.venv\Scripts\python.exe`.
Setup requires uv and access to packages or an existing cache. Use a dedicated
checkout with a disposable .venv. Sync can change installed versions. It excludes
development dependencies and does not prune unrelated packages. Choose mcp
instead of core for a server (includes core). Demo runs a temporary synthetic
hospital pipeline, checks exported geometry and returns count and checksum.
Check accepts a local FeatureCollection up to 1,000,000 bytes with string IDs
and explicit EPSG:4326 or EPSG:3857. Inspect QA even on success. Exit 1 denotes
rejection and 2 signals input or setup errors. Neither verifies real locations.

Pass `--tool` once per name actually discovered by the client. Supply non-sensitive
answers with `--known` as a JSON object, e.g. `{"layers":["hospitals"],"external_services":"prohibited"}`.
Avoid personal data in command history. With core installed, `--draft Survey`
validates supported fields through ProjectSpec. Freshness, scale, input and
compute stay in the plan. No project is saved. The host should answer questions
from the request first and ask only about consequential gaps. Override heuristic
English classification with `--intent` when needed. A plan never authorizes an
operation. Respect refusals and verify actual artifacts, counts and evidence.

## Connect only when necessary

```sh
python tools/start.py setup mcp --apply
python tools/start.py config generic /absolute/path/to/existing-workspace
```

Replace generic with the selector below. Use an existing dedicated workspace.
The command prints a snippet by default. Merge just the geoproduct entry in the
client editor, preserve other settings and restart or reconnect. For a new
project only, codex, claude-code and cursor also accept `--create` in the current
project directory. Existing files are refused. Keep machine paths out of Git.
If the installed server advertises groups, repeat `--group geography` or add
other needed groups. Unsupported scoped requests fail. Groups limit discovery,
not privileges. Confirm tools/list before any operation. Use offline fixtures
first and review [provider guidance](../README.md) before live lookups.

| Host | Selector and setup |
| --- | --- |
| [Claude Code](https://code.claude.com/docs/en/mcp) | claude-code, project .mcp.json, approve the reviewed project server |
| [Codex](https://developers.openai.com/codex/mcp) | codex, trusted project .codex/config.toml |
| [Cursor](https://cursor.com/docs/context/mcp) | cursor, project .cursor/mcp.json |
| [Antigravity](https://antigravity.google/docs/mcp) | antigravity, use the MCP manager’s config path |
| [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | claude-desktop, edit the desktop developer configuration |
| [DeepSeek-powered client](https://api-docs.deepseek.com/guides/tool_calls/) | Follow the host’s stdio instructions if supported. Model tool calling alone does not start a server. |
| Generic MCP | generic, import command and args into a local stdio client |
| CLI only | Skip config. Use check, demo or geoproduct in the environment. |

Uninstall by disabling the server, removing only its entry and any skill copy
you installed, then restarting the client. Retain workspaces and inputs. Remove
a dedicated environment only after confirming it contains nothing else you need.

## Compatibility evidence

D means a documented host route, U unverified, P partial local checks,
T exercised on Windows, – inapplicable. Config parsing does not test a product.
Offline covers local computation after setup, not model availability.

| Host | Setup | Skill discovery | Connect | List tools | Language to result | Pipeline | Errors | Permissions | Offline |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Code | D | U | U | U | U | U | U | U | U |
| Codex | D | U | U | U | U | U | U | U | U |
| Cursor | D | U | U | U | U | U | U | U | U |
| Antigravity | D | U | U | U | U | U | U | U | U |
| Claude Desktop | D | U | U | U | U | U | U | U | U |
| DeepSeek host | U | U | U | U | U | U | U | U | U |
| Generic stdio SDK | T | – | T | T | U | U | U | U | T |
| CLI | T | – | – | – | P | T | T | P | T |

Initial skill bytes fell from 16,707 to 11,616 in this checkout by moving
delivery guidance to an on-demand reference. Measure with git show on the base
and read_bytes on the working file. Context savings depend on host loading.

In one fresh Windows checkout with cached packages, core setup took 4.97 s
(16 distributions, 65,288,765 logical bytes), repeat sync 1.04 s and adding
MCP 2.66 s (35 distributions, 101,452,731 bytes after both demos). Reproduce
by timing setup core, demo, setup core, demo and setup mcp in that order.
Count importlib.metadata.distributions() and sum file sizes under .venv after
each sync. Bytecode, shared files and caches affect comparisons. Both demos
exported five synthetic records with identical SHA-256. The MCP Python client
initialized from the generic snippet and listed 21 tools.
