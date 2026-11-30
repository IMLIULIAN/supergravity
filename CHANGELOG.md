# Changelog

All notable changes to **Supergravity** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.1] - 2026-11-29

### Added
- **PyPI & Official MCP Registry Publishing**:
  - Renamed PyPI distribution package to `supergravity-mcp` (CLI entry points `supergravity` and `supergravity-mcp` unchanged) so users can install via `uv tool install supergravity-mcp` or run directly via `uvx supergravity-mcp`.
  - Added Official MCP Registry manifest (`server.json`, schema `2025-12-11`, `io.github.IMLIULIAN/supergravity`) and PyPI ownership marker in `README.md`.
  - Added `glama.json` for Glama MCP directory ownership claiming and indexing.
  - Added token-free OIDC release workflow (`.github/workflows/publish.yml`) publishing automatically to both PyPI (Trusted Publishing) and the Official MCP Registry (`mcp-publisher login github-oidc`) on GitHub Release.

## [0.1.0] - 2026-11-28

### Added
- **Unified MCP Server (`supergravity-mcp`) & CLI (`supergravity`)**: 21 MCP tools covering 5 Google AI Ultra web subscription providers, compatible with both `mcp` v1 (`FastMCP`) and v2 (`MCPServer`).
- **Google Colab Pro+ Provider**: Headless Chrome CDP bridge for official `colab-mcp` (`colab_run_code`, `colab_list_sessions`, `colab_disconnect_all`), automatic Chrome 142+ `local-network-access` / `loopback-network` permission handling over Playwright/CDP for headless `ws://localhost` bridging, localized Shadow DOM auto-connect dialog handling, deep `colab-sessions-dialog` Shadow DOM session inspection and termination polling, automatic temporary session cleanup (`keep_alive=False`), and optional `Stop` hook (`supergravity colab check-idle --hook`).
- **Google Flow & Flow Music Provider**: Video, image, and music preparation/generation (`submit=False` dry-run by default), live UI control inspection, media download, welcome modal/SPA hydration handling, streaming SSR navigation resilience, OAuth sign-out detection, and exclusive PID job locking.
- **Google Whisk & Whisk Animate Provider**: Subject / Scene / Style multi-image remixing and Whisk Animate 8s image-to-video support with `submit=False` dry-run safety and Flow redirect handling.
- **NotebookLM Ultra Provider**: Async UTF-8 wrapper around `notebooklm-mcp-cli` (`nlm`) supporting notebook management, source ingestion, citation-grounded Q&A, Fast/Deep Research, Studio status/downloads, and safe non-interactive CLI passthrough.
- **Gemini Web Deep Research Provider**: Idempotent `Upload & tools` → `More tools` → `Deep Research` mode selection, multiline `--query-file` input, `--resume-url` / `resume_url` support for long-running cloud jobs (default `1800s` timeout, up to `3600s`), floating-button-safe research plan approval (`Start research` / `开始研究`), `<thinking-panel>` exclusion during immersive report extraction, stale-stream reload recovery, and clean local Markdown export.
- **Cross-Platform Multi-Agent Distribution**: Native plugin manifests and one-command installer (`supergravity install`) for **Antigravity**, **Claude Code**, **Gemini CLI**, and **OpenAI Codex**, sharing 6 `SKILL.md` skills, safety guardrails (`rules/AGENTS.md`), and externalized selectors (`selectors.yaml` with `~/.supergravity/selectors.yaml` deep-merge overrides).
- **Zero-Hardcode Configuration**: Centralized cross-platform config in `~/.supergravity/` (`config.toml` + `SUPERGRAVITY_*` env vars) with multi-profile support (`--profile`, `--profile-dir`).
