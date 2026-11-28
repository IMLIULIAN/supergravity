"""Cross-platform configuration and tool discovery for Supergravity."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CDP_HOST = "127.0.0.1"
DEFAULT_CDP_PORT = 9335


def _expand(value: str | Path) -> Path:
    return Path(os.path.expandvars(str(value))).expanduser()


def _load_user_toml(config_file: Path) -> dict[str, Any]:
    if not config_file.is_file():
        return {}
    try:
        with config_file.open("rb") as fh:
            data = tomllib.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _uv_tool_roots() -> list[Path]:
    roots: list[Path] = []
    env_dir = os.environ.get("UV_TOOL_DIR")
    if env_dir:
        roots.append(_expand(env_dir))

    # Ask `uv tool dir` if uv is on PATH (handles custom UV_TOOL_DIR on Windows/macOS/Linux).
    uv_bin = shutil.which("uv")
    if uv_bin:
        try:
            proc = subprocess.run(
                [uv_bin, "tool", "dir"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and proc.stdout.strip():
                roots.append(Path(proc.stdout.strip()))
        except Exception:
            pass

    home = Path.home()
    if platform.system() == "Windows":
        appdata = os.environ.get("APPDATA")
        if appdata:
            roots.append(Path(appdata) / "uv" / "tools")
        roots.append(home / ".local" / "share" / "uv" / "tools")
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        if xdg:
            roots.append(Path(xdg) / "uv" / "tools")
        roots.append(home / ".local" / "share" / "uv" / "tools")

    seen: set[str] = set()
    unique: list[Path] = []
    for root in roots:
        key = str(root).lower() if platform.system() == "Windows" else str(root)
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def find_tool_binary(
    binary_name: str,
    uv_package: str | None = None,
    env_var: str | None = None,
    explicit: str | Path | None = None,
) -> Path | None:
    """Locate an external CLI binary (e.g. colab-mcp, nlm) across PATH and uv tool installs."""
    if explicit:
        p = _expand(explicit)
        if p.is_file():
            return p

    if env_var and os.environ.get(env_var):
        p = _expand(os.environ[env_var])
        if p.is_file():
            return p

    on_path = shutil.which(binary_name)
    if on_path:
        return Path(on_path)

    is_win = platform.system() == "Windows"
    exe_name = f"{binary_name}.exe" if is_win and not binary_name.endswith(".exe") else binary_name
    bin_subdir = "Scripts" if is_win else "bin"

    candidates: list[Path] = [
        Path.home() / ".local" / "bin" / exe_name,
    ]
    if uv_package:
        for root in _uv_tool_roots():
            candidates.append(root / uv_package / bin_subdir / exe_name)

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def find_chrome(explicit: str | Path | None = None) -> Path | None:
    """Find a Chromium/Chrome executable across Windows, macOS, and Linux."""
    if explicit:
        p = _expand(explicit)
        if p.is_file():
            return p

    env_chrome = os.environ.get("SUPERGRAVITY_CHROME_PATH")
    if env_chrome:
        p = _expand(env_chrome)
        if p.is_file():
            return p

    system = platform.system()
    candidates: list[Path] = []
    if system == "Windows":
        for env_key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env_key)
            if base:
                candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
                candidates.append(Path(base) / "Chromium" / "Application" / "chrome.exe")
                candidates.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    elif system == "Darwin":
        candidates.extend(
            [
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                Path.home() / "Applications" / "Google Chrome.app" / "Contents" / "MacOS" / "Google Chrome",
            ]
        )
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


@dataclass
class SupergravityConfig:
    """Runtime configuration resolved from env vars, ~/.supergravity/config.toml, and defaults."""

    home: Path
    profile_name: str
    profile_dir: Path
    cdp_host: str = DEFAULT_CDP_HOST
    cdp_port: int = DEFAULT_CDP_PORT
    output_dir: Path = field(default_factory=Path)
    logs_dir: Path = field(default_factory=Path)
    locks_dir: Path = field(default_factory=Path)
    selectors_override: Path = field(default_factory=Path)
    chrome_path: Path | None = None
    colab_mcp_bin: Path | None = None
    nlm_bin: Path | None = None

    @property
    def pid_file(self) -> Path:
        return self.locks_dir / f"chrome-cdp-{self.cdp_port}.pid"

    @property
    def colab_log_dir(self) -> Path:
        return self.logs_dir / "colab-mcp"

    def lock_file(self, name: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in name)
        return self.locks_dir / f"{safe}.lock"

    def ensure_dirs(self) -> None:
        for d in (self.home, self.profile_dir, self.output_dir, self.logs_dir, self.locks_dir):
            d.mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "home": str(self.home),
            "profile_name": self.profile_name,
            "profile_dir": str(self.profile_dir),
            "cdp_host": self.cdp_host,
            "cdp_port": self.cdp_port,
            "output_dir": str(self.output_dir),
            "logs_dir": str(self.logs_dir),
            "locks_dir": str(self.locks_dir),
            "selectors_override": str(self.selectors_override),
            "chrome_path": str(self.chrome_path) if self.chrome_path else None,
            "colab_mcp_bin": str(self.colab_mcp_bin) if self.colab_mcp_bin else None,
            "nlm_bin": str(self.nlm_bin) if self.nlm_bin else None,
        }


def load_config(
    *,
    profile_name: str | None = None,
    profile_dir: Path | str | None = None,
    cdp_host: str | None = None,
    cdp_port: int | None = None,
    output_dir: Path | str | None = None,
) -> SupergravityConfig:
    """Resolve configuration with precedence: explicit args > env vars > config.toml > defaults."""
    home = _expand(os.environ.get("SUPERGRAVITY_HOME", Path.home() / ".supergravity"))
    user_cfg = _load_user_toml(home / "config.toml")

    resolved_profile_name = (
        profile_name
        or os.environ.get("SUPERGRAVITY_PROFILE")
        or str(user_cfg.get("profile_name") or "default")
    )

    if profile_dir is not None:
        resolved_profile_dir = _expand(profile_dir)
    elif os.environ.get("SUPERGRAVITY_PROFILE_DIR"):
        resolved_profile_dir = _expand(os.environ["SUPERGRAVITY_PROFILE_DIR"])
    elif user_cfg.get("profile_dir"):
        resolved_profile_dir = _expand(str(user_cfg["profile_dir"]))
    else:
        resolved_profile_dir = home / "profiles" / resolved_profile_name

    resolved_host = (
        cdp_host
        or os.environ.get("SUPERGRAVITY_CDP_HOST")
        or str(user_cfg.get("cdp_host") or DEFAULT_CDP_HOST)
    )

    raw_port = (
        cdp_port
        if cdp_port is not None
        else os.environ.get("SUPERGRAVITY_CDP_PORT") or user_cfg.get("cdp_port") or DEFAULT_CDP_PORT
    )
    resolved_port = int(raw_port)

    if output_dir is not None:
        resolved_output = _expand(output_dir)
    elif os.environ.get("SUPERGRAVITY_OUTPUT_DIR"):
        resolved_output = _expand(os.environ["SUPERGRAVITY_OUTPUT_DIR"])
    elif user_cfg.get("output_dir"):
        resolved_output = _expand(str(user_cfg["output_dir"]))
    else:
        resolved_output = home / "outputs"

    chrome = find_chrome(user_cfg.get("chrome_path"))
    colab_bin = find_tool_binary(
        "colab-mcp",
        uv_package="colab-mcp",
        env_var="SUPERGRAVITY_COLAB_MCP_BIN",
        explicit=user_cfg.get("colab_mcp_bin"),
    )
    nlm_bin = find_tool_binary(
        "nlm",
        uv_package="notebooklm-mcp-cli",
        env_var="SUPERGRAVITY_NLM_BIN",
        explicit=user_cfg.get("nlm_bin"),
    )

    return SupergravityConfig(
        home=home,
        profile_name=resolved_profile_name,
        profile_dir=resolved_profile_dir,
        cdp_host=resolved_host,
        cdp_port=resolved_port,
        output_dir=resolved_output,
        logs_dir=home / "logs",
        locks_dir=home / "locks",
        selectors_override=home / "selectors.yaml",
        chrome_path=chrome,
        colab_mcp_bin=colab_bin,
        nlm_bin=nlm_bin,
    )
