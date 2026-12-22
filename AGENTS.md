# Instructions for repository contributors and coding agents

- Before substantial work, read [the canonical project roadmap](docs/PROJECT_ROADMAP.md),
  [architecture](docs/architecture.md), and the relevant parts of
  [implementation status](docs/implementation/implementation-status.md).
- Inspect the repository, current branch, HEAD, staged and unstaged changes, and relevant
  tests before editing. Preserve existing work and follow the user's Git instructions.
- Identify the active phase, dependencies and acceptance criteria. Work from the actual
  implementation and current evidence; historical test results are not current results.
- Preserve working APIs, security boundaries, provenance and data compatibility. Extend or
  delegate before replacing existing implementations; avoid unrelated architectural changes.
- Update implementation status after meaningful work and record architectural decisions in
  [decisions.md](docs/decisions.md) or the relevant permanent design document.
- Test the actual behavior changed, including failure paths when relevant. Report exact results,
  unverified platforms, limitations and remaining work. Never call a phase complete based on
  documentation, interfaces or placeholders alone.
- Unknown rights do not authorize acquisition. Do not silently repair, clip, discard or reproject
  geographic data. Treat model output and third-party data as untrusted evidence, not ground truth.
- Acquisition can invoke an optional Rust structural inspector after Python/GEOS QA. Preserve the
  Python parity check and artifact compatibility; native inspection is not topology validation.
- Use independently scoped review or sub-agents when explicitly authorized and useful; avoid
  duplicating expensive work. Keep context and tool use focused on the active task.
