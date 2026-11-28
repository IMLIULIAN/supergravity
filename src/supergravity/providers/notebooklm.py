"""Bridge for NotebookLM Ultra via `notebooklm-mcp-cli` (`nlm`)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from supergravity.config import SupergravityConfig, load_config


class NotebookLMProvider:
    """Unified async wrapper around the `nlm` CLI (`notebooklm-mcp-cli`)."""

    provider_id = "notebooklm"

    def __init__(self, config: SupergravityConfig | None = None) -> None:
        self.config = config or load_config()

    def _missing_payload(self) -> dict[str, Any]:
        return {
            "status": "not_installed",
            "error": (
                "`nlm` (notebooklm-mcp-cli) was not found on PATH or in uv tools. "
                "Install it with `uv tool install notebooklm-mcp-cli` or run "
                "`supergravity install --install-extras`."
            ),
        }

    async def run_nlm(self, args: list[str], *, timeout: int = 120) -> dict[str, Any]:
        nlm_bin = self.config.nlm_bin
        if nlm_bin is None or not nlm_bin.is_file():
            return self._missing_payload()
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["NO_COLOR"] = "1"
        env["RICH_FORCE_TERMINAL"] = "0"
        try:
            proc = await asyncio.create_subprocess_exec(
                str(nlm_bin),
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            return {"status": "timeout", "error": f"`nlm {' '.join(args[:2])}` timed out after {timeout}s."}
        except OSError as exc:
            return {"status": "error", "error": str(exc)}

        stdout = stdout_b.decode("utf-8", errors="replace").strip()
        stderr = stderr_b.decode("utf-8", errors="replace").strip()
        parsed: Any = None
        if stdout:
            try:
                parsed = json.loads(stdout)
            except ValueError:
                parsed = None
        return {
            "status": "ok" if proc.returncode == 0 else "error",
            "returncode": proc.returncode,
            "data": parsed if parsed is not None else stdout,
            "stderr": stderr if proc.returncode != 0 else "",
        }

    async def auth_check(self) -> dict[str, Any]:
        res = await self.run_nlm(["login", "--check"], timeout=30)
        if res["status"] == "not_installed":
            return res
        if res["status"] != "ok":
            return {
                "status": "auth_required",
                "message": "NotebookLM authentication is missing or expired. Run `supergravity login`.",
                "details": res,
            }
        return {"status": "ok", "authenticated": True, "details": res.get("data")}

    async def sync_cookies_from_cdp(self) -> dict[str, Any]:
        cdp_url = f"http://{self.config.cdp_host}:{self.config.cdp_port}"
        res = await self.run_nlm(
            ["login", "--provider", "openclaw", "--cdp-url", cdp_url, "--storage", "protected"],
            timeout=60,
        )
        if res["status"] == "ok":
            return res
        return await self.run_nlm(["login", "--storage", "protected"], timeout=90)

    async def list_notebooks(self) -> dict[str, Any]:
        return await self.run_nlm(["notebook", "list"], timeout=45)

    async def create_notebook(self, title: str) -> dict[str, Any]:
        return await self.run_nlm(["notebook", "create", title], timeout=45)

    async def add_source(
        self,
        *,
        notebook_id: str,
        url: str = "",
        file_path: str = "",
        text: str = "",
        wait: bool = True,
    ) -> dict[str, Any]:
        args = ["source", "add", notebook_id]
        if url:
            args.extend(["--url", url])
        elif file_path:
            p = Path(file_path).expanduser()
            if not p.is_file():
                return {"status": "error", "error": f"Source file not found: {p}"}
            args.extend(["--file", str(p)])
        elif text:
            args.extend(["--text", text])
        else:
            return {"status": "error", "error": "Provide one of url, file_path, or text."}
        if wait:
            args.append("--wait")
        return await self.run_nlm(args, timeout=180)

    async def query(self, *, notebook_id: str, question: str) -> dict[str, Any]:
        return await self.run_nlm(["notebook", "query", notebook_id, question], timeout=120)

    async def research_start(self, *, notebook_id: str, topic: str, mode: str = "fast") -> dict[str, Any]:
        return await self.run_nlm(
            ["research", "start", topic, "--notebook-id", notebook_id, "--mode", mode],
            timeout=90,
        )

    async def studio_status(self, *, notebook_id: str) -> dict[str, Any]:
        return await self.run_nlm(["studio", "status", notebook_id], timeout=60)

    async def download_artifact(
        self,
        *,
        notebook_id: str,
        artifact_type: str,
        output_path: str = "",
    ) -> dict[str, Any]:
        args = ["download", artifact_type, notebook_id]
        if output_path:
            dest = Path(output_path).expanduser()
            dest.parent.mkdir(parents=True, exist_ok=True)
            args.extend(["--output", str(dest)])
        return await self.run_nlm(args, timeout=180)
