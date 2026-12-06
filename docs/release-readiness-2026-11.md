# GeoProduct Engineer — release readiness audit (Phase F, 2026-11-27)

### RR-04 integrated publication and recovery, 2026-12-05

This section supersedes the historical RR-04 publication descriptions below. RR-03's
accepted implementation and asynchronous cleanup contract are unchanged.

**Production protocol.** `Workspace.publish_files` and
`Workspace.recover_publish_transactions` now delegate to `geoproduct.publication`.
Both acquire the same persistent, OS-backed coordinator lock before reading recovery
metadata or modifying publication files. The authority is a per-user private registry,
`~/.geoproduct-publication-v2`, or the explicitly configured `GEOPRODUCT_PUBLISH_STATE`.
All cooperating processes **must use the same registry and OS locking domain**. Different
workspace journal directories and external destinations do not create separate authorities.

The single coordinator deliberately serializes **all** publications, including disjoint
target sets. There is one lock acquisition order and no nested transaction locks, so
oppositely ordered overlapping target sets cannot deadlock. This trades disjoint-write
throughput for a smaller, auditable recovery protocol. The underlying lock helper also
deduplicates and sorts resolved identities if used with multiple paths. Its persistent
lock file lives in the registry, not alongside exported user files. It is never deleted
by cleanup. Windows uses a nonblocking `msvcrt` byte-range lock; Linux uses nonblocking
`fcntl.flock`. A zero-length lock file is initialized only after acquiring the lock;
links, nonregular files, multiple hard links and detected inode replacement are rejected.
OS process termination releases the lock. The prototype's platform typing errors were
fixed using platform-narrowed imports; no MyPy exclusions or weaker checking were added.

Both public methods add an optional `lock_timeout` keyword, default **10 seconds**.
Contention raises `TimeoutError` without modifying targets. This bounds retry waiting,
not arbitrary kernel/filesystem stalls. `allowed_targets` remains accepted for API
compatibility but does not authorize recovery paths. The old process-local `RLock` and
version-1 recovery implementation were removed. Relative paths are made absolute;
traversal components and symlink/junction paths are rejected rather than silently
following them. Hard-linked publication files are rejected to avoid alias ambiguity.

**Ownership and confinement.** The private registry, not a workspace-supplied journal,
is authoritative. Each record contains a random 128-bit transaction ID, exact target,
staging, backup and receipt paths, original inode/device/size/SHA-256 identities,
replacement inode identities and expected hashes, and identities of ancestor directories.
The record exists before any staging file is allocated. Artifacts have exact names derived
from the registered transaction ID and entry index; initial allocation is exclusive.
Staging's empty-file allocation gap is recognized only for an empty, regular, single-link
file at the exact reserved name in a `preparing` transaction. Once allocated, its recorded
inode is required. An allocation collision records a blocking problem and preserves the
file and transaction for diagnosis rather than adopting or deleting it.

Workspace `.geoproduct-publish-<id>.json` files are small receipts, containing no authority
to write arbitrary paths. They must match an existing private registry record exactly.
Unregistered/legacy version-1 receipts, malformed records, traversal, unexpected paths,
symlink/junction escapes, hard links, replaced directories, modified targets and mismatched
backup/staging identities are rejected. Recovery validates **all** loaded transactions
before modifying any of them. Ambiguous or corrupted evidence is retained, not silently
discarded. A malformed registry transaction blocks further publications until diagnosed.
There is deliberately no automatic legacy-journal migration: v1 lacks trusted ownership.

**Transaction states and termination.**

| State / boundary | Behavior after process termination |
|---|---|
| Initial registry record (`preparing`), before receipt or staging | Targets unchanged; recovery removes any registered receipt/staging artifacts. |
| Partial receipt write | Receipt scratch path is recorded by derivation; a valid partial prefix is cleaned, arbitrary contents rejected. |
| Staging allocation / partial or complete staging | Registered stage inode may contain incomplete bytes; recovery removes it and preserves original targets. |
| `publishing`, during backup or replacement | Original file identities and backups determine rollback; newly installed targets without originals are removed. |
| `rolling_back`, during recovery | Restored originals retain their recorded identities; already-restored entries are safe to revisit. |
| `rolled_back` | Originals must match; only remaining transaction artifacts and metadata are cleaned. |
| `committed`, before/during cleanup | New targets must match their recorded identities and hashes; backups and staging artifacts are cleaned, new contents retained. |
| Receipt removal / registry removal | Cleanup is restartable; the authoritative record is removed last. |

Every later publication recovers **all incomplete transactions in the shared registry**,
not just transactions whose target set overlaps the new request. Explicit recovery does
the same. Thus a transaction involving external destinations is recovered even if the
next request uses a different journal directory and entirely different targets. A cleanup
failure after the commit record can report an error while retaining committed new bytes;
the next recovery finishes cleanup. Handled failures before commit attempt rollback and
retain the record if rollback fails. Newly created empty parent directories are removed
on handled failure when possible; empty directories created before a crash can remain.

**Durability and visibility.** Registry state changes use a flushed/fsynced scratch file,
atomic replacement, and containing-directory fsync on POSIX. Staged files and receipts
are fsynced. Target/backup rename and artifact/receipt unlink operations sync the containing
directory on POSIX. Windows flushes files but this implementation does not provide directory
fsync. A crash while initially writing registry scratch metadata can leave a `.pending`
file in the private registry, with no external staging or target changes; it is preserved
as diagnostic evidence and never interpreted as a committed record. Hardware power loss,
storage-controller caches, newly created ancestor-directory durability and filesystem
corruption are not verified guarantees. Tests kill processes, not machines.

Cooperating writers cannot interleave transactions. Readers that do not take the
coordinator lock can observe missing files between backup and installation, or a mixture
of generations across files. Publication is **not atomic multi-file visibility**. Recovery
restores the old set for an uncommitted transaction and keeps the new set for a committed
transaction under the stated ownership and filesystem assumptions.

**Trust and filesystem limits.** Registry and destination directory trees must be controlled
by the application user. POSIX registry ownership and mode 0700 are checked; Windows
requires a user-private directory with appropriate inherited ACLs (the user's profile is
the default). Custom registry locations must be provisioned with equivalent protection.
This is a cooperative publication protocol, not a sandbox against code with the same
user's permissions or an attacker concurrently renaming directories after validation.
Detected offline path replacements and links fail closed. Do not relocate/delete the
registry or lock files while writers or incomplete transactions exist. Losing the registry
requires manual diagnosis; receipts cannot reconstruct authority. Different registries,
users, Windows/WSL locking domains, bind-mount aliases and nonparticipating writers are
outside the coordination guarantee. Network filesystems are unsupported and untested.

**Test coverage.** `test_publication.py` launches independent Python interpreters. A marker
and explicit `go` message synchronize each boundary; EOF cannot release a paused child,
and the parent waits for exit before closing its pipes. Tests verify old/new bytes,
unrelated-file preservation, registry records, receipts, staging and backups, repeated
recovery, and timeout behavior. Cases cover:

- Same targets, reversed overlapping sets and disjoint sets across different journal
  directories; disjoint operations are intentionally serialized.
- Lock timeout without target mutation, process death while holding the lock, concurrent
  recovery, stable lock inodes and rejection of linked lock files.
- Death after journal creation, during receipt writes, empty stage allocation, partial
  staging, completed staging, backup, installation, commit, and every cleanup level.
- Second-entry boundaries, interrupted rollback, and termination during recovery itself.
- External targets and a subsequent publication with entirely different targets/journals.
- Corrupt JSON/receipts, traversal/unexpected targets, staged/backup/target replacement,
  ancestor replacement, symlink/hardlink attacks, and empty artifact allocation collisions.

Existing workspace, dataset save/commit, export and MCP rollback tests continue exercising
the production `Workspace` boundary. The root `conftest.py` gives each test a separate
registry inherited by its subprocesses; no test writes publication state into the real
user registry. No dependencies, lockfile, RR-03 files, research or threat-model files
were changed by RR-04.

