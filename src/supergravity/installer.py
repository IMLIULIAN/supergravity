"""Cross-agent installer for Antigravity, Claude Code, Gemini CLI, and OpenAI Codex."""
from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path
from typing import Any

from supergravity import __version__


def _bundle_root() -> Path:
    """Resolve the plugin asset root whether running from a git checkout or an installed wheel."""
    repo_candidate = Path(__file__).resolve().parents[2]
    if (repo_candidate / "plugin.json").is_file() and (repo_candidate / "skills").is_dir():
        return repo_candidate
    bundled = Path(str(resources.files("supergravity").joinpath("_bundle")))
    if (bundled / "plugin.json").is_file():
        return bundled
    raise FileNotFoundError(
        "Supergravity plugin bundle assets (plugin.json / skills/) were not found."
    )


def _resolve_mcp_command() -> str:
    """Prefer absolute path to `supergravity-mcp` so GUI hosts with minimal PATH can spawn it."""
    is_win = platform.system() == "Windows"
    exe = "supergravity-mcp.exe" if is_win else "supergravity-mcp"
    sibling = Path(sys.executable).resolve().parent / exe
    if sibling.is_file():
        return str(sibling)
    on_path = shutil.which("supergravity-mcp")
    if on_path:
        return on_path
    return "supergravity-mcp"


def _resolve_cli_command() -> str:
    is_win = platform.system() == "Windows"
    exe = "supergravity.exe" if is_win else "supergravity"
    sibling = Path(sys.executable).resolve().parent / exe
    if sibling.is_file():
        return str(sibling)
    on_path = shutil.which("supergravity")
    if on_path:
        return on_path
    return "supergravity"


def detect_agent_installations() -> dict[str, dict[str, Any]]:
    """Inspect presence and registration status of all 4 supported coding agents."""
    home = Path.home()
    agy_config = home / ".gemini" / "config"
    agy_plugin = agy_config / "plugins" / "supergravity"

    claude_dir = home / ".claude"
    claude_cli = shutil.which("claude")

    gemini_dir = home / ".gemini"
    gemini_cli = shutil.which("gemini")
    gemini_ext = gemini_dir / "extensions" / "supergravity"

    codex_dir = home / ".codex"
    codex_cli = shutil.which("codex")
    codex_cfg = codex_dir / "config.toml"
    codex_mcp_registered = False
    if codex_cfg.is_file():
        txt = codex_cfg.read_text(encoding="utf-8", errors="ignore")
        codex_mcp_registered = "[mcp_servers.supergravity]" in txt

    return {
        "antigravity": {
            "detected": agy_config.is_dir() or shutil.which("agy") is not None,
            "installed": (agy_plugin / "plugin.json").is_file(),
            "plugin_dir": str(agy_plugin),
        },
        "claude": {
            "detected": claude_cli is not None or claude_dir.is_dir(),
            "installed": (claude_dir / "skills" / "supergravity-setup" / "SKILL.md").is_file(),
            "cli": claude_cli,
            "skills_dir": str(claude_dir / "skills"),
        },
        "gemini": {
            "detected": gemini_cli is not None or (gemini_dir / "extensions").is_dir(),
            "installed": (gemini_ext / "gemini-extension.json").is_file(),
            "cli": gemini_cli,
            "extension_dir": str(gemini_ext),
        },
        "codex": {
            "detected": codex_cli is not None or codex_dir.is_dir() or (home / ".agents").is_dir(),
            "installed": (home / ".agents" / "skills" / "supergravity-setup" / "SKILL.md").is_file()
            and codex_mcp_registered,
            "cli": codex_cli,
            "skills_dir": str(home / ".agents" / "skills"),
            "config_toml": str(codex_cfg),
            "mcp_registered": codex_mcp_registered,
        },
    }


def _copy_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def _rewrite_mcp_json(path: Path, mcp_cmd: str) -> None:
    payload = {"mcpServers": {"supergravity": {"command": mcp_cmd, "args": []}}}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _install_antigravity(bundle: Path, mcp_cmd: str, dry_run: bool) -> dict[str, Any]:
    dest = Path.home() / ".gemini" / "config" / "plugins" / "supergravity"
    items = ["plugin.json", "mcp_config.json", "hooks.json", "rules", "skills", "assets"]
    if dry_run:
        return {"target": "antigravity", "action": "dry_run", "dest": str(dest), "mcp_command": mcp_cmd}

    dest.mkdir(parents=True, exist_ok=True)
    for item in items:
        src = bundle / item
        if not src.exists():
            continue
        dst = dest / item
        if src.is_dir():
            _copy_tree(src, dst)
        else:
            shutil.copy2(src, dst)

    _rewrite_mcp_json(dest / "mcp_config.json", mcp_cmd)
    hooks_path = dest / "hooks.json"
    if hooks_path.is_file():
        cli_cmd = _resolve_cli_command()
        hooks_data = json.loads(hooks_path.read_text(encoding="utf-8"))
        for cfg in hooks_data.values():
            for stop_item in cfg.get("Stop", []):
                if isinstance(stop_item, dict) and "supergravity colab check-idle" in str(stop_item.get("command", "")):
                    stop_item["command"] = f'"{cli_cmd}" colab check-idle --hook'
        hooks_path.write_text(json.dumps(hooks_data, indent=2) + "\n", encoding="utf-8")
    return {
        "target": "antigravity",
        "status": "installed",
        "dest": str(dest),
        "mcp_command": mcp_cmd,
        "note": "Loads automatically on the next Antigravity turn. Manage in Customizations UI.",
    }


