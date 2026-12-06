# RR-04 work ledger

## Checkpoint — 2026-12-01

- Completed: coordinate ingestion and serialization validation, plus recoverable
  in-process multi-file publishing for handled exceptions.
- Files: the 29 files in checkpoint commit `db581d0be52790b471894a5e33de78c05b30e3a4`.
- Verification: offline pytest 710 passed, 2 skipped (live tests opt-in and Windows
  symlink permission); strict mypy, Ruff lint, Ruff formatting, and diff check passed.
- Checkpoint branch: `checkpoint/rr04-inprocess-publishing-2026-12-01`; its GitHub
  remote ref was verified at that exact commit.
- Excluded: `GeoProductEngineer-threat-model.md`, a separate unfinished RR-03 workstream.
- Outstanding: cross-process writer coordination, untrusted journal paths, orphaned
  staging files, abrupt-termination recovery and filesystem durability. The checkpoint
  does not establish these guarantees. RR-04 remains open.
- Next task: cross-process recovery on `fix/rr04-cross-process-recovery`, based on the
  checkpoint; changes on that branch require review before another commit or push.

## Stage 1 lock review — 2026-12-02

Status: **not implemented or verified**. `publish_files` and
`recover_publish_transactions` currently share only a process-local `RLock`. Stage-data
and dataset-store writes call `publish_files`; exports also pass external copy destinations
to it, potentially from different journal directories. Paths are resolved before the current
publication lock, but recovery reads destination paths from unvalidated journals. A safe
cross-process protocol needs common destination identities across journal directories and
compatible recovery locking without treating untrusted journal paths as authoritative.

No subprocess lock tests or new verification were run in this review. Journal-path
validation, interrupted-staging cleanup, abrupt-termination recovery and filesystem
durability remain open, as does Stage 1 cross-process locking itself.

## Destination-lock prototype

`geoproduct.publish_lock.destination_locks` is an experimental standalone primitive:
it orders resolved target identities and uses persistent sibling lock files with Windows
byte-range locking or POSIX `flock`, a bounded wait and OS-managed release. Windows tests
cover process contention, timeout, a disjoint target, termination and exception release.
It is **not integrated into publishing or recovery**. The existing recovery path can act on
unvalidated journal-supplied paths, and external overwrite checks still run before any lock;
therefore this prototype does not establish transaction safety. Multiple publishers,
overlapping sets, POSIX behavior and journal recovery remain unverified.