**Verification commands and environments.** Windows verification used CPython 3.14.10
on Windows NT 10.0.26300.0 with NTFS test directories. Linux verification used CPython
3.14.10 on Ubuntu/WSL2, kernel 6.18.58.1-microsoft-standard-WSL2, with publication and
registry test directories on local ext4. The source checkout was read through `/mnt/e`
(WSL's 9p/DrvFS mount); this is not verification of cross-host or mixed Windows/WSL
publication locking. No network filesystem publication was tested.

| Final check | Windows / NTFS | Linux / ext4 |
|---|---|---|
| Focused RR-04 suite | 82 passed, 4 skipped (123.11 s) | 86 passed, 0 skipped (118.63 s) |
| Complete offline suite | 815 passed, 5 skipped (418.41 s) | 819 passed, 1 skipped (390.65 s) |
| CLI tests after registry-isolation adjustment | 4 passed (43.48 s) | 4 passed (37.55 s) |
| Full configured strict MyPy | Passed: 69 source files | Passed: 69 source files |
| Ruff lint | Passed | Passed |
| Ruff format check | Passed: 166 files | Passed: 166 files |
| `git diff --check` | Passed, shared checkout | Passed, shared checkout |

The four Windows focused skips were symbolic-link creation tests (artifact, directory,
lock file, and the existing workspace escape test). Windows hard-link tests passed.
The additional full-suite skip on each platform was opt-in live providers. Linux ran
all symbolic-link and hard-link cases. No thread-exception warnings occurred in the
final suites. Strict MyPy ran with its complete configured scope and no exclusions.

Commands ran from the repository root. Windows tests were run outside the sandbox so
local sockets, process termination and hard links could be exercised:

```powershell
.venv\Scripts\python.exe -m pytest packages/geoproduct-core/tests/test_publication.py packages/geoproduct-core/tests/test_publish_lock.py packages/geoproduct-core/tests/test_workspace.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning
.venv\Scripts\python.exe -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning
.venv\Scripts\python.exe -m pytest tests/e2e/test_recovery.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning
.venv\Scripts\mypy.exe
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .
git diff --check
git status --short --branch
```

Linux commands ran through `wsl -d Ubuntu -- bash -lc`, in
`/mnt/e/Projects/SideProjects/GeoProductEngineer`. uv 0.13.13, Python and the environment
were installed only under `/tmp`; `uv sync --locked` preserved the lockfile and the
Windows virtual environment:

```bash
export UV_PROJECT_ENVIRONMENT=/tmp/geoproduct-rr04-venv UV_PYTHON_INSTALL_DIR=/tmp/geoproduct-rr04-python UV_CACHE_DIR=/tmp/geoproduct-rr04-cache
/tmp/geoproduct-rr04-tools/uv sync --locked --python 3.14.10
/tmp/geoproduct-rr04-venv/bin/python -m pytest packages/geoproduct-core/tests/test_publication.py packages/geoproduct-core/tests/test_publish_lock.py packages/geoproduct-core/tests/test_workspace.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning
/tmp/geoproduct-rr04-venv/bin/python -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning
/tmp/geoproduct-rr04-venv/bin/python -m pytest tests/e2e/test_recovery.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning
/tmp/geoproduct-rr04-venv/bin/mypy --cache-dir /tmp/geoproduct-rr04-mypy
/tmp/geoproduct-rr04-venv/bin/ruff check .
/tmp/geoproduct-rr04-venv/bin/ruff format --check .
```

The CLI test helper in `tests/e2e/test_recovery.py` clears inherited `GEOPRODUCT_*`
settings. It now explicitly sets a temporary publication registry as well. The four
affected CLI tests were rerun after that test-isolation adjustment; production code
was unchanged. The first crash-harness run exposed an EOF/termination race in the test
pause mechanism; final focused results use the strengthened explicit-release harness.

**Disposition: RR-04 closed for the documented cooperative local-filesystem contract.**
Production locking, transaction registration before staging, complete recovery validation,
idempotent rollback/cleanup, unrelated-next-request recovery, independent-process
coordination and process-termination boundaries are implemented and exercised. This
does not imply reader atomicity, hostile same-user filesystem-race protection, cross-user
or mixed Windows/WSL coordination, network-filesystem support, or hardware power-loss
safety. Those limits are explicit above rather than inferred from passing tests.

RR-03 and all 11 fingerprinted RR-03/research/threat-model files retained their initial
SHA-256 values. Branch and HEAD remain `work/reliability-rr03-rr04` and
`935b29ac9aa189bacb6653ed4b573743249290d6`. The index is unchanged. Nothing was staged,
committed, pushed, reset, rebased or deleted; pre-existing unrelated changes remain.

### RR-03 implementation and contract, 2026-12-05

This section supersedes the historical RR-03 implementation descriptions below.
RR-04 publication and recovery have not been changed by this work.

`Fetcher.fetch` now uses one monotonic caller deadline from entry through admission,
process startup, robots, DNS, connection/TLS, redirects, response streaming, result
validation and cleanup. A capped daemon supervisor owns blocking process and filesystem
operations. The caller waits on an event in intervals of at most 25 ms, bounded by its
remaining budget, and rechecks cancellation and the deadline before exposing a result.
A valid result is returned only after the child has exited, its handle has closed and
its temporary directory has been removed. Connection retries are explicitly disabled;
HTTP 503 with Retry-After returns a provider error without a retry or backoff sleep.

Timeout/cancellation returns an error without awaiting OS reaping or filesystem cleanup.
The supervisor then terminates/kills and joins the child, retries transient cleanup
failures, and releases its admission slot only after cleanup succeeds. There are at most
four admitted operations per process, including operations still starting or cleaning
up. Permanently stuck OS calls retain their slots; subsequent callers time out waiting
for admission rather than accumulating additional supervisors or children. Finite,
positive timeouts and a positive size cap no greater than 20 MiB are required.

The result reader bounds metadata and body reads, checks the complete metadata shape,
content type/kind, timezone-aware timestamp, text type, body size and SHA-256. Missing,
partial, invalid or mismatched results cannot become a successful fetch. Existing public
address validation, connection pinning, environment-proxy refusal, redirect checks,
robots policy, content-type restrictions and byte limits remain in the transport path.

Injected transports are now limited to trusted offline `httpx2.MockTransport` hooks;
other transports are rejected. Hooks share the caller deadline and admission limit but
are not an SSRF boundary and cannot be forcibly stopped. Their handlers must not perform
network IO or persistence. A blocked hook retains its slot until it returns. Real network
integrations must use the default guarded transport.

MCP passes the request's cancellation event to the actual guarded operation. Source
persistence is reached only after successful fetch and a cancellation check; each later
mutation has another cancellation check. Source persistence is outside the fetch budget.
Cancellation during an already-started filesystem mutation cannot undo that mutation;
this change does not claim atomic cancellation or rollback of source persistence.

**Cleanup and platform limits.** A child watchdog waits on the multiprocessing parent
sentinel (a process handle on Windows, a pipe on POSIX) and the shared absolute deadline.
After child initialization, parent death or deadline expiry causes immediate child exit,
even when its main thread is blocked in the tested network operations. Parent death
before watchdog initialization, a stalled interpreter/GIL, OS suspension or uninterruptible
kernel operations have no hard real-time guarantee. Supervisor thread creation and the
caller-supplied cancellation predicate must also make progress. Abrupt parent death can
leave its private `geoproduct-fetch-*` temporary directory; there is no automatic orphan
directory scavenger. Normal timeout/cancellation cleanup is asynchronous, and is tested
to finish within five seconds on the tested hosts, not guaranteed against arbitrary OS
or filesystem stalls. No promise of hard real-time process startup, reaping, disk IO or
power-loss cleanup is made.

| Acceptance behavior | Specific evidence |
|---|---|
| Single deadline through transport phases | `test_transport_phase_is_interrupted_and_reaped`: spawned real HTTP stack, blocked DNS/connect API boundaries, real stalled TLS socket, dripping document/robots body and delayed redirect chain; phase-entry assertions prevent startup timeouts from masquerading as transport coverage. |
| Startup, result handling and cleanup cannot hold the caller | `test_blocked_lifecycle_does_not_hold_caller_or_release_slot` and `test_forced_reap_can_outlive_caller_without_releasing_admission`; injected blocking boundaries, not claims about reproducing kernel hangs. |
| Result integrity | `test_exited_worker_malformed_results_are_never_accepted`: eight malformed payload/body cases; existing partial-writer test covers a writer that remains alive. |
| No success following timeout/cancellation | Deadline/cancellation checks at admission, during waits and immediately before delivery; blocked-hook tests return timeout even when a handler subsequently returns data. |
| Concurrency and cleanup | `test_concurrent_callers_spawn_at_most_four_workers`: six callers, four actual DNS workers, cancellation, reaping and temporary-directory removal. `test_four_stuck_hooks_hold_all_slots_until_they_return` covers retained capacity; lifecycle-error tests cover startup failure, a POSIX close race and cleanup retries. |
| Parent death | `test_worker_exits_after_parent_is_killed`: independent parent killed while its child is in DNS or streaming; verifies child exit separately from parent cleanup. |
| SSRF and retry policy | Existing address/URL/content/size tests plus `test_real_transport_success_ssrf_and_no_implicit_retries`: successful socket fetch, redirect to private address refused, one failed connection attempt, one HTTP 503 request. |
| MCP cancellation and persistence | `test_mcp_cancellation_stops_actual_guarded_dns_and_persists_nothing` cancels through the actual async call wrapper; source snapshot unchanged. `test_failed_or_cancelled_fetch_preserves_existing_source` covers timeout, failure, cancellation and cancellation at the fetch-to-persistence handoff. |

The transport tests route a validated public test address to a local server only inside
the test child. DNS and TCP connection stalls are injected at their blocking API calls;
they do not reproduce an outage in a real external resolver or Internet route. TLS and
streaming stalls use real sockets. Tests allow 700 ms scheduling overhead over the
configured transport budget and 300 ms after cancellation is observed; these are test
thresholds, not unconditional OS latency guarantees.

**Verification against the final RR-03 source, 2026-12-05.** Both environments used
CPython 3.14.10 and the existing `uv.lock`; no dependency or lockfile changes were made.
Windows is NT 10.0.26300.0. POSIX verification used Ubuntu under WSL2, Linux
6.18.58.1-microsoft-standard-WSL2; other POSIX systems were not exercised.

| Check | Windows | Linux / WSL2 |
|---|---|---|
| Focused RR-03 tests | 90 passed, 0 skipped, no warnings (166.52 s) | 90 passed, 0 skipped, no warnings (136.19 s) |
| Complete offline suite | 769 passed, 2 skipped (278.84 s) | 770 passed, 1 skipped (247.14 s) |
| Strict MyPy, full configured scope | Passed, 68 source files | Failed: 7 errors, all in the unchanged experimental `publish_lock.py` |
| Strict MyPy excluding only the existing RR-04 prototype | Not needed; full scope passed | Passed, 67 source files |
| Ruff lint / format | Passed / 162 files formatted | Passed / 162 files formatted |
| `git diff --check` | Passed | Same working tree |

Windows skips: opt-in live providers and symbolic-link creation unavailable. Linux skip:
opt-in live providers only. The full suites also execute existing publication tests;
their passing does not close RR-04. The seven Linux MyPy errors in the pre-existing,
unintegrated prototype are missing Windows-only `msvcrt`/`winerror` attributes and unused
POSIX `fcntl` ignores. This work deliberately leaves that RR-04 file unchanged.

Exact Windows verification commands, run from the repository root outside the sandbox
so local socket and subprocess tests can execute:

```powershell
.venv\Scripts\python.exe -m pytest packages/geoproduct-core/tests/test_fetch.py packages/geoproduct-core/tests/test_fetch_lifecycle.py packages/geoproduct-mcp/tests/test_fetch_cancellation.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning
.venv\Scripts\python.exe -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning
.venv\Scripts\mypy.exe
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .
git diff --check
```

Exact Linux verification commands, run through `wsl -d Ubuntu -- bash -lc` from
`/mnt/e/Projects/SideProjects/GeoProductEngineer`. uv 0.13.13 and its downloaded Python
were isolated under `/tmp`; the workspace's Windows environment was preserved:

```bash
export UV_PROJECT_ENVIRONMENT=/tmp/geoproduct-rr03-venv UV_PYTHON_INSTALL_DIR=/tmp/geoproduct-rr03-python UV_CACHE_DIR=/tmp/geoproduct-rr03-cache
/tmp/geoproduct-rr03-tools/uv sync --locked --python 3.14.10
/tmp/geoproduct-rr03-venv/bin/python -m pytest packages/geoproduct-core/tests/test_fetch.py packages/geoproduct-core/tests/test_fetch_lifecycle.py packages/geoproduct-mcp/tests/test_fetch_cancellation.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning
/tmp/geoproduct-rr03-venv/bin/python -m pytest -q -W error::pytest.PytestUnhandledThreadExceptionWarning
/tmp/geoproduct-rr03-venv/bin/mypy --cache-dir /tmp/geoproduct-rr03-mypy
/tmp/geoproduct-rr03-venv/bin/mypy --cache-dir /tmp/geoproduct-rr03-mypy --exclude "publish_lock[.]py$"
/tmp/geoproduct-rr03-venv/bin/ruff check .
/tmp/geoproduct-rr03-venv/bin/ruff format --check .
```

**Disposition:** RR-03 is ready to close for the documented caller deadline,
cancellation and asynchronous cleanup contract. This does not assert hard real-time OS
behavior or removal of orphan temporary directories after abrupt parent death. The
complete repository is not release-ready: RR-04 remains open, and the unmodified RR-04
prototype causes the seven full-scope Linux typing errors above. No files were staged,
committed or pushed; branch and HEAD remain `work/reliability-rr03-rr04` and
`935b29ac9aa189bacb6653ed4b573743249290d6`.

### Reliability follow-up: partial safeguards

RR-03 and RR-04 remain open. A robots.txt timeout now propagates instead of starting the
document request. The default guarded fetch now uses a spawned process and a shared
deadline, with parent-side cancellation, process termination and joining and a per-process
four-worker limit. The MCP fetch passes its cancellation flag. Blocking-worker timeout and
cancellation tests pass on Windows. This is not yet a proven whole-lifecycle guarantee:
custom injected transports still run in-process, process startup and result-file reads are not
independently interruptible, parent crash orphan handling is unverified, downstream
persistence lies outside the worker, and DNS, redirects and slow-stream scenarios have
not received complete subprocess coverage. POSIX remains untested.

The guarded worker now writes results into a temporary directory and the parent waits for
worker exit before reading them, avoiding the earlier large blocking pipe receive.
Timeout and cancellation terminate and join the worker before temporary cleanup. The
caller-supplied transport hook explicitly runs in-process and has no equivalent SSRF,
deadline or cancellation guarantee. Process startup, local result-file reads and forced
reaping are not bounded by an independently interruptible mechanism; parent death can leave
workers or temporary data. Do not treat the current implementation as a complete
whole-lifecycle deadline.
Journal recovery now checks the journal name, entry types and transaction artifact naming
before making changes. Recovery also rejects targets outside the journal directory tree
unless explicitly included in the current publish request. This limited scope check does
not establish ownership of files inside that tree; external targets omitted from a later
request cannot be recovered automatically. Recovery and publication remain uncoordinated
across processes. Do not treat recovery
of an untrusted journal as safe. Windows/POSIX crash, cancellation and cross-process
guarantees remain unverified.

Verification follow-up: on Windows with Python 3.14.10, the complete offline suite ran
outside the sandbox and reported 716 passed and 2 skipped (live providers disabled and
symlink creation unavailable). Strict mypy passed for 68 source files; Ruff lint and
format checks passed. A sandboxed in-process MCP client test stalled before server startup:
Python's asyncio event loop was blocked creating its internal socket pair. The identical
test passed outside the sandbox (1 passed), which supports an environment-specific
restriction rather than demonstrating an MCP lifecycle defect. This result does not
establish the missing deadline, worker termination, journal trust or cross-process guarantees.

The original RR-04 identifier in the historical audit below referred to out-of-range
GeoJSON coordinates reaching export. The collection-stage regression
`test_collect_geojson_rejects_out_of_range` now verifies rejection for that specific
input before export. The current RR-04 publishing and recovery work is a separate,
still-open reliability concern; the original regression does not prove all ingestion
routes or live provider data are safe.

### RR-04 cross-process and crash-review correction, 2026-12-01

**Confirmed gaps: RR-04 remains open.** The later review found that the prior description
overstated recovery: `_PUBLISH_LOCK` is process-local, so independent writers or recovery
can interleave. Different journal directories can also target the same external file. No
cross-process lock, acquisition timeout, or independent-process tests have been established.
The journal is first created after staging, so process death during staging can leave `.new`
files that journal recovery cannot identify. The journal uses atomic replacement but does not
fsync its file or containing directory; it must not be called durable against power loss.
Recovery trusts journal paths and does not establish their ownership or confinement before
acting on them. Abrupt process termination at publication and recovery boundaries remains
untested, and nonparticipating readers can see intermediate states. Do not rely on the
historical crash-recovery claims below until these gaps have been addressed and verified.

### RR-04 recoverable multi-file publishing, 2026-11-30

RR-04 **remains open**, but the previously confirmed mixed-version publishing defect is
fixed. `Workspace.publish_files` is the shared publication boundary. It fully stages each
declared file in its target directory, records a journal, moves pre-existing target
files to transaction-owned backups, installs replacements, and marks the journal committed
only after every replacement succeeds. A handled failure rolls back each target to its old
bytes; newly created targets are removed. A failed rollback leaves the journal and backups
for `recover_publish_transactions`, which every later publish in that journal directory runs
first. Cleanup removes only transaction-named artifacts and transaction-created empty target
directories, never unrelated files.

| Publishing route | Guarantee and evidence | Status / limitation |
|---|---|---|
| `Workspace.publish_files` | All files stage before destination mutation; tests inject failure at each staging and publication step, during rollback, after interruption recovery, on new destinations and with concurrent in-process writers. | **Verified** for handled Python exceptions in one process. No portable cross-process lock; external readers can observe an intermediate set; power loss and malformed journals are **Unverified**. |
| `engine.data.save` | Record/building GeoJSON and provenance are serialized before one transaction; the former strict expected failure is now a passing preservation test. | **Verified** for handled write failures. The declared files are consistent; unrelated legacy files in a caller-supplied folder are intentionally preserved. |
| `DatasetStore.commit` | Stage data, rejects and `dataset.json` are prepared before one transaction. A direct existing-dataset commit with an injected final replacement failure preserves every original file. | **Verified** for handled failures. Reserved-folder ownership is not inferred or deleted wholesale. |
| `stages.output._publish`, including `copy_to` | GeoJSON/CSV/report output and all requested external copies share one transaction; a copy failure restores old external copies and removes new internal output. | **Verified** for tested handled failures. Across unrelated filesystems, durability after a machine crash remains **Unverified**. |

This is a recoverable transaction rather than true multi-file filesystem atomicity. The
in-process lock serializes writers using this implementation; separate processes are not
coordinated. Readers that do not participate in the transaction can briefly observe a file
missing or replaced between swaps. Recovery after a process is killed is not yet verified.
Directory-entry durability and hardware/power-failure guarantees are not asserted.

Verification after the transaction change on Python 3.14.10: focused workspace,
stage-data, output-stage and MCP-tool coverage passed **153 tests** with **1 skipped**
(the Windows symlink restriction). The complete offline suite passed **710 tests** with
**2 skipped** (the opt-in live-provider suite and the Windows symlink restriction). Strict
mypy passed for 67 source files; Ruff lint and formatting passed; `git diff --check` passed.

### RR-04 direct serialization audit, 2026-11-30

RR-04 **remains open**. The statuses below cover the named routes and representations,
not every possible direct call. Earlier coercion can erase a boolean's original type.

| Route and input | CRS, validation and evidence | Status / limitations |
|---|---|---|
| `Record.to_feature` / `Record.from_feature` in `schemas.records`: typed records or raw feature mappings | WGS84 GeoJSON; shared recursive validation before output and before raw model coercion; record id appears in errors. Tests cover round trips, copied multipart invalid geometry and raw boolean, non-finite and out-of-range positions. | **Verified** for tested inputs. |
| `engine.data.building_feature`, `save`, `load`, `head`: footprints, records and persisted GeoJSON | WGS84; shared validation before output and before parsing stored features. Save validates all records before creating files; preview checks only its selected prefix. Tests cover copied invalid buildings and bad stored data. | **Verified** for tested inputs; preview is partial. |
| `stages.output` GeoJSON and CSV exports; MCP `quality.export_geo_dataset` | WGS84 records; shared validation occurs before publication; MCP loads persisted records then delegates to the stage. Tests cover valid exports and failed direct exports with no files. | **Verified** for tested routes; arbitrary custom stages remain **Unverified**. |
| MCP `DatasetStore.commit` | Prepares checked stage output, rejects and metadata, then publishes them as one recoverable transaction. | **Verified** for validation and injected handled I/O failures; cross-process and crash-durability limitations are recorded above. |
| `geo.shapes.to_shape`, `from_shape`, `record_shape`, `anchor`; generic model dumps and `Workspace.write_json` | Shape-only or CRS-agnostic conversion/encoding; raw values may have already been coerced. They are not checked geographic publishing boundaries. Projected coordinates are preserved. | **Intentionally shape-only**; callers must validate before geographic publication. |
| OSM `rounded`, `to_record`, `to_footprint` | Geographic Shapely and provider output; shared validation at conversion, with raw member checks earlier. | **Verified** for covered offline cases; live provider envelopes remain **Unverified**. |

The direct record and building GeoJSON helpers formerly emitted invalid copied or typed
geometry without a geographic check. They now reject it rather than change coordinates.
Raw boolean detection is possible only before a model or Shapely has coerced it. Live
provider envelopes and arbitrary lower-level publishing routes remain unverified.

Earlier verification before the transaction change on Python 3.14.10: the full offline suite
passed 698 tests with 2 skips (live services not enabled and Windows symlink creation
unavailable); the combined
coordinate audit, OSM and metric suites passed 119; release tests passed 9; MCP tool tests
passed 20. Strict mypy passed for 67 source files, Ruff lint and formatting passed, and
all four fixture pipelines succeeded. The CSV fixture rejected its one expected bad row.

### RR-04 direct geometry and provider follow-up, 2026-11-30

RR-04 **remains open**. Status applies only to the listed behavior; the offline tests do
not establish live-provider behavior. `test_coordinate_ingestion_audit.py` is the evidence
unless otherwise noted. Shape-only models still preserve out-of-range numeric input for audit.

| Route | Representation and boundary | Status, evidence and limitations |
|---|---|---|
| `geo.shapes.to_shape`, `from_shape`, `record_shape`, `anchor` | Raw dictionaries, models or Shapely; these conversions do not establish geographic bounds. | **Intentionally shape-only** for audit; `to_shape` retains 181 in `test_direct_resolve_rejects_copied_invalid_geometry`. `record_shape` may return `None` for unreadable/empty geometry. Direct callers must not assume range validation. |
| `geo.metric` haversine, distance, area, length, buffer, circle and projection | Public metric APIs take WGS84 longitude/latitude (`lon, lat`) or non-empty Shapely geometry in that CRS. `LocalProjection.inverse` alone accepts its own local planar-metre geometry, then checks its WGS84 result. | **Verified** by `test_metric_validation.py`: public metrics reject malformed, boolean, non-finite and out-of-range input at every geometry vertex without mutation. `haversine_m_unchecked`, `distance_m_unchecked` and `metres_to_degrees_unchecked` retain finite, range-agnostic calculations only for `validate.dataset` diagnostics; ordinary operational paths use checked APIs. Direct `geo.shapes` remains separately **Intentionally shape-only**. |
| `resolve.resolve` | Typed records, including `model_copy(update=...)`; raw source types may already be lost. | **Verified** for out-of-range typed geometry and raw boolean injected via copy; `test_direct_resolve_rejects_copied_invalid_geometry` and `test_direct_resolve_rejects_raw_boolean_inserted_by_model_copy`. |
| `BuildingIndex`, `near`, `match_record` | Typed footprints/records and Shapely points; bounds checked on the representation available. | **Verified** for out-of-range footprint, query point and match point by `test_direct_building_index_and_query_validate_geometry`; earlier coercion is unrecoverable. Other helper methods and mutation after index construction are **unverified**. |
| Spatial stages / direct spatial helpers | Stage entry points check record/reference geometry; low-level `reference_features`, indexing and Shapely operations may be called directly. | **Unverified** for direct helper calls; the earlier stage-specific tests remain applicable. |
| Serialization and exports | See the newer direct serialization audit above. | The newer route-specific statuses supersede this historical entry. |
| `model_copy(update=...)` | Pydantic copying can bypass model validation. | **Verified** that direct `resolve` rejects a raw boolean inserted in geometry; other consumers and update forms are **unverified**. |
| Nominatim envelopes and metadata | Search must be a list of objects, reverse must be an object; invalid coordinate/address/rank/reference fields cause provider errors. | **Verified** for mock malformed envelopes, address, rank, OSM reference, bounding boxes and explicit reverse error in `test_osm_providers.py` and audit tests; other metadata and live responses are **unverified**. |
| Overpass envelopes and relations | Non-object elements and invalid type/id are refused before caching. Unexpanded node/way and nested relation members, and mixed node/way non-polygon relations, cause an explicit error instead of partial geometry. | **Verified** by audit tests and existing provider mocks for the tested representations; live responses and unexpanded top-level geometry remain **unverified**. |
| OSM multipolygon reconstruction | Relation ways are assembled only through matching endpoints, with explicit checks for interior crossings, overlaps, T-junctions, disconnected paths, invalid rings, overlapping same-role rings and holes outside every outer. No `union_all`/`polygonize` line noding or `make_valid` repair is used to construct relation topology. | **Verified** by `test_intersecting_relation_segments_are_not_silently_repaired` and the OSM-provider topology tests for unordered split rings, holes, multiple outers, disconnected and malformed members. The former crossing-segment expected failure is now a passing regression. Live relation variants remain **unverified**. |

The point-of-entry checks do not reconstruct raw boolean types after Shapely or a permissive
model has already coerced them. A direct shape-only path remains intentionally distinct from
a provider-ingestion validity boundary. The former direct-metric and OSM crossing-segment
expected failures are now passing regression tests. RR-03 and its threat-model design were
not modified.

### RR-04 persisted previews and transformation review, 2026-11-30

`engine.data.save` validates all record and building geometries before creating or writing
stage files; invalid typed geometry is rejected with its id. Direct `Record`/geometry model
construction remains shape-only for numeric out-of-range values, allowing in-memory audit.
`engine.data.load` is the full-validation path for persisted features and reports the offending
id. A bounded `head` now returns a distinct `StagePreview`, never a `StageData`, carrying
`validation="partial"` and the number inspected. Even an empty or apparently complete sample
is conservatively partial. Alternate-layout fallback loads and validates the whole file but
still returns a partial preview wrapper; its count reports all items actually inspected.
This is an internal Python API change: `head`, `Runner.output(limit=...)` and
`DatasetStore.load(limit=...)` now return `StagePreview`; explicit `.data` access is required.
`get_pipeline_results` adds `preview_validation` and `preview_inspected` to each stage output.
No persisted file format changed. `test_stage_data.py`, `test_coordinate_ingestion_audit.py`
and `test_pipelines.py` cover save, full load, partial preview and metadata.

| Direct transformation route | Boundary and status |
|---|---|
| Normalize, combine, deduplicate stages | **Verified** for typed invalid inputs by `test_direct_transformation_stages_reject_invalid_geometry`; already-coerced types cannot be recovered. |
| Spatial match and nearby/within/measure stages | Shared checks run before conversion of primary and reference geometry. **Verified** for invalid measure and spatial-reference cases by the same test; remaining geometry variants are **unverified**. |
| CSV/GeoJSON export stages | Shared geometry validation runs before publishing. **Verified** for the invalid GeoJSON case in `test_invalid_geometry_stays_auditable_but_cannot_be_exported`; other formats and direct helper calls are **unverified**. |
| `Record`, geometry models and validation stage | **Intentionally shape-only** for numeric out-of-range data. Direct in-memory validation can report it; source booleans are rejected before model conversion. |
| Direct `geo.shapes`, metric, `resolve.resolve`, building-index and low-level spatial helpers | **Unverified:** these accept typed models or already-coerced Shapely objects without a universal raw boundary. Raw source types cannot be recovered after coercion. |
| Provider metadata and unexpanded OSM relation references | **Unverified**; the earlier provider-specific audit still applies. |

RR-04 remains open: direct lower-level routes and provider metadata have not been fully
verified, and the wrapper cannot prevent a caller deliberately extracting `.data` and treating
the sample as a full dataset. A full load validates the file at the instant it is read, not
against later mutation. RR-03 is unchanged.

### RR-04 provider and direct-library bypass audit, 2026-11-29

This table supersedes the older historical inventory below; RR-04 **remains open**. A
`Verified` status is limited to the specific behavior and tests named, not the entire API.

| Entry point | Raw input and validation boundary | Status and evidence / remaining limitation |
|---|---|---|
| OSM node and way (`element_shape`) | Raw numeric pairs checked by `validate_position` before Shapely. | **Verified** for boundary, boolean, non-finite, out-of-range and short-way cases in `test_coordinate_ingestion_audit.py`; absent geometry remains no geometry. |
| OSM relation members (`element_shape`) | All supplied node coordinates and way geometry checked before selecting the rendered geometry; one-sided node coordinates fail. Nested relation geometry is refused. | **Verified** for malformed/invalid members mixed with valid ways in `test_coordinate_ingestion_audit.py`. Members lacking geometry and relation references without expanded geometry remain ignored; unsupported nested relation representations are **unverified**. |
| Direct OSM `rounded` / record and footprint construction | Shapely mapping is checked before precision rounding. | **Verified** for an out-of-range Shapely point and direct record/footprint polygon cases in the audit tests; raw booleans already coerced by the caller's Shapely object cannot be recovered. Other geometry variants are **unverified**. |
| Overpass features and buildings | `_shapes` invokes OSM parsing before region filtering; invalid geometry becomes a provider error. | **Verified** for a mixed valid/invalid relation via `_shapes` in the audit tests. Whole remote responses and malformed non-geometry metadata are **unverified**. |
| Nominatim `candidate` / bounding boxes | Boolean fields rejected before float conversion; numeric strings are parsed then range/finite checked. Missing geometry on an explicit error response is allowed; missing candidate fields fail. | **Verified** for missing, reversed, boolean, non-finite and out-of-range samples in the audit tests. The full range of malformed provider metadata is **unverified**. |
| Inline records, JSON/GeoJSON, CSV and MCP import | Inline and JSON/GeoJSON geometries use shared raw checks before model validation; CSV parses numeric text then checks finite bounds. | **Verified** for the cases in `test_stages.py`; malformed feature container/metadata combinations and all MCP wiring are **unverified**. Null geometry is intentionally permitted. |
| Fixture features/buildings and MCP provider tools | Synthetic fixture objects go through collection-stage validation; MCP tools delegate to stages. | **Verified** for mixed invalid provider features/buildings in `test_stages.py`; direct custom-provider objects may already have lost raw types before the stage sees them. |
| Direct `Record`, geometry and footprint models | Models validate geometry shape and finite numbers, not geographic ranges. Coordinate booleans are rejected; other coercions may occur. | **Intentionally shape-only** for numeric out-of-range data so direct validation/audit can inspect it; not a lossless raw-source container. Test evidence: `test_invalid_numeric_geometry_can_still_be_constructed_for_audit`. |
| `engine.data.save`, `load` and `head` | `save` accepts typed data without range checks; `load` checks every stored geometry; streaming `head` checks only features read. | **Confirmed gap** for storage of invalid geometry and partial preview: `test_preview_checks_only_read_features` shows a malformed later feature can be persisted and not reported by a shorter preview. Full load and a longer preview reject it. |
| Normalize, combine, deduplicate, export stages | Shared checks run on typed geometry before these stage operations. | **Verified** for normalization and export cases in audit/stage tests. Direct lower-level functions, other spatial transformations and `model_copy(update=...)` can bypass validation and are **unverified**. |
| Direct Shapely conversion / matching and geocoding helpers | Some helpers accept already constructed shapes or models. | **Confirmed gap:** original source types are unrecoverable after caller coercion; no universal raw boundary applies to direct calls. Further entry-point-by-entry-point validation and tests are needed. |

Malformed members with no coordinate or geometry payload are not treated as fabricated
coordinates; incomplete or malformed *supplied* coordinates cause a provider error rather
than partial output. Existing stored files are never rewritten by these checks.

> **Later RR-04 update, 2026-11-29:** `geo.coordinates` now provides shared position and
> recursive geometry checks. Inline and JSON/GeoJSON collection use it before coercion;
> OSM nodes, ways and relation members use it before Shapely conversion; Nominatim validates
> converted numeric strings, rejecting booleans and invalid bounds; feature and building
> collection rejects invalid provider geometries; stored record/building reads and previews
> detect invalid geometry; normalization, combination, deduplication and export reject it.
> Invalid numeric geometries can still be constructed with the shape-only models for direct
> audit; booleans are rejected rather than coerced. Invalid persisted geometries cannot be
> loaded through the normal stage-data API; the original files remain available for inspection.
> Preview validates only the items read. The six expected-failure cases described below now
> pass normally. Additional tests cover Nominatim, mixed provider results, persisted reads,
> and direct audit/export. The offline suite passed 612 tests with 2 skips. RR-04 remains
> open: direct library calls and all provider-specific and malformed input routes have not
> been exhaustively verified. RR-03 is unchanged and remains open.

> **Follow-up, 2026-11-29 — RR-03 and RR-04 remain open.** The current
> `collect.records` and JSON/GeoJSON file ingestion paths reject out-of-range positions,
> non-numeric or boolean ordinates, non-finite numbers, empty coordinate arrays and invalid
> position dimensions before model coercion. Coverage includes nested collections and mixed
> feature collections. Provider adapters and all alternate entry points have not yet been
> demonstrated to enforce the same rules, so this is not closure of RR-04.
>
> RR-03 still has no total deadline. The synchronous resolver uses `socket.getaddrinfo`,
> which cannot be reliably interrupted by abandoning a thread. A candidate architecture is
> a bounded child process per guarded fetch, with a single deadline spanning robots, DNS,
> redirects and the body; the parent must terminate and join on timeout or cancellation,
> preserve guarded resolution and limit concurrency, and test process and socket cleanup on
> all supported platforms. This proposal has not been implemented or validated.

### RR-04 ingestion audit, 2026-11-29

| Entry path | Boundary and remaining gap |
|---|---|
| Inline `collect.records`, MCP `create_dataset(records=...)` | The collection stage checks raw geometry before `Record.model_validate`; null geometry is allowed. Invalid positions are rejected per record. |
| CSV `collect.file` and MCP file/source import | `_point` parses text, rejects missing halves, non-finite and out-of-range coordinates. Empty coordinate fields remain unresolved. |
| JSON records and GeoJSON features / collections | `collect.file` uses the same raw geometry check for records and features, with per-item rejects. Carried v1 features follow the feature path. |
| Overpass feature and building results | `osm.element_shape` converts values with `float` before model validation; it accepts out-of-range positions and boolean values. Shape-only models and collection stages do not add range checks. Region filtering is not a validation guarantee. |
| Nominatim geocoding and reverse geocoding | `candidate` converts response fields to float, then `GeocodeCandidate` enforces longitude/latitude bounds and finite values; booleans can be converted to numbers before that boundary. Malformed candidates may fail the provider call. |
| Fixture provider | Synthetic built-in shapes are constructed in code and go through the same shape-only record/footprint models; they are not arbitrary external input. |
| MCP feature and footprint tools | Delegate to `collect.features` and `collect.buildings`, so they inherit the provider-output gap. Direct geocoding returns provider candidates. |
| Persisted stage data, direct library `Record` / `BuildingFootprint` | `engine.data.load` and model constructors validate shape and finite ordinates, not geographic range; models can coerce booleans. Imported or tampered stored data can therefore bypass collection checks. |
| Normalization, combine, deduplication, matching | These consume existing records, round/copy or transfer geometry; they do not establish a range boundary. Rounding can make an invalid near-boundary value appear valid. |

Strict expected-failure tests in `test_coordinate_ingestion_audit.py` document OSM node and
way range/non-finite/boolean gaps, model boolean coercion and normalization of an invalid
record. They are known gaps, not passed validation. RR-04 remains open pending a decision
on shared boundaries and error handling, plus provider, persisted-data and downstream tests.

**Scope.** This repository as it stands on 2026-11-27: commit `86432a7` plus the uncommitted work of Phases A, A2 and B and the GP-16 follow-up (46 modified and 2 deleted files, and 6 new ones). The release under review is the first one, planned as `0.1.0`; every part still says `0.1.0.dev0`.

**Method.** The audit was read-only. No source, test, configuration, dependency or existing document was changed, nothing was installed into the project or the system, and nothing was committed, pushed or published. This report is the only file added. Probes, benchmarks, throwaway environments and the evaluation runs all lived in a scratch folder outside the repository, and the repository's files were fingerprinted (SHA-256) before and after to confirm it. Every result below was produced in this audit unless it says otherwise. **Verified** means a command or probe was run and its output read; **hypothesis** means reasoned from the code but not run.

**Machine.** Intel Core i7-1255U (10 cores, 12 threads), 15.7 GB RAM (1.3 GB free when measuring started; other applications were open), NVMe SSD, Windows 11 Home 10.0.26300 (64-bit), Python 3.14.2, uv 0.11.23. Python 3.12 and 3.13, Linux and macOS were not available locally.

---

## 1. Verdict

**READY WITH LIMITATIONS.** The code has no P0 or P1 defect. The release itself is still gated on three steps that only you can take.

- **The code is in releasable shape for a pre-alpha `0.1.0`.**
  - All automated checks pass, and the packages build and install cleanly.
  - The four example pipelines give the same results as after Phase B.
  - The MCP server negotiates every current protocol version.
  - Five agent evaluation runs passed all 38 of their assertions.
  - No dependency has a known vulnerability.
- **Two P2 defects should be fixed, or at least documented, before publishing.** Both are small.
  - **RR-03:** the fetch "30-second" limit applies per read, not to the whole download, which `SECURITY.md` itself counts as a vulnerability class.
  - **RR-04:** a GeoJSON input with an out-of-range coordinate is accepted, and its GeoJSON export then fails with an `internal` error.
- **The release is gated on three steps** (RR-01, RR-02, RR-05):
  - commit the candidate and see CI pass on every OS and Python version;
  - run the live provider tests from a network that reaches Overpass, or explicitly accept the existing README limitation instead;
  - enable private vulnerability reporting on GitHub.
- **Known limitations remain** (section 9), all P3 or product scope: antimeridian handling, thread growth after cancelled calls (GP-24), validator defaults, and skill evaluations that do not yet separate the skill from a capable agent without it.

## 2. Verification numbers

| Check | Exact command (from the repository root unless noted) | Result |
|---|---|---|
| Test suite | `.venv/Scripts/python.exe -m pytest -p no:cacheprovider -q` | **572 passed, 2 skipped** in 69.2 s. Skipped: the opt-in live tests (`tests/live`) and `test_workspace.py:62` (symbolic links are not permitted on this machine). |
| Test suite, fresh copy | `uv sync --locked --offline` then `uv run --offline pytest -p no:cacheprovider -q`, in a copy of the working tree made from `git ls-files --cached --others --exclude-standard` | **572 passed, 2 skipped** (142 s; it ran alongside other work, so the time is not comparable) |
| Lint | `.venv/Scripts/ruff.exe check --no-cache .` (ruff 0.17.6) | All checks passed |
| Format | `.venv/Scripts/ruff.exe format --check --no-cache .` | 146 files already formatted |
| Types | `.venv/Scripts/python.exe -m mypy` (mypy 2.4.1, `strict = true`, pydantic plugin) | No issues found in 66 source files |
| Example pipelines | `geoproduct --workspace <scratch> --allow examples/data --json run examples/pipelines/<name>.yaml`, for all four (`csv-enrich` with `--param file=examples/data/sample-facilities.csv`) | **4 of 4 succeeded.** Every stage's status and counts are identical to the snapshot taken after Phase B. |
| Skill evaluations | 5 agent runs, three workflows (section 7) | **38 of 38 assertions passed** (8, 8, 8, 7, 7) |
| Release checks | `tests/release` (in the suite): versions agree, licence files, documentation links, README counts, private-name check, actions pinned to commits | Passed (part of the 572) |
| Dependency vulnerabilities | OSV.dev `querybatch`, sending only the names and versions of the 48 PyPI packages pinned in `uv.lock` | **0 known vulnerabilities** (2026-11-27) |
| Secrets | Pattern scan of every file git would ship, for AWS, GitHub, Slack, Google and OpenAI-style keys and private-key blocks | 0 matches |
| Build | `uv build --all-packages --offline --out-dir <scratch>/dist`, then `.venv/Scripts/python.exe .github/scripts/check_dist.py <scratch>/dist` | 2 wheels and 2 sdists. `ok: geoproduct_core 0.1.0.dev0, geoproduct_mcp 0.1.0.dev0` |
| Clean install | `uv venv --offline --python 3.14 <scratch>/venv`, `uv pip install --offline --python <venv> <dist>/*.whl`; then, from a folder outside the repository, `geoproduct-mcp --help` and `geoproduct --workspace <scratch>/ws run examples/pipelines/hospitals.yaml` | Installed (35 distributions, no pip needed). Both commands succeeded. |
| README quick start | `uv sync --locked --offline` and `uv run --offline geoproduct run examples/pipelines/hospitals.yaml` in the fresh copy | Succeeded. The sync took 20 s from the uv cache. |
| MCP protocol | Raw JSON-RPC over stdio against `geoproduct-mcp` (section 4) | 5 negotiations, every listing, 7 error cases: as expected, apart from RR-08 and RR-09 |
| HTTP transport | The Phase B real-socket probe: server on `127.0.0.2`, forged `Host` and `Origin` headers | 421 (foreign Host), 403 (foreign Origin), 200, 200, as accepted in Phase B |
| Fingerprint | SHA-256 of every file git can see, before and after the audit | Only this report differs (section 11) |

**Not run, and why:**
- **The live provider tests** (`GEOPRODUCT_LIVE_TESTS=1`): they need your approval, and no Overpass instance is reachable from this machine's network.
- **Python 3.12 and 3.13, Linux and macOS:** they are not installed here. CI covers them, but its last run was on `86432a7`, which predates all of Phases A and B.
- **The official `skills-ref validate`:** it could not be downloaded here.
- **Native MCP clients** (Claude Desktop, Cursor, MCP Inspector): not available in this environment. The official Python SDK client and raw JSON-RPC stood in for them.
- **A `git clone` from GitHub:** GitHub has only `86432a7`. A copy of the working tree, installed offline from the uv cache, stood in for it.

## 3. Security

### Verified controls

| Area | What was checked | Result |
|---|---|---|
| SSRF address policy | `is_public` on 39 addresses: IPv4 private, loopback, link-local, CGNAT, documentation, benchmarking, reserved, broadcast and multicast; IPv6 loopback, unspecified, link-local with zone, ULA, documentation, multicast, IPv4-mapped, NAT64 (`64:ff9b::/96` and the local-use `64:ff9b:1::/48`), IPv4-compatible, 6to4 and Teredo | All refused except the public ones (8.8.8.8, 1.1.1.1, `2606:4700:4700::1111`, `::ffff:8.8.8.8`, `64:ff9b::808:808`) and the one gap in RR-07 |
| Numeric host spellings | `127.1`, `2130706433`, `0x7f000001`, `0177.0.0.1`, `0`, `localhost`, `[::1]` and `::1` passed to the guarded connector | `localhost` and both `::1` forms were refused by policy. Windows' resolver cannot resolve the numeric forms, so they fail as unreachable. On Linux, glibc resolves them to 127.0.0.1, which the policy refuses: that is a hypothesis, not run here. |
| URL checks | `file:`, `ftp:`, `gopher:`, `data:`, a URL with no host, and user-info forms (`user:pw@`, `example.org@127.0.0.1`) | All refused |
| DNS rebinding and redirects | Code review of `fetch.py`, plus the existing tests | The host is resolved when the connection is made, every address is checked, and the connection goes to a checked address. Redirects pass the same connector and are checked again. Proxies from the environment are ignored. |
| Time limit | A local server dripping one byte every 0.4 s, with `timeout_s=1.0` and an unguarded transport so loopback was allowed | **The fetch finished after 4.42 s.** The limit applies per read (RR-03). |
| Paths | Code review of `Workspace.path` and `user_path`; an MCP call with `file: "../../../../Windows/win.ini"` | Refused with `path_not_allowed`. `resolve()` follows links before the check. Exports never replace a file with different content unless `overwrite: true`. |
| HTTP transport | Bind to non-loopback hosts (existing test); Host and Origin (probe above) | Exits with code 2 for any non-loopback host. Forged Host gets 421, forged Origin gets 403. |
| Secrets | Variable inventory; where the User-Agent flows; scan | The toolkit needs no secrets. The User-Agent goes only into request headers and the `robots.txt` check, never into records, provenance or logs. The scan found nothing. |
| Error exposure | The failing export in RR-04, and seven error cases over MCP | The client receives `internal: Unexpected ValidationError.` with a hint. The traceback goes only to the server's stderr log. Toolkit errors carry `code`, `message`, `retryable` and `details` (the caller's own values). |
| Dependencies and supply chain | OSV query; `uv.lock`; the CI workflow; package metadata | 0 known vulnerabilities. CI installs with `uv sync --locked` and pins actions to commit SHAs (a release test enforces this). Dependabot is active: one open pull request moves `uv_build` from `<0.12` to `<0.14`. `httpx2` and `httpcore2` are the pydantic-maintained fork that the MCP SDK itself requires. |

