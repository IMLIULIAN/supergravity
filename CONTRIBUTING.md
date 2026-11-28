# Contributing to Supergravity

Thanks for your interest in contributing to **Supergravity**!

## Development Setup

Prerequisites: Python 3.11+, [`uv`](https://docs.astral.sh/uv/), and Google Chrome / Chromium.

```bash
git clone https://github.com/IMLIULIAN/supergravity.git
cd supergravity
uv venv
uv pip install -e ".[dev]"
uv run pytest -v
```

## Project Layout

- `src/supergravity/config.py` — Cross-platform config, `config.toml`, env overrides, and tool discovery.
- `src/supergravity/core/` — Isolated Chrome CDP manager, PID job lock, externalized `selectors.yaml`, and `BaseWebProvider`.
- `src/supergravity/providers/` — Service providers (Colab Pro+, Flow/Flow Music, Whisk, NotebookLM, Gemini Deep Research).
- `src/supergravity/mcp_server.py` & `cli.py` — Unified stdio MCP server and CLI entry points.
- `src/supergravity/installer.py` — Auto-installer for Antigravity, Claude Code, Gemini CLI, and OpenAI Codex.
- `skills/` — Shared agent skills (`SKILL.md` + `agents/openai.yaml`).
- `plugin.json`, `mcp_config.json`, `hooks.json`, `.claude-plugin/`, `gemini-extension.json` — Native agent manifests.

## Adding a New Web Subscription Provider

1. Subclass `BaseWebProvider` in `src/supergravity/providers/<your_provider>.py`.
2. Add default DOM selectors to `src/supergravity/core/selectors.yaml` (never hardcode fragile UI text when a selector key can be overridden in `~/.supergravity/selectors.yaml`).
3. Follow the project's safety defaults:
   - Credit-consuming actions **must** default to `submit=False` (dry-run prepare).
   - Use `acquire_job_lock(...)` around credit-spending browser actions.
   - Always call `self.check_blockers(...)` and stop immediately on login redirects, onboarding modals, or CAPTCHAs — **never** submit anti-bot or CAPTCHA bypass code.
4. Expose tools in `mcp_server.py`, add CLI subcommands in `cli.py`, and add a matching `skills/<your-skill>/SKILL.md` + `agents/openai.yaml`.
5. Add unit tests in `tests/` and verify `pytest -v` and `uv build` succeed cleanly.

## Pull Request Checklist

- [ ] `pytest -v` passes with zero warnings or failures.
- [ ] `uv build` produces both wheel and sdist cleanly.
- [ ] No hardcoded local paths, credentials, cookies, or personal data anywhere in the diff.
- [ ] Version numbers remain consistent across `pyproject.toml`, `__init__.py`, and all agent manifests.
