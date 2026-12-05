# Fetch process boundary threat model

## Executive summary

The proposed subprocess is a lifecycle mechanism, not a security sandbox. It must retain the
connection-time public-address check and redirect checks, bound work and IPC, and reliably
reap children. No proposed implementation has yet demonstrated all these properties.

## Scope and assumptions

Scope: source fetching in `packages/geoproduct-core/src/geoproduct/fetch.py` and its MCP
caller. The user confirmed a single-user, loopback-only deployment without special sensitive
data requirements. Remote hosting, CI and build supply-chain analysis are out of scope.
The machine and user account may nevertheless contain credentials. Native client and OS
crash behavior remain unverified. No timeout design is approved as implemented here.

## System model

### Primary components

The MCP server invokes `fetch_source_data` via `calls.call` in an anyio worker thread.
`Fetcher` makes synchronous HTTP requests; the source store writes content only after the
fetch returns and a cancellation check (`tools/sources.py`, `tools/common.py`).

### Data flows and trust boundaries

- Agent → MCP server: tool arguments; stdio or loopback HTTP; no remote authentication.
  `server.py` applies transport Host/Origin protections and limits HTTP to loopback.
- MCP worker → fetcher: URL and identifying User-Agent; `check_url` rejects credentials and
  non-HTTP schemes. Public pages, robots rules and redirects are untrusted.
- Fetcher → DNS/network: `_PublicOnlyBackend.connect_tcp` resolves and checks every address,
  then connects to a checked numeric address; redirects are rechecked. TLS is provided by
  httpx2; proxy environment variables are ignored (`trust_env=False`).
- Fetcher → source store: bounded bytes, metadata and extracted text; atomic workspace writes
  occur in the parent after `stop_if_cancelled`. Fetcher itself uses memory, not temp files.
- Proposed parent → child: bounded request and response IPC. The child would share user
  privileges; IPC framing, environment, filesystem access and ownership remain design work.

#### Diagram

```mermaid
flowchart LR
  A["Agent"] --> B["MCP server"]
  B --> C["Fetch supervisor"]
  C --> D["Guarded child"]
  D --> E["DNS and public web"]
  D --> C
  C --> F["Workspace"]
```

## Assets and security objectives

| Asset | Why it matters | Objective |
|---|---|---|
| Private network and local services | SSRF could reach them | Confidentiality and integrity |
| User environment and workspace | Child inherits user privileges unless restricted | Confidentiality and integrity |
| Worker and process capacity | Trickle downloads and cancellation can exhaust resources | Availability |
| Fetched data and provenance | Incorrect or truncated content may mislead agents | Integrity |

## Attacker model

### Capabilities

An attacker may control a URL presented to the agent, DNS answers, redirects, robots rules,
headers and response bytes, and may trick the agent into fetching them. A malicious local
same-user process is considered separately as a weaker assumption.

### Non-capabilities

The remote attacker does not directly control the user account, MCP loopback configuration,
installed code or OS policy. The subprocess is not assumed to contain compromised native code.

## Entry points and attack surfaces

| Surface | How reached | Boundary | Evidence |
|---|---|---|---|
| Source URL | MCP `fetch_source_data` | Agent to fetcher | `server.py`, `tools/sources.py` |
| DNS and redirect | Remote hostname/response | Fetcher to network | `fetch.py:check_url`, `_PublicOnlyBackend`, `Fetcher.fetch` |
| HTTP body and robots | Remote server | Network to parser | `Fetcher._get`, `_check_robots`, `plain_text` |
| Proposed IPC | Child result | Child to parent | Proposed only; no implementation |
| HTTP transport | Browser or local client | Local client to server | `server.py:transport_security` |

## Top abuse paths

1. A malicious DNS answer or redirect attempts to reach a private service; preserving the
   connection-time check and connecting to the checked address are essential.
2. A server trickles bytes indefinitely, keeping a worker occupied; the present timeout is
   per operation, not total (`Fetcher._get`).
3. A cancellation storm abandons workers and can accumulate threads (`calls.call`, RR-06).
4. A child returns oversized or malformed IPC, exhausting parent memory or corrupting a
   result unless the parent caps and validates the framing and schema.
5. Repeated requests spawn children faster than they can be reaped, exhausting process slots.
6. An inherited environment, file handle or temp file exposes user data to a child; a child
   is not isolated from the user's filesystem merely by being a process.

## Threat model table