### Exploitable issues

- **RR-03, fetch duration is unbounded (P2): availability only.**
  - **The attack:** an attacker who can get the agent to fetch their URL can keep `fetch_source_data` busy for as long as the server keeps sending a byte within each 30 s window. That is plausible through prompt injection in a page the agent reads.
  - **The impact:** the tool call hangs and holds a worker thread. Cancelling the call does not stop that thread (GP-24 and RR-06).
  - **What it cannot do:** it does not read or write data, and the 20 MB size cap still holds.
  - `SECURITY.md` lists "bypassing … the size or time limits" as a vulnerability. `docs/configuration.md` says fetching "stops at … 30 seconds".

### Theoretical issues

- **RR-07, IPv4-translated addresses (P3).** `::ffff:0:a00:1` (the RFC 2765 SIIT form of 10.0.0.1) is judged public. Reaching 10.0.0.1 through it needs two things: a network with a stateless translator for `::ffff:0:0/96`, and an attacker-controlled AAAA record. This was not demonstrated.
- **Decompression before the size check (hypothesis).** `httpx2` decodes each received chunk before the 20 MB check runs. A small, highly compressed chunk could therefore expand beyond the cap in memory once. The expansion is bounded by one chunk times the compression ratio. Not tested.
- **Path check to use (hypothesis).** A path is resolved and checked, then used. Racing that gap needs a local attacker who can already write inside an allowed folder.
- **Untrusted content in the agent's context.** Fetched pages and provider data come back as tool output, which is the usual indirect prompt-injection path. The server never executes such content; the skill's ground rules tell the agent to treat it as data.

