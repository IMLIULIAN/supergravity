"""Cross-platform isolated Chrome CDP lifecycle manager."""
from __future__ import annotations

import contextlib
import json
import os
import platform
import signal
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from supergravity.config import SupergravityConfig, find_chrome, load_config

LOGIN_URLS: tuple[str, ...] = (
    "https://labs.google/fx/tools/flow",
    "https://www.flowmusic.app",
    "https://labs.google/fx/tools/whisk",
    "https://colab.research.google.com",
    "https://notebook.google.com",
    "https://gemini.google.com/app",
)


def _http_json(url: str, method: str = "GET", timeout: float = 2.0) -> Any:
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def cdp_status(config: SupergravityConfig | None = None) -> dict[str, Any]:
    """Inspect isolated Chrome CDP readiness without launching a browser."""
    cfg = config or load_config()
    base = f"http://{cfg.cdp_host}:{cfg.cdp_port}"
    cookies_v2 = cfg.profile_dir / "Default" / "Network" / "Cookies"
    cookies_v1 = cfg.profile_dir / "Default" / "Cookies"
    result: dict[str, Any] = {
        "cdp_url": base,
        "running": False,
        "profile_dir": str(cfg.profile_dir),
        "profile_initialized": cookies_v2.exists() or cookies_v1.exists(),
        "chrome_path": str(cfg.chrome_path) if cfg.chrome_path else None,
        "version": None,
        "tabs": [],
    }
    try:
        version = _http_json(f"{base}/json/version", timeout=1.5)
        tabs_raw = _http_json(f"{base}/json/list", timeout=1.5)
        tabs = [
            {
                "id": t.get("id"),
                "type": t.get("type"),
                "title": t.get("title"),
                "url": t.get("url"),
            }
            for t in (tabs_raw if isinstance(tabs_raw, list) else [])
            if t.get("type") == "page"
        ]
        result["running"] = True
        result["version"] = {
            "Browser": version.get("Browser"),
            "Protocol-Version": version.get("Protocol-Version"),
            "webSocketDebuggerUrl": version.get("webSocketDebuggerUrl"),
        }
        result["tabs"] = tabs
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        pass
    return result


def _save_pid(cfg: SupergravityConfig, pid: int) -> None:
    cfg.pid_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.pid_file.write_text(str(pid), encoding="utf-8")


def stop_isolated_chrome(config: SupergravityConfig | None = None) -> dict[str, Any]:
    """Stop ONLY Chrome processes explicitly using Supergravity's isolated --user-data-dir."""
    cfg = config or load_config()
    stopped_pids: list[int] = []
    profile_str = str(cfg.profile_dir)

    if platform.system() == "Windows":
        ps_cmd = (
            "$target = [Regex]::Escape($env:SUPERGRAVITY_TARGET_PROFILE);"
            "Get-CimInstance Win32_Process | "
            "Where-Object { ($_.Name -match '^(chrome|chromium|msedge)\\.exe$') -and ($_.CommandLine -match $target) } | "
            "Select-Object -ExpandProperty ProcessId"
        )
        env = os.environ.copy()
        env["SUPERGRAVITY_TARGET_PROFILE"] = profile_str
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for line in proc.stdout.splitlines():
            line = line.strip()
            if line.isdigit():
                pid = int(line)
                res = subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if res.returncode == 0:
                    stopped_pids.append(pid)
    else:
        proc = subprocess.run(
            ["ps", "-eo", "pid=,args="],
            capture_output=True,
            text=True,
        )
        for line in proc.stdout.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) != 2 or not parts[0].isdigit():
                continue
            pid_int, cmdline = int(parts[0]), parts[1]
            if profile_str in cmdline and any(b in cmdline.lower() for b in ("chrome", "chromium", "msedge")):
                with contextlib.suppress(OSError):
                    os.kill(pid_int, signal.SIGTERM)
                    stopped_pids.append(pid_int)

    if cfg.pid_file.exists():
        with contextlib.suppress(OSError):
            cfg.pid_file.unlink()

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not cdp_status(cfg)["running"]:
            break
        time.sleep(0.2)

    return {"stopped_pids": stopped_pids, "running": cdp_status(cfg)["running"]}