def _install_claude(bundle: Path, mcp_cmd: str, dry_run: bool) -> dict[str, Any]:
    skills_dest = Path.home() / ".claude" / "skills"
    claude_cli = shutil.which("claude")
    skill_dirs = [p for p in (bundle / "skills").iterdir() if p.is_dir()]
    if dry_run:
        return {
            "target": "claude",
            "action": "dry_run",
            "skills_dest": str(skills_dest),
            "skills": [p.name for p in skill_dirs],
            "claude_cli": claude_cli,
            "mcp_command": mcp_cmd,
        }

    skills_dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for sd in skill_dirs:
        _copy_tree(sd, skills_dest / sd.name)
        copied.append(sd.name)

    mcp_note = "Run `/plugin marketplace add <repo>` or `claude mcp add --scope user supergravity -- supergravity-mcp`."
    mcp_registered = False
    if claude_cli:
        proc = subprocess.run(
            [claude_cli, "mcp", "add", "--scope", "user", "supergravity", "--", mcp_cmd],
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 or "already exists" in (proc.stderr + proc.stdout).lower():
            mcp_registered = True
            mcp_note = "Registered user-scoped MCP server `supergravity` via `claude mcp add`."
        else:
            mcp_note = f"`claude mcp add` returned {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:200]}"

    return {
        "target": "claude",
        "status": "installed",
        "skills_installed": copied,
        "mcp_registered": mcp_registered,
        "note": mcp_note,
    }


def _install_gemini(bundle: Path, mcp_cmd: str, dry_run: bool) -> dict[str, Any]:
    dest = Path.home() / ".gemini" / "extensions" / "supergravity"
    if dry_run:
        return {"target": "gemini", "action": "dry_run", "dest": str(dest), "mcp_command": mcp_cmd}

    dest.mkdir(parents=True, exist_ok=True)
    for item in ("rules", "skills", "assets"):
        src = bundle / item
        if src.is_dir():
            _copy_tree(src, dest / item)

    ext_manifest = {
        "name": "supergravity",
        "version": __version__,
        "description": (
            "Unified MCP server and shared skills for Google AI Ultra web perks "
            "(Colab Pro+, Flow, Flow Music, Whisk, NotebookLM, Gemini Deep Research)."
        ),
        "contextFileName": "rules/AGENTS.md",
        "mcpServers": {"supergravity": {"command": mcp_cmd, "args": []}},
    }
    (dest / "gemini-extension.json").write_text(json.dumps(ext_manifest, indent=2) + "\n", encoding="utf-8")
    return {
        "target": "gemini",
        "status": "installed",
        "dest": str(dest),
        "mcp_command": mcp_cmd,
        "note": "Restart Gemini CLI to activate the `supergravity` extension.",
    }


def _upsert_codex_toml(config_path: Path, mcp_cmd: str) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    escaped_cmd = mcp_cmd.replace("\\", "\\\\")
    block = (
        "\n# BEGIN supergravity\n"
        "[mcp_servers.supergravity]\n"
        f'command = "{escaped_cmd}"\n'
        "args = []\n"
        "startup_timeout_sec = 20\n"
        "tool_timeout_sec = 300\n"
        "# END supergravity\n"
    )
    if not config_path.is_file():
        config_path.write_text(block.lstrip(), encoding="utf-8")
        return

    existing = config_path.read_text(encoding="utf-8")
    backup = config_path.with_suffix(".toml.bak-supergravity")
    if not backup.exists():
        backup.write_text(existing, encoding="utf-8")

    marker_re = re.compile(r"\n?# BEGIN supergravity\n.*?# END supergravity\n?", re.DOTALL)
    if marker_re.search(existing):
        updated = marker_re.sub(block, existing)
    elif "[mcp_servers.supergravity]" in existing:
        # Leave user's manual table untouched
        return
    else:
        updated = existing.rstrip() + "\n" + block
    config_path.write_text(updated, encoding="utf-8")


def _install_codex(bundle: Path, mcp_cmd: str, dry_run: bool) -> dict[str, Any]:
    skills_dest = Path.home() / ".agents" / "skills"
    config_toml = Path.home() / ".codex" / "config.toml"
    skill_dirs = [p for p in (bundle / "skills").iterdir() if p.is_dir()]
    if dry_run:
        return {
            "target": "codex",
            "action": "dry_run",
            "skills_dest": str(skills_dest),
            "skills": [p.name for p in skill_dirs],
            "config_toml": str(config_toml),
            "mcp_command": mcp_cmd,
        }

    skills_dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for sd in skill_dirs:
        _copy_tree(sd, skills_dest / sd.name)
        copied.append(sd.name)
    _upsert_codex_toml(config_toml, mcp_cmd)
    return {
        "target": "codex",
        "status": "installed",
        "skills_installed": copied,
        "config_toml": str(config_toml),
        "mcp_command": mcp_cmd,
        "note": "Restart Codex CLI to pick up `[mcp_servers.supergravity]` and skills.",
    }


def _install_uv_extras(dry_run: bool) -> list[dict[str, Any]]:
    uv_bin = shutil.which("uv")
    packages = [
        ("colab-mcp", "git+https://github.com/googlecolab/colab-mcp.git"),
        ("notebooklm-mcp-cli", "notebooklm-mcp-cli"),
    ]
    results: list[dict[str, Any]] = []
    if not uv_bin:
        return [
            {
                "status": "skipped",
                "reason": "`uv` not found on PATH. Install uv first (https://docs.astral.sh/uv/).",
            }
        ]
    for name, spec in packages:
        cmd = [uv_bin, "tool", "install", spec]
        if dry_run:
            results.append({"package": name, "action": "dry_run", "command": cmd})
            continue
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        results.append(
            {
                "package": name,
                "status": "ok" if proc.returncode == 0 else "error",
                "returncode": proc.returncode,
                "output": (proc.stdout or proc.stderr).strip()[:300],
            }
        )
    return results


def install_for_agents(
    *,
    target: str = "auto",
    install_extras: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install Supergravity plugin, skills, and MCP server into selected AI coding agents."""
    bundle = _bundle_root()
    mcp_cmd = _resolve_mcp_command()
    detected = detect_agent_installations()

    if target == "all":
        targets = ["antigravity", "claude", "gemini", "codex"]
    elif target == "auto":
        targets = [name for name, info in detected.items() if info.get("detected")]
        if not targets:
            targets = ["antigravity"]
    else:
        targets = [target]

    handlers = {
        "antigravity": _install_antigravity,
        "claude": _install_claude,
        "gemini": _install_gemini,
        "codex": _install_codex,
    }
    installed_results = [handlers[t](bundle, mcp_cmd, dry_run) for t in targets]
    extras_results = _install_uv_extras(dry_run) if install_extras else []

    return {
        "status": "ok",
        "version": __version__,
        "dry_run": dry_run,
        "bundle_root": str(bundle),
        "cli_command": _resolve_cli_command(),
        "mcp_command": mcp_cmd,
        "targets": installed_results,
        "extras": extras_results,
        "next_steps": [
            "Run `supergravity login` once to sign into Google AI Ultra in the isolated Chrome profile.",
            "Run `supergravity doctor` to verify browser, helper tools, and agent registrations.",
        ],
    }


def uninstall_for_agents(*, target: str = "all", dry_run: bool = False) -> dict[str, Any]:
    """Remove Supergravity registrations from selected AI coding agents (keeps ~/.supergravity profile)."""
    bundle = _bundle_root()
    skill_names = [p.name for p in (bundle / "skills").iterdir() if p.is_dir()]
    targets = ["antigravity", "claude", "gemini", "codex"] if target == "all" else [target]
    removed: list[dict[str, Any]] = []
    home = Path.home()

    for t in targets:
        if t == "antigravity":
            p = home / ".gemini" / "config" / "plugins" / "supergravity"
            if not dry_run and p.exists():
                shutil.rmtree(p)
            removed.append({"target": t, "path": str(p), "existed": p.exists() if dry_run else True})
        elif t == "gemini":
            p = home / ".gemini" / "extensions" / "supergravity"
            if not dry_run and p.exists():
                shutil.rmtree(p)
            removed.append({"target": t, "path": str(p), "existed": p.exists() if dry_run else True})
        elif t == "claude":
            skills_dir = home / ".claude" / "skills"
            for name in skill_names:
                sp = skills_dir / name
                if not dry_run and sp.exists():
                    shutil.rmtree(sp)
            removed.append({"target": t, "skills_removed": skill_names})
        elif t == "codex":
            skills_dir = home / ".agents" / "skills"
            for name in skill_names:
                sp = skills_dir / name
                if not dry_run and sp.exists():
                    shutil.rmtree(sp)
            cfg = home / ".codex" / "config.toml"
            if not dry_run and cfg.is_file():
                txt = cfg.read_text(encoding="utf-8")
                cleaned = re.sub(r"\n?# BEGIN supergravity\n.*?# END supergravity\n?", "\n", txt, flags=re.DOTALL)
                cfg.write_text(cleaned.strip() + "\n", encoding="utf-8")
            removed.append({"target": t, "skills_removed": skill_names, "config_toml": str(cfg)})

    return {"status": "ok", "dry_run": dry_run, "removed": removed}