| ID | Source and prerequisites | Action and impact | Existing controls | Gaps and recommended controls | Detection | Likelihood | Impact | Priority |
|---|---|---|---|---|---|---|---|
| TM-001 | Remote URL/DNS | Rebind or redirect to private network; SSRF | `check_url`, guarded numeric connect, redirect recheck | Keep all checks inside child; never resolve once and reconnect by name; test mixed DNS answers and redirects | Log policy refusals without secrets | Medium | High | High |
| TM-002 | Remote server | Trickle body or stall DNS; hold worker | Per-operation timeout, 20 MiB cap | One parent monotonic deadline including spawn and queue, robots and redirects; terminate and reap | Deadline and active-child counters | High | Medium | High |
| TM-003 | Agent or remote content induces calls | Cancellation/spawn storm exhausts resources | Existing anyio limiter; cancellation flag | Bounded admission held until reaped; bounded queue and shutdown supervisor | Saturation and reap failures | Medium | High | High |
| TM-004 | Compromised or malformed child response | Oversized IPC or untrusted deserialization | Body cap in current fetcher | Length-prefixed bounded data, safe schema, never unpickle child-controlled bytes; reject partial messages | IPC errors and size violations | Low | High | Medium |
| TM-005 | Same-user process or compromised child | Access inherited secrets, files or handles | `trust_env=False`, workspace confinement for parent writes | Minimal explicit environment and inherited handles; restrictive temp ownership; do not claim a sandbox | Audit unexpected child launches | Low | High | Medium |
| TM-006 | Untrusted web page | Agent follows injected instructions or false evidence | Skill says treat content as data; source hash and excerpt checks | Keep untrusted text labeled; preserve provenance; no code execution | Evidence mismatch counts | Medium | Medium | Medium |

## Criticality calibration

Critical means practical arbitrary code execution or broad credential theft; high means private
network access or sustained resource exhaustion; medium means limited exposure, integrity
loss or difficult-to-trigger exhaustion; low means local-only diagnostic noise. Ratings
depend on the confirmed single-user deployment and an attacker influencing a fetched URL.

## Focus paths for security review

| Path | Why it matters | Threats |
|---|---|---|
| `packages/geoproduct-core/src/geoproduct/fetch.py` | DNS, redirects, limits and transport | TM-001, TM-002, TM-004 |
| `packages/geoproduct-mcp/src/geoproduct_mcp/calls.py` | Cancellation and abandoned threads | TM-002, TM-003 |
| `packages/geoproduct-mcp/src/geoproduct_mcp/tools/sources.py` | Commit and cancellation boundary | TM-004, TM-005, TM-006 |
| `packages/geoproduct-mcp/src/geoproduct_mcp/server.py` | HTTP binding and Host/Origin guard | TM-001 |

## Lifecycle and implementation decision

```text
admission → spawn → guarded fetch → validate result → commit → reap
                  ↘ timeout / cancellation / crash → terminate → force if needed → reap
```

Parent admission must be bounded before starting the single monotonic deadline; define whether
queue wait is included, and include it if the public promise covers the entire call. Spawn a
fresh child with a minimal environment and restricted handle inheritance. It validates the URL,
does guarded DNS/connect/robots/redirect/body processing, and sends a bounded result. Parent
validates the result, checks cancellation, then commits. The same deadline must cover every
redirect and retry; `Fetcher` currently does not retry. On timeout/cancel/crash, close IPC,
request graceful stop only within a small remaining grace, terminate, force-kill if needed,
and join/reap before releasing admission. Parent owns any temporary files and deletes them in
`finally`; current fetch creates none. Ensure no child can write workspace state.

Windows spawn uses a fresh interpreter and requires an import-safe entry point and explicit
handle inheritance. POSIX must not rely on unsafe fork from a multithreaded MCP process;
use spawn or an audited equivalent. Abrupt parent death needs a Windows Job Object with
kill-on-close and a separately verified POSIX parent-death/supervisor strategy; `finally` alone
does not prevent orphans after a crash. DNS in a killed process ends with that process, but
the behavior of resolver helpers must be tested. A bounded process-per-fetch design incurs
startup and memory cost and can conflict with injectable mock transports; no public API or
test compatibility decision has been made. Do not implement or claim a complete deadline
until orphan prevention, termination bounds, IPC backpressure and both platforms are proven.

Deterministic tests should control fake DNS/connect delay, local slow-trickle and redirects,
child crashes, cancellation, termination escalation, process reaping, socket and temp cleanup,
deadline continuity, bounded IPC and concurrency/exhaustion. Repeat guarded SSRF, rebinding,
mixed DNS and Host/Origin tests on Windows and POSIX. Verify cancellation cannot commit data.

## Notes on use

This is a design review, not a penetration test or sandbox guarantee. Runtime boundaries and
entry points above are covered; CI/build is out of scope. The confirmed deployment assumption
limits risk rankings. Abrupt parent death, platform termination guarantees and child IPC remain
open validation questions.