### Not tested

- Windows alternate data streams (`file.csv:stream`) and device names (`NUL`, `CON`) inside allowed folders.
- The symbolic-link refusal: its test is skipped on this machine and runs only in CI on Linux and macOS.
- Any fuzzing.

## 4. MCP interoperability

**SDK.** `mcp` 2.3.0 (`mcp-types` 2.3.0). The server is `geoproduct` `0.1.0.dev0`, title "GeoProduct Engineer". It offers tools, prompts and resources, none with `listChanged`, and 486 characters of instructions.

**Protocol versions** (raw `initialize` over stdio):

| Asked | Answered |
|---|---|
| `2024-11-05` | `2024-11-05` |
| `2025-03-26` | `2025-03-26` |
| `2025-06-18` | `2025-06-18` |
| `2025-11-25` | `2025-11-25` |
| `1999-01-01` (unknown) | `2025-11-25` (latest; the client decides) |

**Discovery.**
- `tools/list` returns 21 tools in **102,335 bytes**.
- Every tool has an input schema, an output schema and annotations.
- The largest input schemas are `validate_dataset` (4,882 bytes), `geocode_records` (4,082) and `create_dataset` (4,023). Descriptions total 3,730 characters.
- `prompts/list` returns 2 prompts, `resources/list` 3 resources (`guide`, `stages`, `providers`) and `resources/templates/list` 3 templates (`schema`, `run`, `dataset`).

