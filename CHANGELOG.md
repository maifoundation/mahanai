# Changelog

All notable changes to MahanAI are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## Release process

1. Move items from **Unreleased** into a new `## [X.Y.Z] - YYYY-MM-DD` section below.
2. Bump `version` in `pyproject.toml` and `mahanai/__init__.py` to `X.Y.Z` (a test fails if they differ).
3. Merge to `main`, then tag and push: `git tag vX.Y.Z && git push origin vX.Y.Z`.
4. CI runs tests, lint and security checks, builds, verifies the tag matches
   `pyproject.toml`, publishes to PyPI, and creates the GitHub Release using the
   `## [X.Y.Z]` section of this file as its notes. The release fails if that section is missing.

Pushes to `main` never publish.

## [Unreleased]

## [10.1.0] - 2026-12-30

### Added
- `/route auto|off|cheap <model>`: opt-in routing of lightweight steps (search, summaries, read-only questions) to a cheap/local model; `/cost` shows calls routed and estimated savings.
- `--sandbox docker`: run shell commands in a throw-away container mounted on the current directory (no network, dropped capabilities), with a clean error if Docker is missing.
- Zero-API-key first run: auto-detects a local Ollama, picks a coding model and configures it. `mahanai --setup` re-runs it.
- Native tool calling for Ollama and custom OpenAI-compatible endpoints (file edits and shell with approval prompts), with fallback to plain chat.
- Web UI approval view at `mahanai --server`: side-by-side diffs and shell commands, driven by `mahanai --approval-url`.
- `/extras` command and `MAHANAI_EXTRAS` for opt-in features.
- CI: pytest, ruff, bandit and pip-audit on every push and PR; PyPI publishing only on `v*` tags.

### Changed
- **Breaking:** the default install is lean. `/interact`, the Google Workspace integration and the `.mmd`/`.mai` plugin store (`/store`, `/plugin-*`) are off by default; enable with `/extras enable <name>` (see README "Optional Extras"). FastAPI/uvicorn (`bridge`) and Pillow (`images`) moved to extras.
- **Breaking:** `mahanai --server` binds to `127.0.0.1` by default. Use `--host 0.0.0.0` (and `--api-key`) to expose it.
- `/interact` no longer pip-installs packages on its own; install `mahanai[interact]` yourself.
- The first-run wizard no longer asks about GitHub marketplace access.
- `webui.html` now ships inside the package (`mahanai/webui.html`) so it is included in wheels.
- README and SECURITY.md rewritten.

### Fixed
- `mahanai --server` crashed on a clean install (undeclared `loguru` dependency).
- Saved Ollama default models were not resolved at startup.
- Version shown in the startup banner and first-run text now comes from `mahanai.__version__`.

## [10.0.2]

Initial entry for the existing release; earlier history lives in the Git log.

[Unreleased]: https://github.com/maifoundation/mahanai/compare/v10.1.0...HEAD
[10.1.0]: https://github.com/maifoundation/mahanai/compare/v10.0.2...v10.1.0
[10.0.2]: https://github.com/maifoundation/mahanai/releases/tag/v10.0.2