def launch_chrome_with_proc(
    *,
    headless: bool,
    config: SupergravityConfig | None = None,
    urls: list[str] | None = None,
) -> tuple[dict[str, Any], subprocess.Popen[bytes] | None]:
    """Launch isolated Chrome with remote debugging enabled."""
    cfg = config or load_config()
    status = cdp_status(cfg)
    if status["running"]:
        return {"action": "already_running", **status}, None

    chrome_exe = cfg.chrome_path or find_chrome()
    if chrome_exe is None:
        return {
            "action": "chrome_not_found",
            "running": False,
            "error": (
                "Google Chrome / Chromium not found. Install Chrome or set "
                "SUPERGRAVITY_CHROME_PATH to your browser executable."
            ),
            **status,
        }, None

    cfg.ensure_dirs()
    cmd = [
        str(chrome_exe),
        f"--remote-debugging-port={cfg.cdp_port}",
        f"--remote-debugging-address={cfg.cdp_host}",
        f"--user-data-dir={cfg.profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
    ]
    if headless:
        cmd.extend(["--headless=new", "--disable-gpu"])
    else:
        cmd.append("--new-window")
    cmd.extend(urls if urls else ["about:blank"])

    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }

    if platform.system() == "Windows":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        if headless:
            creationflags = (
                subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NEW_PROCESS_GROUP
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            startupinfo.wShowWindow = 0
        else:
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
            startupinfo.wShowWindow = 1
        popen_kwargs["creationflags"] = creationflags
        popen_kwargs["startupinfo"] = startupinfo
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)
    _save_pid(cfg, proc.pid)

    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        status = cdp_status(cfg)
        if status["running"]:
            return {
                "action": "started_headless" if headless else "started_visible",
                "pid": proc.pid,
                **status,
            }, proc
        time.sleep(0.25)

    return {"action": "start_timeout", "pid": proc.pid, **cdp_status(cfg)}, proc


def launch_chrome(
    *,
    headless: bool,
    config: SupergravityConfig | None = None,
    urls: list[str] | None = None,
) -> dict[str, Any]:
    out, _ = launch_chrome_with_proc(headless=headless, config=config, urls=urls)
    return out


def open_tab(
    url: str,
    *,
    config: SupergravityConfig | None = None,
    auto_start: bool = True,
) -> dict[str, Any]:
    """Open a background tab over CDP, starting headless Chrome if needed."""
    cfg = config or load_config()
    status = cdp_status(cfg)
    if not status["running"]:
        if not auto_start:
            return {"error": "cdp_not_running", **status}
        launch_res = launch_chrome(headless=True, config=cfg)
        if not launch_res.get("running"):
            return {"error": "failed_to_start_headless", **launch_res}

    encoded = urllib.parse.quote(url, safe="")
    endpoint = f"http://{cfg.cdp_host}:{cfg.cdp_port}/json/new?{encoded}"
    tab = _http_json(endpoint, method="PUT", timeout=5.0)
    return {
        "action": "opened_tab",
        "tab": {"id": tab.get("id"), "url": tab.get("url"), "title": tab.get("title")},
    }


@contextlib.asynccontextmanager
async def cdp_session(
    config: SupergravityConfig | None = None,
    *,
    require_initialized: bool = True,
) -> AsyncIterator[dict[str, Any]]:
    """Ensure headless Chrome CDP is up for the duration of a job, cleaning up if we started it."""
    cfg = config or load_config()
    status = cdp_status(cfg)
    if require_initialized and not status.get("profile_initialized"):
        yield {
            "ok": False,
            "status": "auth_required",
            "message": (
                f"Isolated Chrome profile ({cfg.profile_dir}) is not signed in yet. "
                "Run `supergravity login` once to sign into your Google AI Ultra account."
            ),
            "cdp": status,
        }
        return

    started_by_us = not status.get("running")
    if started_by_us:
        launched = launch_chrome(headless=True, config=cfg)
        if not launched.get("running"):
            yield {
                "ok": False,
                "status": "error",
                "message": launched.get("error") or "Failed to launch headless Chrome CDP.",
                "cdp": launched,
            }
            return
        status = launched

    try:
        yield {"ok": True, "cdp": status, "config": cfg}
    finally:
        if started_by_us:
            stop_isolated_chrome(cfg)