**Invocation and errors.**

| Case | Answer |
|---|---|
| Unknown tool | `isError` result, "Unknown tool: no_such_tool". This is the SDK's behaviour; the specification also allows a JSON-RPC error. |
| Wrong argument type, missing required argument | `isError` result whose text is a raw pydantic message with an `errors.pydantic.dev` link, and **no `structuredContent`** (RR-09) |
| Unknown dataset, plus an unknown argument `bogus` | A structured `not_found` error. **The unknown argument was silently ignored** (RR-08). |
| Path outside the allowed folders | A structured `path_not_allowed` error |
| Unknown method | JSON-RPC `-32601 Method not found` |
| A malformed JSON line, then `ping` | The server survived and answered the ping |

**Structured results.** All 18 calls made by the evaluation runs over Streamable HTTP succeeded, with structured content (0 server errors).

**Long operations and cancellation.**
- Pipelines run in the background, with status, progress and cancellation (covered by the suite).
- A cancelled tool call ends at once and stores nothing (Phase B, GP-07).
- **Measured in this audit:** the worker thread is abandoned, not stopped. The thread-pool limiter's token is released at once, so new calls are not blocked. Instead, threads accumulate: 40 more for each batch of 40 cancelled calls still blocked, reaching **161 live threads after 4 cycles** (RR-06).
- With 45 blocking calls that are not cancelled, a quick call waited **2.5 s** for a free token, which is the expected behaviour of a 40-token pool.

