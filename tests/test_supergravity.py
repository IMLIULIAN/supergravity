"""Unit and packaging integrity tests for Supergravity."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from supergravity.config import load_config
from supergravity.core.lock import acquire_job_lock
from supergravity.core.selectors import load_selectors
from supergravity.installer import _upsert_codex_toml, install_for_agents
from supergravity.mcp_server import mcp

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_config_env_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERGRAVITY_HOME", str(tmp_path / "sg-home"))
    monkeypatch.setenv("SUPERGRAVITY_PROFILE", "work")
    monkeypatch.setenv("SUPERGRAVITY_CDP_PORT", "9444")
    monkeypatch.delenv("SUPERGRAVITY_PROFILE_DIR", raising=False)

    cfg = load_config()
    assert cfg.home == tmp_path / "sg-home"
    assert cfg.profile_name == "work"
    assert cfg.profile_dir == tmp_path / "sg-home" / "profiles" / "work"
    assert cfg.cdp_port == 9444


def test_selectors_deep_merge_override(tmp_path: Path) -> None:
    override = tmp_path / "selectors.yaml"
    override.write_text(
        "flow:\n  generate_buttons:\n    - 'button:has-text(\"CustomGen\")'\n",
        encoding="utf-8",
    )
    merged = load_selectors(override)
    assert merged["flow"]["generate_buttons"] == ['button:has-text("CustomGen")']
    # Unspecified keys remain intact from bundled selectors.yaml
    assert merged["flow"]["url"] == "https://flow.google.com/"
    assert "whisk" in merged
    assert "gemini_research" in merged


def test_job_lock_blocks_reentry_and_recovers_stale_pid(tmp_path: Path) -> None:
    lock_file = tmp_path / "job.lock"
    with acquire_job_lock(lock_file, label="test"):
        assert lock_file.is_file()
        with pytest.raises(RuntimeError, match="already active"):
            with acquire_job_lock(lock_file, label="test"):
                pass
    assert not lock_file.exists()

    # Stale dead PID should be cleaned automatically
    lock_file.write_text("99999999", encoding="utf-8")
    with acquire_job_lock(lock_file, label="test"):
        assert lock_file.is_file()
    assert not lock_file.exists()


def test_manifests_valid_and_antigravity_schema_strict() -> None:
    allowed_agy_keys = {
        "name",
        "displayName",
        "version",
        "description",
        "logo",
        "suggestedPrompts",
        "author",
        "homepage",
        "repository",
        "disabled",
    }
    agy = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
    assert set(agy.keys()).issubset(allowed_agy_keys)
    assert agy["name"] == "supergravity"
    assert len(agy["suggestedPrompts"]) == 3
    assert (REPO_ROOT / agy["logo"]).is_file()

    for rel in (
        "mcp_config.json",
        ".mcp.json",
        "hooks.json",
        "hooks/hooks.json",
        "gemini-extension.json",
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
    ):
        data = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{rel} must parse to JSON object"


def test_skills_frontmatter_and_codex_yaml() -> None:
    skills_root = REPO_ROOT / "skills"
    skill_dirs = [p for p in skills_root.iterdir() if p.is_dir()]
    assert len(skill_dirs) == 6
    fm_re = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", re.DOTALL)
    for sd in skill_dirs:
        skill_md = sd / "SKILL.md"
        assert skill_md.is_file(), f"Missing SKILL.md in {sd}"
        m = fm_re.match(skill_md.read_text(encoding="utf-8"))
        assert m, f"Missing YAML frontmatter in {skill_md}"
        fm = m.group(1)
        assert re.search(r"^name:\s*[a-z0-9-]+", fm, re.MULTILINE)
        assert re.search(r"^description:\s*.+", fm, re.MULTILINE)
        assert (sd / "agents" / "openai.yaml").is_file()


def test_mcp_server_exposes_all_expected_tools() -> None:
    import inspect

    raw = mcp.list_tools()
    tools = asyncio.run(raw) if inspect.isawaitable(raw) else raw
    names = {t.name for t in tools}
    expected = {
        "supergravity_status",
        "supergravity_inspect_ui",
        "flow_generate_video",
        "flow_generate_image",
        "flowmusic_generate",
        "flow_download_latest",
        "whisk_generate_image",
        "whisk_animate",
        "gemini_deep_research",
        "colab_run_code",
        "colab_list_sessions",
        "colab_disconnect_all",
        "notebooklm_status",
        "notebooklm_list",
        "notebooklm_create",
        "notebooklm_add_source",
        "notebooklm_query",
        "notebooklm_research_start",
        "notebooklm_studio_status",
        "notebooklm_download",
        "notebooklm_run_cli",
    }
    assert expected.issubset(names)


def test_installer_dry_run_and_codex_toml_upsert(tmp_path: Path) -> None:
    res = install_for_agents(target="all", install_extras=True, dry_run=True)
    assert res["status"] == "ok"
    assert len(res["targets"]) == 4

    toml_file = tmp_path / "config.toml"
    toml_file.write_text('model = "gpt-5"\n', encoding="utf-8")
    _upsert_codex_toml(toml_file, "supergravity-mcp")
    text = toml_file.read_text(encoding="utf-8")
    assert "[mcp_servers.supergravity]" in text
    assert 'model = "gpt-5"' in text
    assert toml_file.with_suffix(".toml.bak-supergravity").is_file()

    # Idempotent re-upsert should not duplicate blocks
    _upsert_codex_toml(toml_file, "/usr/local/bin/supergravity-mcp")
    text2 = toml_file.read_text(encoding="utf-8")
    assert text2.count("[mcp_servers.supergravity]") == 1
    assert "/usr/local/bin/supergravity-mcp" in text2


def test_version_consistency_across_all_manifests() -> None:
    import tomllib
    from supergravity import __version__

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["name"] == "supergravity-mcp"
    assert pyproject["project"]["version"] == __version__
    assert json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"] == __version__
    assert json.loads((REPO_ROOT / "gemini-extension.json").read_text(encoding="utf-8"))["version"] == __version__
    assert json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"] == __version__
    mkt = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert mkt["plugins"][0]["version"] == __version__

    srv = json.loads((REPO_ROOT / "server.json").read_text(encoding="utf-8"))
    assert srv["$schema"].endswith("/server.schema.json")
    assert re.match(r"^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+$", srv["name"])
    assert 1 <= len(srv["description"]) <= 100
    assert srv["version"] == __version__
    pkg = srv["packages"][0]
    assert pkg["registryType"] == "pypi"
    assert pkg["identifier"] == pyproject["project"]["name"]
    assert pkg["version"] == __version__
    assert pkg["transport"]["type"] == "stdio"

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert f"mcp-name: {srv['name']}" in readme

    glama = json.loads((REPO_ROOT / "glama.json").read_text(encoding="utf-8"))
    assert glama["$schema"] == "https://glama.ai/mcp/schemas/server.json"
    assert isinstance(glama["maintainers"], list) and len(glama["maintainers"]) >= 1


def test_colab_shadow_dom_scripts_traverse_root_shadow_root() -> None:
    from supergravity.providers.google_colab import (
        GoogleColabProvider,
        _JS_CLICK_TERMINATE_SESSION,
        _JS_READ_ACTIVE_SESSIONS,
    )

    for script in (_JS_READ_ACTIVE_SESSIONS, _JS_CLICK_TERMINATE_SESSION):
        assert "if (root.shadowRoot) findSessionEls(root.shadowRoot" in script
        assert "data-aria-label" in script

    ctx_calls: list[tuple[list[str], str]] = []
    cdp_calls: list[tuple[str, dict]] = []
    detached = False

    class _FakeCtx:
        async def grant_permissions(self, perms: list[str], origin: str = "") -> None:
            ctx_calls.append((perms, origin))

    class _FakeCdp:
        async def send(self, method: str, params: dict) -> dict:
            cdp_calls.append((method, params))
            return {}

        async def detach(self) -> None:
            nonlocal detached
            detached = True

    class _FakeBrowserWithCtx:
        contexts = [_FakeCtx()]

    class _FakeBrowserCdpFallback:
        contexts: list = []

        async def new_browser_cdp_session(self) -> _FakeCdp:
            return _FakeCdp()

    prov = GoogleColabProvider()

    async def _run() -> None:
        async with prov._colab_loopback_permissions(_FakeBrowserWithCtx()) as granted:
            assert len(granted) == 2
        assert ctx_calls == [
            (["local-network-access"], "https://colab.research.google.com"),
            (["local-network-access"], "https://colab.google.com"),
        ]
        async with prov._colab_loopback_permissions(_FakeBrowserCdpFallback()) as granted_fb:
            assert len(granted_fb) == 4
            assert not detached
        assert detached
        assert any(
            m == "Browser.setPermission"
            and p.get("permission", {}).get("name") == "loopback-network"
            and p.get("origin") == "https://colab.research.google.com"
            and p.get("setting") == "granted"
            for m, p in cdp_calls
        )

    asyncio.run(_run())


def test_local_dev_notes_excluded_from_git_and_sdist() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "welldown.md" in gitignore
    assert "welldown.md" in pyproject


def test_zero_personal_hardcoded_paths_or_pii() -> None:
    import os

    patterns = (
        ("windows_user_path", re.compile(r"(?i)[A-Z]:[/\\]Users[/\\][^/\\\s\"'<>`]+")),
        ("unix_user_path", re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/")),
        ("windows_drive_tools_path", re.compile(r"(?i)[D-Z]:[/\\](?:tools|work|dev)[/\\]")),
        (
            "personal_email",
            re.compile(r"(?i)\b[A-Z0-9._%+-]+@(?:gmail|outlook|hotmail|qq|163|icloud)\.com\b"),
        ),
    )
    extra_needles = [
        s.strip()
        for s in os.environ.get("SUPERGRAVITY_FORBIDDEN_STRINGS", "").split(",")
        if s.strip()
    ]
    violations: list[str] = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in {".venv", "__pycache__", ".git", ".pytest_cache", "dist", "build"} for part in path.parts):
            continue
        if path.name == "welldown.md":
            continue
        if path.suffix.lower() in {".png", ".jpg", ".ico", ".pyc", ".whl", ".gz"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(REPO_ROOT)
        for label, rx in patterns:
            match = rx.search(text)
            if match:
                violations.append(f"{rel} matched {label}: {match.group(0)!r}")
        for needle in extra_needles:
            if needle.lower() in text.lower():
                violations.append(f"{rel} contains forbidden string {needle!r}")
    assert not violations, f"Found hardcoded personal paths/PII: {violations}"