**Client compatibility.**
- **Verified with:** the official Python SDK `Client` over Streamable HTTP (the evaluation shim and the suite's in-process tests), and raw JSON-RPC over stdio.
- **Not run in this audit:** Claude Desktop, Claude Code, Cursor and MCP Inspector.

**Information exposure.**
- `geoproduct://providers` names settings, never their values.
- Errors echo the caller's own identifiers and paths, never server paths outside the workspace.
- Internal errors carry a generic message.

**Annotations.**
- The read-only tools say so, and the network tools set `openWorldHint`.
- `cancel_geo_pipeline` is the only idempotent one.
- `export_geo_dataset` is marked non-destructive, although `overwrite: true` replaces files (RR-15).

## 5. Installation and documentation

**What was verified.**
- The README's quick start works on a fresh copy of the working tree, using an offline `uv sync --locked`, and the wheels run outside the source tree. This is the CI `package` job's check, repeated locally.
- Both wheels and sdists:
  - carry `LICENSE` and `NOTICE`;
  - declare `License-Expression: Apache-2.0`;
  - ship `py.typed` and no tests.
- `geoproduct-mcp` pins `geoproduct-core==0.1.0.dev0`, and `tests/release` checks that every version agrees.
- The skill's two helper scripts use only the standard library. `check_dataset.py` ran with a bare Python 3.14 that has no GeoProduct installed, and found the 7 issues in the audit test file.

**Clean setup.**

| Path | Status |
|---|---|
| Install from scratch | Works from a checkout (`uv sync`). `uvx geoproduct-mcp` works only after PyPI publishing (GP-15). The package README, which becomes the PyPI page, already uses `uvx` and is correct from then on. |
| Configure providers | Documented in `docs/configuration.md` and `.env.example`. `fixture` needs nothing. Without `GEOPRODUCT_USER_AGENT`, `geoproduct://providers` reports Nominatim and Overpass as `configured: false`, and both evaluation agents noticed this and said so. |
| Start the server, connect an agent | Verified with stdio and HTTP (SDK client). Native desktop clients not tested here. |
| Skill on its own, without MCP | The skill's mode table documents CLI mode (no `register_source` or `fetch_source_data`) and method-only mode. The scripts run without the toolkit. |
| MCP without the skill | Protocol probes and the suite only; no agent ran with the server and without the skill. |

**Gaps.**
- **No troubleshooting section** anywhere (RR-14), for example for an unreachable Overpass, `configured: false`, Windows path quoting, or `uv` not found by a desktop client. The last of these is a common setup problem but was not tested here.
- **Windows notes live only in `docs/configuration.md`.** These are forward slashes in JSON paths, and `;` between allowed folders. The README shows POSIX paths only.
- **`copy_to` is described as a folder in the stage docs.** The skill's tool table says only "inside the workspace or an allowed folder", and an evaluation agent passed a file name (RR-13).
- **Documentation quality is otherwise high:**
  - architecture, decisions, configuration, security policy, releasing, evaluations and the changelog are current with Phase B;
  - the README's tool, prompt and stage lists are checked against the code by a release test;
  - Limitations are stated plainly: Overpass live untested, single user, scale and evaluation limits.

**Versioning and packaging.**
- `0.1.0.dev0` everywhere, and `CHANGELOG.md` has an `[Unreleased]` section for `0.1.0`.
- `docs/releasing.md` defines SemVer before and after 1.0, a separate data-contract version (`geoproduct/v1`) and an 11-step manual release.

## 6. Resource efficiency

**Method.**
- **Data:** a synthetic CSV of N rows in a 20 km × 20 km box (seed 7). A third of the names repeat, and 10% of rows are a near copy (same name, about 10 m away) of an earlier row.
- **Pipeline:** `collect.file` → `normalize.records` → `resolve.deduplicate` → `validate.dataset` → `export.geojson`, run in-process through `geoproduct.cli.main`.
- **Measurements:**
  - stage times come from `run.json`;
  - peak working set comes from Windows `GetProcessMemoryInfo`;
  - `head(5)` is compared with a full load of the deduplicated stage.
- **Runs:** 1k and 10k rows three times each, 50k once. They ran after all agent runs had finished.
- **Caveat:** the first two runs of the session, before the memory counter worked, were up to 2.6 times slower (4.99 s for 1k, 19.3 s for 10k). Treat the figures as indicative for this laptop.

| Rows | Runs | Pipeline (s) | Deduplicate (s) | Validate (s) | Export (s) | Peak working set (MB) | Stage outputs on disk (MB) | `head(5)` (ms) | Full load (ms) |
|---:|---:|---|---|---|---|---|---:|---|---|
| 1,000 | 3 | 1.75–1.89 | 0.42–0.52 | 0.14–0.16 | 0.26–0.28 | 75–77 | 2.7 | 0.5–0.9 | 19–25 |
| 10,000 | 3 | 7.42–8.27 | 3.40–3.65 | 1.04–1.33 | 0.64–0.75 | 175–177 | 25.8 | 0.4–0.5 | 256–263 |
| 50,000 | 1 | 47.89 | 32.45 | 5.86 | 2.56 | 627 | 130.1 | 0.7 | 1,216 |

**Observations (measured):**
- **Deduplication dominates and grows faster than linearly.** From 10k to 50k rows (5×), its time grew about 9×. 100,000 rows, the default stage limit, was not measured.
- **Memory grows roughly linearly,** at about 11 MB per 1,000 records at 50k. That is consistent with the documented in-memory design.
- **Checkpoints write a full copy of each records stage.** For 50k rows, a 2.2 MB CSV became 130 MB of stage outputs, about 58×. Nothing prunes them yet (GP-08).
- **`head(5)` stays under 1 ms at every size,** so GP-09 holds. A full load takes 1.2 s at 50k.
- **Imports:**
  - `import geoproduct_mcp.server` takes 2.41–2.57 s, of which the `mcp` SDK accounts for about 1.4 s (`-X importtime`);
  - a stdio server answers `initialize` 2.4–2.9 s after it starts;
  - `import geoproduct.cli` takes 0.57–1.25 s.
- **HTTP caching and duplicate requests** were not measured: the audit made no live requests. The suite covers the cache and its refusal to cache partial Overpass answers (GP-01).

## 7. Skill only versus Skill + MCP

**Design.**
- **Workflows:** w1, no Skill, MCP or toolkit (general tools and Python's standard library); w2, the Skill plus the toolkit through its CLI, without MCP; w3, the Skill plus the toolkit through the MCP server only.
- **Tasks:** two, with identical inputs per task.
  - **`audit-facility-csv`:** the skill's evaluation case, an 11-row CSV with 8 planted problems. All three workflows ran it.
  - **`sample-town-hospitals`:** a tool-neutral wording of the hospitals case, over the offline demo town. Only w2 and w3 ran it, because w1 has no way to reach the demo data.
- **Runs:**
  - Each run was a fresh Opus 5.5 subagent, briefed from `docs/evaluations.md`'s template with a workflow paragraph added.
  - The w3 runs called a dedicated `geoproduct-mcp --http` server through a small SDK-based command-line client that logged every call.
  - Graders were the cases' own assertions, checked by a script on the GeoJSON and by phrases confirmed in the reports, which were read in full.

| Task | Workflow | Assertions | Tokens | Time (s) | Agent tool uses | MCP operations (errors) | Toolkit external requests |
|---|---|---|---:|---:|---:|---|---|
| Audit CSV | w1 none | **8/8** | 74,594 | 117.5 | 6 | — | — |
| Audit CSV | w2 Skill + CLI | **8/8** | 111,149 | 257.5 | 19 | — | 0 (no User-Agent configured) |
| Audit CSV | w3 Skill + MCP | **8/8** | 117,544 | 292.5 | 21 | 4 (0) | 0 (providers `configured: false`) |
| Hospitals | w2 Skill + CLI | **7/7** | 149,914 | 317.3 | 24 | — | 0 (fixture) |
| Hospitals | w3 Skill + MCP | **7/7** | 161,015 | 484.5 | 32 | 14 (0) | 0 (fixture) |

Tokens, time and tool uses are measured, from the task notifications. MCP operations are measured, from the client's log: 1 listing and 3 tool calls; then 1 listing, 1 resource read and 12 tool calls. The facilities CSV was byte-identical after every run (SHA-256 `0036191b…b30b7`).

**Findings.**
- **Correctness was the same in every workflow.**
  - All three audit runs found the same 8 problems and labelled corrections as unconfirmed.
  - Both hospital runs kept the two "Sample General" records apart, gave the same match statuses (exact 2, probable 1, ambiguous 1, none 1) and the same confidence scores.
  - Their GeoJSON files have the same 5 records, the same content and the same size (8,223 bytes). Across the CLI and MCP interfaces the result was reproducible.
- **Cost rises with the toolkit.**
  - On the audit task, w2 used 49% more tokens and 2.2 times the time of w1. w3 used 58% more tokens and 2.5 times the time.
  - On the hospitals task, w3 used 7% more tokens and 53% more time than w2. Its extra steps were a `register_source` call, two export attempts, and two argument files whose Windows backslashes broke JSON quoting in the client, before the request reached the server.
- **What the toolkit added was traceability, not more findings.**
  - w2 and w3 delivered dataset and run identifiers, a quality score (0.60 on the audit) and stored reports.
  - Both reported toolkit limitations themselves:
    - the default 5 km outlier distance flags 2 points inside the 22 × 17 km district;
    - the validator has no precision or lon/lat-swap check, though the skill's helper script has both (RR-12).
  - w3 recovered from a `copy_to` misunderstanding: it gave a file name and got a folder (RR-13).
- **Error recovery.** w1 and w2 had nothing to recover from. w3's errors were all on the client side or from misused parameters; there were 0 server errors.

**How far the comparison holds.**
- **One run per configuration,** so no variance is known, and a 38/38 pass rate cannot separate the workflows.
- **The assertions do not discriminate.** The no-skill baseline passes the audit case at 64% of the tokens and 46% of the time, which repeats the finding of Stage E and of GP-13. **This audit cannot support a claim that the skill improves correctness.** What it supports is that the skill and toolkit produce traceable, reproducible outputs at a higher cost.
- **Workflows were separated by instruction only.** Agents were told not to read the repository (w1) or use the other interface; the w1 agent reported that it did not.
- **w3 is not a native MCP connection.** Its client fetched tool definitions on demand (and cut them at 40,000 characters, so one agent read `validate_dataset`'s parameters from the skill's reference instead). A native client would put the whole 102 KB `tools/list` into the model's context: roughly 25,000 tokens at 4 characters per token. That figure is an estimate, not measured. w3's token figures therefore understate a native setup.
- **No agent ran "MCP without the Skill" or "the Skill without any toolkit".**

## 8. Prioritised findings and blockers

Severity:
- **P0:** exploitable security flaw or data loss on a normal path.
- **P1:** a correctness defect on a main path, or a release gate that is not met.
- **P2:** a documented guarantee that does not hold, or a failure on a plausible input.
- **P3:** hardening, edge cases, usability.

"Blocks" means it must be resolved, or explicitly accepted by you, before tagging `0.1.0`.

| ID | Sev. | Blocks | Finding |
|---|---|---|---|
| RR-01 | P1 | **Yes** | The release candidate is uncommitted, and CI has never run on it |
| RR-02 | P1 | **Yes, unless waived** | The live provider tests have not run against this candidate; live Overpass has never passed |
| RR-03 | P2 | No; fix or correct the docs first | The fetch time limit is per read, not per download |
| RR-04 | P2 | No; fix recommended | A GeoJSON input with out-of-range coordinates is accepted, and its export fails with `internal` |
| RR-05 | P2 | **Yes** (one-time setting) | Private vulnerability reporting is not confirmed enabled |
| RR-06 | P3 | No | GP-24, measured: cancelled calls grow the thread count, rather than exhaust the pool |
| RR-07 | P3 | No | IPv4-translated `::ffff:0:0/96` addresses are not unwrapped |
| RR-08 | P3 | No | Unknown tool arguments are ignored silently |
| RR-09 | P3 | No | Argument-validation errors are unstructured |
| RR-10 | P3 | No | `tools/list` is 102 KB |
| RR-11 | P3 | No | Antimeridian: deduplication, outliers and manifest bbox (GP-11, widened) |
| RR-12 | P3 | No | Validator defaults and gaps found by the evaluations |
| RR-13 | P3 | No | `copy_to` wording |
| RR-14 | P3 | No | No troubleshooting guide; Windows notes scattered |
| RR-15 | P3 | No | `export_geo_dataset` annotated as non-destructive |
| RR-16 | P3 | No | Skill evaluations still do not discriminate (GP-13) |

### RR-01: the candidate is uncommitted, and CI has never run it (P1, blocks)

- **Evidence:** `git status` shows 46 modified, 2 deleted and 6 untracked files besides this report: Phases A, A2 and B and the GP-16 follow-up. The last CI run (CI #3, `86432a7`) passed on 2026-11-23.
- **Impact:** the code being released has passed only on Windows with Python 3.14. Python 3.12 and 3.13, Linux, macOS and the `package` job have not run on it.
- **Fix:** commit and push when you choose to, then confirm that every CI job passes.

### RR-02: live provider tests not run for this candidate (P1, blocks unless waived)

- **Evidence:**
  - the Nominatim live tests last passed on 2026-11-22;
  - `providers/http.py` and `providers/overpass.py` changed afterwards, in Phases A and B (GP-01, GP-07);
  - the Overpass live tests have never reached the public service;
  - `docs/releasing.md` step 4 requires the live tests.
- **Impact:** the Overpass request path has been checked only against service-shaped mocks. The README states this.
- **Fix:** run `tests/live` from a network that reaches Overpass, or accept the README limitation for `0.1.0` explicitly.

### RR-03: the fetch time limit is per read (P2)

- **Evidence and reproduction:**
  - a local `ThreadingHTTPServer` sent 12 bytes, one every 0.4 s;
  - `Fetcher(timeout_s=1.0, transport=httpx2.HTTPTransport(trust_env=False))` was used, because the guarded transport would refuse loopback;
  - it returned all 12 bytes after **4.42 s**;
  - `httpx2` applies `timeout` to each connect, read and write, not to the whole request.
- **Files:** `packages/geoproduct-core/src/geoproduct/fetch.py` (`Fetcher.fetch`, `_get`). The provider client `providers/http.py` uses the same per-read semantics, but its endpoints are operator-configured.
- **Impact:** a hostile site can hold a tool call and its thread for a long time (section 3). The docs' "stops at … 30 seconds" is not true as written.
- **Recommended fix:** a whole-request deadline, checked in the `iter_bytes` loop of `_get`. Checking `job.cancel` in that loop as well would also let cancellation stop the download (RR-06). Otherwise, reword `docs/configuration.md` and `SECURITY.md`.

### RR-04: an out-of-range GeoJSON coordinate breaks the export (P2)

- **Evidence and reproduction:**
  - a GeoJSON `FeatureCollection` with a Point at `[10, 95]` and an unclosed ring;
  - `collect.file` kept both, with 0 rejected;
  - `validate.dataset` reported them correctly: "outside longitude/latitude range", "a polygon ring needs at least 4 positions";
  - `export.geojson` then failed with `{"code": "internal", "message": "Unexpected ValidationError."}`, because the manifest's computed bbox has a latitude above 90;
  - the same values in a CSV are rejected at import ("latitude 95.0 is outside -90..90").
- **Files:** `stages/collect.py` (the GeoJSON path) and `stages/output.py` (`export_geojson` manifest).
- **Impact:** one bad coordinate in a user's GeoJSON makes the export fail, and the error message calls it a bug. No data is corrupted. The JSON format path was not tested.
- **Recommended fix:** apply the CSV path's coordinate and ring checks to GeoJSON geometries in `collect.file`, rejecting such records with a reason. A regression test should cover both formats.

### RR-05: private vulnerability reporting not confirmed (P2, blocks)

- **Evidence:** the public Security page shows the policy. Its accessibility tree has no "Report a vulnerability" link or button; the only match is the policy's own text. Signed-out pages may hide it, so this is unconfirmed rather than disproved.
- **Impact:** `SECURITY.md`'s only reporting route may not work.
- **Fix:** enable it in the repository's security settings (`docs/releasing.md`, the one-time steps).

### RR-06: GP-24, measured (P3)

- **Evidence:**
  - in `f_gp24_probe`, 60 calls of work that blocks for 3 s and ignores the cancel flag were run through `geoproduct_mcp.calls.call` and cancelled;
  - the limiter's 40 tokens were released at once (0 borrowed), and a quick call then took 2 ms;
  - 4 cycles of 40 cancelled calls raised the live thread count from 1 to 41, 81, 121 and 161.
- **Impact:** the backlog's description ("can use up anyio's 40 worker threads") needs correcting. Cancelled calls do not stall the pool. They leave threads running beyond the limit until their blocking work returns: up to about 120 s for Overpass, and with no bound for a fetch (RR-03).
- **Recommended fix:** as GP-24, plus RR-03's cancel check in the download loop.

### RR-07 to RR-16 (P3)

- **RR-07, IPv4-translated addresses.**
  - **Evidence:** `is_public("::ffff:0:a00:1")` returns `True`.
  - **Fix:** add `IPv6Network("::ffff:0:0/96")` to `CARRIES_IPV4` in `fetch.py`, with a test.
- **RR-08, unknown tool arguments are ignored.**
  - **Evidence:** no tool's input schema sets `additionalProperties: false`. `validate_dataset` with an extra `bogus` argument ran normally. Pipeline stage parameters do refuse unknown keys, so the two interfaces behave differently.
  - **Impact:** a misspelled optional parameter is silently ignored; an earlier phase hit this with `radius_m`.
  - **Recommended fix:** none now, because tool schemas must not change in this audit. Later, either set strict schemas (a schema change) or note ignored arguments in the result's summary.
- **RR-09, unstructured argument-validation errors.**
  - **Evidence:** SDK argument-validation failures return raw pydantic text with an external link and no `structuredContent`, unlike the toolkit's own errors.
  - **Recommended fix:** validate inside the tool wrapper, or document the two shapes in `references/mcp-tools.md`.
- **RR-10, `tools/list` size.**
  - **Evidence:** 102,335 bytes (input and output schemas).
  - **Impact:** context cost for clients that pass every definition to the model. About 25,000 tokens is an estimate.
  - **Recommended fix:** none required. If it matters, measure it in a native client first.
- **RR-11, antimeridian (GP-11, widened).**
  - **Evidence:**
    - two records 111 m apart across 180°, sharing a site-level register code, were neither merged nor flagged, while the same pair at 0° merged;
    - `validate.dataset` reported those points about 9,452 km from the median, as outliers;
    - the export manifest's bbox became `[-179.9995, …, 179.9995, …]`, the whole globe.
    - The area check itself handles a bbox that crosses the antimeridian correctly.
  - **Fix:** as GP-11, extended to distances in deduplication, outliers and the manifest bbox.
- **RR-12, validator defaults and gaps.**
  - **Evidence:** on the audit task, `outlier_distance_m` (5,000 m by default) flagged 2 in-box points of a 22 × 17 km area. `validate.dataset` has no coordinate-precision or lon/lat-swap check, though `scripts/check_dataset.py` has both. Both evaluation agents had to explain the difference.
  - **Recommended fix:** scale the default outlier distance to the area, and add the two checks.
- **RR-13, `copy_to` wording.**
  - **Evidence:** `export_geo_dataset` with `copy_to: ".../name.geojson"` created a folder of that name. The skill's tool table does not say that `copy_to` is a folder.
  - **Fix:** say "a folder" there, or refuse a `copy_to` that ends in a known file suffix.
- **RR-14, documentation.**
  - **Evidence:** no troubleshooting section, and the README shows only POSIX paths.
  - **Fix:** add a short troubleshooting section and a Windows example.
- **RR-15, annotation.**
  - **Evidence:** `export_geo_dataset` has `destructiveHint: false`, but with `overwrite: true` it replaces files.
  - **Fix:** set the hint to true, or keep it and document why.
- **RR-16, evaluations (GP-13).**
  - **Evidence:** section 7.
  - **Fix:** harder cases that tempt invention, licence traps and conflicting sources (already on the roadmap), and at least 3 runs per configuration.

### Backlog items revisited (not implemented)

| ID | Backlog severity | Status now | Evidence in this audit | Blocks |
|---|---|---|---|---|
| GP-24 | P3 | Open. **Mechanism corrected:** threads grow beyond the pool instead of exhausting it | RR-06 probes | No |
| GP-20 | P3 | Open, unchanged since the GP-16 follow-up. A merged record keeps the primary record's attribute values. | The follow-up probe still merges as accepted (cases 8, 9 and 12). Not re-measured beyond that. | No |
| GP-21 | P2 | Open. An unclassified Wikidata item still links and never merges offline. A lookup needs network access and your approval. | Follow-up probe case 1: "they share only a Wikidata item that is not known to name a site" | No |
| GP-22 | P3 | Open, confirmed. `0300 123 4567 / 4568`, two numbers separated only by spaces, and `011 44 …` each stay one value. `A; B` splits correctly. | `phone_keys` gave `['030012345674568']`, `['0300123456703001234568']` and `['011442079460958']` | No |
| GP-23 | P3 | Open, unchanged. The summary shows `info.notes[:3]`. | `tools/common.py:277` | No |
| GP-11 | P3 | Open, **widened** by RR-11 | `f_func_probe` | No |
| GP-15 | P2 | Open. Publishing is your step. | Section 5 | Part of the release |

## 9. Remaining limitations

These are known, documented or measured. None blocks a pre-alpha release.

- **Pre-release, single user.** The HTTP transport has no authentication and serves loopback only, so any local process can use it.
- **Scale.**
  - Datasets are held in memory, and 50k records peaked at 627 MB.
  - Deduplication grows faster than linearly: 32 s for 50k records.
  - Checkpoints use about 58× the input size on disk, with no pruning (GP-08).
- **Providers.**
  - Only OpenStreetMap services are built in.
  - Live Overpass has not been verified (RR-02).
  - Public instances limit the rate.
- **Geography.** Nothing handles the antimeridian beyond the area check (RR-11).
- **Identity.** The GP-16 rules are deliberately conservative:
  - organisation-level evidence links records but never merges them;
  - unclassified Wikidata items never merge (GP-21);
  - some phone notations are not parsed (GP-22).
- **Interfaces.**
  - CLI mode has no source registration or fetching, as the skill documents.
  - Tool arguments are not strict (RR-08), and validation errors have two shapes (RR-09).
- **Robustness.** A cancelled call's thread runs on (RR-06), and fetch duration is unbounded (RR-03, until it is fixed).
- **Evidence.** PDF text is not extracted, so PDF excerpts stay `not_checked`.
- **Evaluation.** The skill has not been shown to beat a capable agent without it (RR-16).

## 10. Next steps

These are recommendations only. Nothing below has been started; each waits for your decision.

1. **Decide on RR-03 and RR-04** (fix now, or document and defer). Both are small, need no new dependencies, and come with clear regression tests. RR-07 and RR-13 are one-line companions if you want them in the same change.
2. **Commit and push the candidate** when you choose to (RR-01), then confirm that every CI job passes.
3. **Run the live tests** from a network that reaches the public services, with a generic User-Agent (RR-02), or record that `0.1.0` ships with the Overpass limitation as stated in the README.
4. **Enable private vulnerability reporting** (RR-05) and decide how you will publish to PyPI (token or trusted publishing).
5. **Follow `docs/releasing.md`** for the release itself (section 11).
6. **After `0.1.0`:** GP-24 together with RR-03's cancel check; RR-11 (antimeridian); RR-12 (validator); stronger evaluations (RR-16, GP-13); GP-18 when phase D comes; then GP-12, GP-14 and GP-08 by priority.

## 11. Release checklist

Status against `docs/releasing.md`, as of this audit.

**Once, before the first release**

| Item | Status |
|---|---|
| Enable private vulnerability reporting | **Not confirmed** (RR-05). Your step. |
| PyPI account with two-factor authentication; names `geoproduct-core` and `geoproduct-mcp` | Not done. Your step. The names were unclaimed on 2026-11-22; not re-checked here. |
| Choose a token or trusted publishing | Not decided |

**Every release**

| Step | Status |
|---|---|
| 1. Set the version in both `pyproject.toml` files, the core pin and `SKILL.md`; run `uv lock` | Not done: still `0.1.0.dev0` (consistent, checked by `tests/release`) |
| 2. `CHANGELOG.md`: rename `[Unreleased]` | Not done. The section is current with Phase B. |
| 3. Local checks: `uv sync --locked`, ruff format and check, mypy, pytest | **Equivalent verified.** `uv sync --locked --offline` on a fresh copy; ruff, format, mypy and the suite in section 2 all pass. |
| 4. Live tests | **Not run** (RR-02) |
| 5. Build and `check_dist.py` | **Verified** (into a scratch folder) |
| 6. Wheels in a clean environment, README quick start | **Verified** (offline, from the uv cache; outside the repository) |
| 7. Commit, push, CI green on `main` | **Not done** (RR-01). Your step. |
| 8. Tag `vX.Y.Z` | Not done. Your step. |
| 9. Publish: core first, then the server | Not done. Your step. |
| 10. GitHub release with the changelog and a zip of the skill | Not done. Your step. |
| 11. Bump to the next `.dev0` | Not done |
| After publishing: `uvx geoproduct-mcp --help` in a fresh environment; switch the README to `uvx` | Not done |

**Phase F's own check.** Every file git can see was fingerprinted before (191 entries) and after the audit:
- this report is the only file added;
- no other file's hash changed;
- ignored folders such as `.mypy_cache` may have been refreshed by mypy, and are not shipped.

The scratch artefacts (probe scripts, evaluation runs with their outputs, `timing.json` and `grading.json`, benchmark results, the built distributions) stay outside the repository.
