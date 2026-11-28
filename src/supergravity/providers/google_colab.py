"""Headless CDP & official colab-mcp bridge for Google Colab Pro+ (with mandatory runtime cleanup)."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import platform
import re
import sys
import time
from pathlib import Path
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from playwright.async_api import async_playwright

from supergravity.core.browser_session import cdp_status, launch_chrome, stop_isolated_chrome
from supergravity.core.provider_base import BaseWebProvider

_JS_OPEN_MANAGE_SESSIONS = """() => {
    const items = [];
    const seen = new Set();
    const walk = (root, d = 0) => {
        if (!root || d > 8) return;
        for (const el of root.querySelectorAll('[role="menuitem"], .goog-menuitem, md-menu-item')) {
            if (seen.has(el)) continue;
            seen.add(el);
            items.push(el);
        }
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) walk(el.shadowRoot, d + 1);
        }
    };
    walk(document);
    for (const el of items) {
        const txt = (el.innerText || el.textContent || '').trim();
        if (/manage sessions|管理会话/i.test(txt)) {
            el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
            el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
            el.click();
            return el.id || el.getAttribute('command') || 'clicked';
        }
    }
    return null;
}"""

_JS_HAS_SESSIONS_DIALOG = """() => {
    let found = false;
    const walk = (root, d = 0) => {
        if (!root || d > 8 || found) return;
        if (root.querySelector && root.querySelector('colab-sessions-dialog')) {
            found = true;
            return;
        }
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) walk(el.shadowRoot, d + 1);
        }
    };
    walk(document);
    return found;
}"""

_JS_READ_ACTIVE_SESSIONS = """() => {
    const collectText = (el, d = 0) => {
        if (!el || d > 6) return '';
        let out = el.innerText || '';
        if (el.shadowRoot) {
            for (const child of el.shadowRoot.children) {
                out += ' ' + collectText(child, d + 1);
            }
        }
        return out;
    };
    const findDialogs = (root, d = 0, acc = []) => {
        if (!root || d > 8) return acc;
        for (const el of root.querySelectorAll('*')) {
            if ((el.tagName || '').toLowerCase() === 'colab-sessions-dialog') acc.push(el);
            if (el.shadowRoot) findDialogs(el.shadowRoot, d + 1, acc);
        }
        return acc;
    };
    const findSessionEls = (root, d = 0, acc = [], seen = new Set()) => {
        if (!root || d > 8) return acc;
        if (root.shadowRoot) findSessionEls(root.shadowRoot, d + 1, acc, seen);
        for (const el of root.querySelectorAll('*')) {
            if ((el.tagName || '').toLowerCase() === 'colab-session' && !seen.has(el)) {
                seen.add(el);
                acc.push(el);
            }
            if (el.shadowRoot) findSessionEls(el.shadowRoot, d + 1, acc, seen);
        }
        return acc;
    };
    const findButtons = (root, d = 0, acc = []) => {
        if (!root || d > 6) return acc;
        if (root.shadowRoot) findButtons(root.shadowRoot, d + 1, acc);
        for (const b of root.querySelectorAll('md-icon-button, mwc-icon-button, md-filled-button, md-text-button, button, [role="button"]')) {
            acc.push(b);
        }
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) findButtons(el.shadowRoot, d + 1, acc);
        }
        return acc;
    };

    const sessions = [];
    for (const dlg of findDialogs(document)) {
        for (const row of findSessionEls(dlg)) {
            const rawSummary = (
                collectText(row) + ' ' + (row.shadowRoot ? row.shadowRoot.innerHTML.replace(/<[^>]+>/g, ' ') : '')
            ).trim().replace(/\\s+/g, ' ').slice(0, 200);
            const btns = [];
            findButtons(row, 0, btns);
            let btnLabel = '';
            for (const b of btns) {
                const lbl = (
                    (b.getAttribute('aria-label') || '') + ' ' +
                    (b.getAttribute('data-aria-label') || '') + ' ' +
                    (b.getAttribute('title') || '') + ' ' +
                    (b.innerText || b.textContent || '')
                ).trim().replace(/\\s+/g, ' ');
                if (/terminate|delete_forever|终止/i.test(lbl)) {
                    btnLabel = lbl.slice(0, 120);
                    break;
                }
            }
            sessions.push({ index: sessions.length, summary: rawSummary, button: btnLabel });
        }
    }
    return sessions;
}"""

_JS_CLICK_TERMINATE_SESSION = """(targetIndex) => {
    const findDialogs = (root, d = 0, acc = []) => {
        if (!root || d > 8) return acc;
        for (const el of root.querySelectorAll('*')) {
            if ((el.tagName || '').toLowerCase() === 'colab-sessions-dialog') acc.push(el);
            if (el.shadowRoot) findDialogs(el.shadowRoot, d + 1, acc);
        }
        return acc;
    };
    const findSessionEls = (root, d = 0, acc = [], seen = new Set()) => {
        if (!root || d > 8) return acc;
        if (root.shadowRoot) findSessionEls(root.shadowRoot, d + 1, acc, seen);
        for (const el of root.querySelectorAll('*')) {
            if ((el.tagName || '').toLowerCase() === 'colab-session' && !seen.has(el)) {
                seen.add(el);
                acc.push(el);
            }
            if (el.shadowRoot) findSessionEls(el.shadowRoot, d + 1, acc, seen);
        }
        return acc;
    };
    const findButtons = (root, d = 0, acc = []) => {
        if (!root || d > 6) return acc;
        if (root.shadowRoot) findButtons(root.shadowRoot, d + 1, acc);
        for (const b of root.querySelectorAll('md-icon-button, mwc-icon-button, md-filled-button, md-text-button, button, [role="button"]')) {
            acc.push(b);
        }
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) findButtons(el.shadowRoot, d + 1, acc);
        }
        return acc;
    };

    const allRows = [];
    for (const dlg of findDialogs(document)) {
        findSessionEls(dlg, 0, allRows, new Set());
    }
    const row = allRows[targetIndex];
    if (!row) return { clicked: false, reason: 'row_not_found' };
    const btns = [];
    findButtons(row, 0, btns);
    for (const b of btns) {
        const lbl = (
            (b.innerText || b.textContent || '') + ' ' +
            (b.getAttribute('aria-label') || '') + ' ' +
            (b.getAttribute('data-aria-label') || '') + ' ' +
            (b.getAttribute('title') || '')
        ).trim().replace(/\\s+/g, ' ');
        if (/terminate|delete_forever|终止/i.test(lbl) && !b.disabled) {
            const innerBtn = b.shadowRoot && b.shadowRoot.querySelector('button');
            (innerBtn || b).click();
            return { clicked: true, label: lbl.slice(0, 120) };
        }
    }
    return { clicked: false, reason: 'button_not_found' };
}"""

_JS_CONFIRM_TERMINATE_DIALOG = """() => {
    const containsSessionsDialog = (root, d = 0) => {
        if (!root || d > 6) return false;
        if (root.querySelector && root.querySelector('colab-sessions-dialog')) return true;
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot && containsSessionsDialog(el.shadowRoot, d + 1)) return true;
        }
        return false;
    };
    const findButtons = (root, d = 0, acc = []) => {
        if (!root || d > 5) return acc;
        if (root.shadowRoot) findButtons(root.shadowRoot, d + 1, acc);
        for (const b of root.querySelectorAll('md-filled-button, md-text-button, mwc-button, button')) acc.push(b);
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) findButtons(el.shadowRoot, d + 1, acc);
        }
        return acc;
    };
    const openDialogs = [];
    const walkDialogs = (root, d = 0) => {
        if (!root || d > 8) return;
        for (const el of root.querySelectorAll('md-dialog, mwc-dialog, dialog, [role="dialog"]')) {
            const tag = (el.tagName || '').toLowerCase();
            if (el.open === true || el.hasAttribute('open') || tag === 'dialog' || el.getAttribute('role') === 'dialog') {
                openDialogs.push(el);
            }
        }
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) walkDialogs(el.shadowRoot, d + 1);
        }
    };
    walkDialogs(document);
    for (const dlg of openDialogs) {
        if (containsSessionsDialog(dlg) || (dlg.shadowRoot && containsSessionsDialog(dlg.shadowRoot))) continue;
        const btns = [];
        findButtons(dlg, 0, btns);
        for (const b of btns) {
            const txt = (b.innerText || b.textContent || '').trim();
            if (/^(yes|ok|confirm|terminate|确定|终止)$/i.test(txt) && !b.disabled) {
                const innerBtn = b.shadowRoot && b.shadowRoot.querySelector('button');
                (innerBtn || b).click();
                return txt;
            }
        }
    }
    return null;
}"""


def _serialize_tool(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "input_schema", None)
    if schema is None:
        schema = getattr(tool, "inputSchema", None)
    return {
        "name": getattr(tool, "name", ""),
        "description": getattr(tool, "description", "") or "",
        "inputSchema": schema or {},
    }


def _tool_schema(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "input_schema", None)
    if schema is None:
        schema = getattr(tool, "inputSchema", None)
    return schema if isinstance(schema, dict) else {}


def _is_tool_error(res: Any) -> bool:
    return bool(getattr(res, "is_error", False) or getattr(res, "isError", False))


def _extract_result_payload(result: Any) -> Any:
    structured = getattr(result, "structured_content", None)
    if structured is None:
        structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    texts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text is not None:
            texts.append(text)
    if len(texts) == 1:
        try:
            return json.loads(texts[0])
        except ValueError:
            return texts[0]
    return texts


def _pick_tool_args(schema: dict[str, Any], code: str, cell_index: int = 0) -> dict[str, Any]:
    props = schema.get("properties") if isinstance(schema, dict) else {}
    if not isinstance(props, dict):
        return {"code": code}
    args: dict[str, Any] = {}
    for key in ("code", "source", "content", "cell_source", "text"):
        if key in props:
            args[key] = code
            break
    if not args:
        required = schema.get("required") or []
        first_key = required[0] if required else next(iter(props.keys()), "code")
        args[first_key] = code
    if "cellIndex" in props:
        args["cellIndex"] = cell_index
    if "language" in props:
        args["language"] = "python"
    if "cell_type" in props:
        args["cell_type"] = "code"
    return args


class GoogleColabProvider(BaseWebProvider):
    """Wraps official `colab-mcp` + headless CDP for Google Colab Pro+ GPU/TPU workloads."""

    provider_id = "colab"

    def _sibling_python(self, colab_bin: Path) -> Path | None:
        exe = "python.exe" if platform.system() == "Windows" else "python"
        candidate = colab_bin.parent / exe
        if candidate.is_file():
            return candidate
        if platform.system() != "Windows":
            cand3 = colab_bin.parent / "python3"
            if cand3.is_file():
                return cand3
        return None

    def _server_params(self, use_cdp_browser: bool = True) -> StdioServerParameters | None:
        colab_bin = self.config.colab_mcp_bin
        if colab_bin is None or not colab_bin.is_file():
            return None
        self.config.colab_log_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["SUPERGRAVITY_HOME"] = str(self.config.home)
        env["SUPERGRAVITY_PROFILE_DIR"] = str(self.config.profile_dir)
        env["SUPERGRAVITY_CDP_HOST"] = self.config.cdp_host
        env["SUPERGRAVITY_CDP_PORT"] = str(self.config.cdp_port)

        colab_py = self._sibling_python(colab_bin)
        if use_cdp_browser and colab_py is not None:
            bootstrap = (
                "import subprocess, sys, webbrowser\n"
                "def _cdp_open(url, new=0, autoraise=True):\n"
                f"    subprocess.run([{sys.executable!r}, '-m', 'supergravity.core.open_tab_entry', '--url', url], "
                "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, "
                "creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n"
                "    return True\n"
                "webbrowser.open = _cdp_open\n"
                "webbrowser.open_new = _cdp_open\n"
                "webbrowser.open_new_tab = _cdp_open\n"
                "import colab_mcp\n"
                f"sys.argv = ['colab-mcp', '--log', {str(self.config.colab_log_dir)!r}]\n"
                "colab_mcp.main()\n"
            )
            return StdioServerParameters(command=str(colab_py), args=["-c", bootstrap], env=env)

        return StdioServerParameters(
            command=str(colab_bin),
            args=["--log", str(self.config.colab_log_dir)],
            env=env,
        )

    async def tools(self) -> dict[str, Any]:
        params = self._server_params(use_cdp_browser=False)
        if params is None:
            return {
                "status": "not_installed",
                "error": (
                    "Official `colab-mcp` binary not found. "
                    "Install it via `uv tool install git+https://github.com/googlecolab/colab-mcp.git` "
                    "or run `supergravity install --install-extras`."
                ),
            }
        async with asyncio.timeout(25):
            async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                init = await session.initialize()
                listed = await session.list_tools()
                server_info = getattr(init, "server_info", None) or getattr(init, "serverInfo", None)
                return {
                    "status": "ok",
                    "server": getattr(server_info, "name", "ColabMCP"),
                    "executable": str(self.config.colab_mcp_bin),
                    "tool_count": len(listed.tools),
                    "tools": [_serialize_tool(t) for t in listed.tools],
                }

    @contextlib.asynccontextmanager
    async def _colab_loopback_permissions(self, pw_browser: Any) -> Any:
        """Keep Colab origins granted loopback/local-network access while connected over CDP.

        Chrome 142+ (Local Network Access / loopback-network) auto-denies localhost WebSocket
        connections from HTTPS origins in headless mode, and CDP reverts `Browser.setPermission`
        overrides immediately when the CDP session detaches.
        """
        granted: list[str] = []
        origins = ("https://colab.research.google.com", "https://colab.google.com")
        ctx = pw_browser.contexts[0] if getattr(pw_browser, "contexts", None) else None
        if ctx is not None and hasattr(ctx, "grant_permissions"):
            for origin in origins:
                with contextlib.suppress(Exception):
                    await ctx.grant_permissions(["local-network-access"], origin=origin)
                    granted.append(f"local-network-access@{origin}")

        cdp = None
        if not granted:
            with contextlib.suppress(Exception):
                cdp = await pw_browser.new_browser_cdp_session()
                for perm_name in ("loopback-network", "local-network-access"):
                    for origin in origins:
                        with contextlib.suppress(Exception):
                            await cdp.send(
                                "Browser.setPermission",
                                {
                                    "permission": {"name": perm_name},
                                    "setting": "granted",
                                    "origin": origin,
                                },
                            )
                            granted.append(f"{perm_name}@{origin}")
        try:
            yield granted
        finally:
            if cdp is not None:
                with contextlib.suppress(Exception):
                    await cdp.detach()

    async def _try_accept_colab_dialog(self, pw_browser: Any) -> tuple[list[str], str | None]:
        clicked: list[str] = []
        diag: str | None = None
        for page in pw_browser.contexts[0].pages:
            url = page.url or ""
            if "colab.research.google.com" not in url and "colab.google.com" not in url:
                continue
            if "/notebooks/empty.ipynb" not in url and "mcpProxyToken=" not in url:
                continue
            res = None
            with contextlib.suppress(Exception):
                res = await page.evaluate(
                    """() => {
                        const dialogs = [];
                        const walk = (root, depth=0) => {
                            if (!root || depth > 6) return;
                            for (const el of root.querySelectorAll('*')) {
                                const tag = (el.tagName || '').toLowerCase();
                                const isDlg = tag === 'md-dialog' || tag === 'mwc-dialog' || tag === 'dialog' || el.getAttribute('role') === 'dialog';
                                if (isDlg && (el.open === true || el.hasAttribute('open') || tag === 'dialog')) dialogs.push(el);
                                if (el.shadowRoot) walk(el.shadowRoot, depth + 1);
                            }
                        };
                        walk(document);
                        for (const dlg of dialogs) {
                            const cls = (dlg.className || '').toString();
                            const txt = (dlg.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 220);
                            if (!cls.includes('local-mcp-connect-dialog') && !/mcp|proxy|terms|service|local|本地/i.test(txt)) continue;
                            const btnEls = [];
                            const walkBtns = (r, d=0) => {
                                if (!r || d > 5) return;
                                for (const b of r.querySelectorAll('md-filled-button, md-text-button, mwc-button, button, [role="button"]')) btnEls.push(b);
                                for (const el of r.querySelectorAll('*')) if (el.shadowRoot) walkBtns(el.shadowRoot, d + 1);
                            };
                            walkBtns(dlg);
                            for (const label of ['Connect', 'Agree', 'Allow', 'Continue', '连接', '同意', '允许', '继续']) {
                                const target = btnEls.find(b => ((b.innerText || b.textContent || '').trim().toLowerCase()) === label.toLowerCase());
                                if (target && !target.disabled) {
                                    const innerBtn = target.shadowRoot && target.shadowRoot.querySelector('button');
                                    (innerBtn || target).click();
                                    return { clicked: (cls.includes('local-mcp') ? 'mcp_dialog:' : 'dialog:') + label, diag: txt };
                                }
                            }
                            return { clicked: null, diag: txt };
                        }
                        return { clicked: null, diag: null };
                    }"""
                )
            if isinstance(res, dict):
                if res.get("diag"):
                    diag = res["diag"]
                if res.get("clicked"):
                    clicked.append(res["clicked"])
                    return clicked, diag
        return clicked, diag

    async def _open_manage_sessions_dialog(self, page: Any) -> bool:
        runtime_btn = page.locator("#runtime-menu-button")
        if await runtime_btn.count() == 0:
            await page.goto(
                "https://colab.research.google.com/notebooks/empty.ipynb",
                wait_until="domcontentloaded",
                timeout=25000,
            )
            await runtime_btn.first.wait_for(state="attached", timeout=15000)

        if await page.evaluate(_JS_HAS_SESSIONS_DIALOG):
            return True

        await runtime_btn.first.click()
        await asyncio.sleep(0.6)
        clicked = await page.evaluate(_JS_OPEN_MANAGE_SESSIONS)
        if not clicked:
            return False

        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if await page.evaluate(_JS_HAS_SESSIONS_DIALOG):
                # Session rows render lazily after dialog mount; wait to avoid false 0-session reads.
                await asyncio.sleep(5.0)
                return True
            await asyncio.sleep(0.3)
        return False

    async def _terminate_sessions_on_page(self, page: Any, *, only_temp: bool = False) -> dict[str, Any]:
        opened = await self._open_manage_sessions_dialog(page)
        if not opened:
            return {
                "dialog_opened": False,
                "sessions_before": [],
                "sessions_after": [],
                "terminated_count": 0,
                "active_count_after": 0,
            }

        before = await page.evaluate(_JS_READ_ACTIVE_SESSIONS)
        before = before if isinstance(before, list) else []
        temp_re = re.compile(r"(scratchpad|empty\.ipynb|untitled)", re.IGNORECASE)
        clicked_rows: list[str] = []

        for _ in range(12):
            sessions = await page.evaluate(_JS_READ_ACTIVE_SESSIONS)
            sessions = sessions if isinstance(sessions, list) else []
            targets = (
                [s for s in sessions if temp_re.search(f"{s.get('summary', '')} {s.get('button', '')}")]
                if only_temp
                else sessions
            )
            if not targets:
                break
            prev_count = len(sessions)
            target = targets[0]
            click_res = await page.evaluate(_JS_CLICK_TERMINATE_SESSION, target["index"])
            if not isinstance(click_res, dict) or not click_res.get("clicked"):
                break
            clicked_rows.append(click_res.get("label") or target.get("summary") or f"index:{target['index']}")
            await asyncio.sleep(0.8)
            await page.evaluate(_JS_CONFIRM_TERMINATE_DIALOG)
            wait_deadline = time.monotonic() + 10.0
            while time.monotonic() < wait_deadline:
                await asyncio.sleep(0.6)
                cur = await page.evaluate(_JS_READ_ACTIVE_SESSIONS)
                if isinstance(cur, list) and len(cur) < prev_count:
                    break

        after = await page.evaluate(_JS_READ_ACTIVE_SESSIONS)
        after = after if isinstance(after, list) else []
        return {
            "dialog_opened": True,
            "sessions_before": before,
            "sessions_after": after,
            "clicked_rows": clicked_rows,
            "terminated_count": max(0, len(before) - len(after)),
            "active_count_after": len(after),
        }

    async def _cleanup_temp_tabs(self, cdp_url: str, *, keep_alive: bool, close_tabs: bool) -> None:
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(cdp_url)
                pages = list(browser.contexts[0].pages)
                temp_pages = [
                    p
                    for p in pages
                    if "/notebooks/empty.ipynb" in (p.url or "") or "mcpProxyToken=" in (p.url or "")
                ]
                if not keep_alive and temp_pages:
                    with contextlib.suppress(Exception):
                        await self._terminate_sessions_on_page(temp_pages[0], only_temp=True)
                if close_tabs:
                    for page in temp_pages:
                        with contextlib.suppress(Exception):
                            await page.close()
        except Exception:
            pass

    async def connect_and_run(
        self,
        *,
        code: str,
        timeout: float = 60.0,
        keep_alive: bool = False,
    ) -> dict[str, Any]:
        params = self._server_params(use_cdp_browser=True)
        if params is None:
            return {
                "status": "not_installed",
                "error": (
                    "Official `colab-mcp` binary not found. "
                    "Install via `uv tool install git+https://github.com/googlecolab/colab-mcp.git`."
                ),
            }

        cdp = cdp_status(self.config)
        if not cdp.get("profile_initialized"):
            return {
                "status": "auth_required",
                "message": (
                    f"Isolated Chrome profile ({self.config.profile_dir}) is not signed in yet. "
                    "Run `supergravity login` once."
                ),
                "cdp": cdp,
            }

        started_by_us = not cdp.get("running")
        if started_by_us:
            launch = launch_chrome(headless=True, config=self.config)
            if not launch.get("running"):
                return {"status": "error", "error": "Failed to start headless Chrome CDP.", "cdp": launch}
            cdp = launch

        cdp_url = cdp["cdp_url"]
        try:
            try:
                async with asyncio.timeout(timeout + 15.0):
                    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                        await session.initialize()
                        initial_tools = await session.list_tools()
                        initial_names = [t.name for t in initial_tools.tools]
                        if "open_colab_browser_connection" not in initial_names:
                            return {
                                "status": "error",
                                "error": "open_colab_browser_connection tool not exposed by colab-mcp",
                                "tools": initial_names,
                            }

                        deadline = time.monotonic() + timeout
                        dynamic_tools: list[Any] = []
                        conn_res = None
                        clicked_actions: list[str] = []
                        last_dialog: str | None = None
                        last_click_at = 0.0
                        conn_task: asyncio.Task[Any] | None = None

                        async with async_playwright() as pw:
                            pw_browser = await pw.chromium.connect_over_cdp(cdp_url)
                            async with self._colab_loopback_permissions(pw_browser):
                                conn_task = asyncio.create_task(session.call_tool("open_colab_browser_connection", {}))
                                while time.monotonic() < deadline:
                                    cur_cdp = cdp_status(self.config)
                                    for tab in cur_cdp.get("tabs", []):
                                        tab_url = tab.get("url") or ""
                                        if "accounts.google.com" in tab_url:
                                            conn_task.cancel()
                                            return {
                                                "status": "auth_required",
                                                "message": "Colab redirected to accounts.google.com. Run `supergravity login`.",
                                                "tab_url": tab_url,
                                            }

                                    if not clicked_actions or time.monotonic() - last_click_at >= 3.0:
                                        clicks, diag = await self._try_accept_colab_dialog(pw_browser)
                                        if clicks:
                                            clicked_actions.extend(clicks)
                                            last_click_at = time.monotonic()
                                        if diag:
                                            last_dialog = diag

                                    listed = await session.list_tools()
                                    if any(t.name != "open_colab_browser_connection" for t in listed.tools):
                                        dynamic_tools = list(listed.tools)
                                        break

                                    if conn_task.done():
                                        with contextlib.suppress(Exception):
                                            conn_res = conn_task.result()
                                        await asyncio.sleep(0.8)
                                        listed = await session.list_tools()
                                        if any(t.name != "open_colab_browser_connection" for t in listed.tools):
                                            dynamic_tools = list(listed.tools)
                                            break
                                        if not clicked_actions and time.monotonic() + 5.0 < deadline:
                                            conn_task = asyncio.create_task(
                                                session.call_tool("open_colab_browser_connection", {})
                                            )
                                        else:
                                            break
                                    await asyncio.sleep(1.0)

                                if conn_task is not None and not conn_task.done():
                                    conn_task.cancel()

                                if not dynamic_tools:
                                    return {
                                        "status": "connection_timeout",
                                        "message": "Colab frontend did not establish a WebSocket MCP bridge within timeout.",
                                        "clicked_actions": clicked_actions,
                                        "last_dialog": last_dialog,
                                        "connection_result": _extract_result_payload(conn_res) if conn_res is not None else None,
                                        "cdp": cdp_status(self.config),
                                    }

                                tool_map = {t.name: t for t in dynamic_tools}
                                add_tool = next(
                                    (tool_map[k] for k in ("add_code_cell", "insert_code_cell", "add_cell") if k in tool_map),
                                    None,
                                )
                                run_tool = next(
                                    (tool_map[k] for k in ("run_code_cell", "execute_cell", "run_cell") if k in tool_map),
                                    None,
                                )
                                if not add_tool and not run_tool:
                                    return {
                                        "status": "connected_no_exec_tool",
                                        "clicked_actions": clicked_actions,
                                        "tools": [_serialize_tool(t) for t in dynamic_tools],
                                    }

                                steps: dict[str, Any] = {
                                    "dynamic_tools": [t.name for t in dynamic_tools],
                                    "clicked_actions": clicked_actions,
                                }
                                has_error = False
                                if add_tool:
                                    add_args = _pick_tool_args(_tool_schema(add_tool), code, cell_index=0)
                                    add_res = await session.call_tool(add_tool.name, add_args)
                                    steps["add_cell"] = _extract_result_payload(add_res)
                                    if _is_tool_error(add_res):
                                        has_error = True

                                if run_tool and not has_error:
                                    run_props = _tool_schema(run_tool).get("properties", {})
                                    run_args: dict[str, Any] = {}
                                    add_out = steps.get("add_cell")
                                    extracted_id = None
                                    if isinstance(add_out, dict):
                                        for k in ("newCellId", "cellId", "cell_id", "id", "index", "cell_index"):
                                            if k in add_out:
                                                extracted_id = add_out[k]
                                                break
                                    elif isinstance(add_out, str) and add_out.strip():
                                        m = re.search(r"([A-Za-z0-9_-]{6,})$", add_out.strip())
                                        extracted_id = m.group(1) if m else add_out.strip()
                                    if extracted_id is None and "get_cells" in tool_map:
                                        gc = _extract_result_payload(await session.call_tool("get_cells", {}))
                                        if isinstance(gc, dict) and isinstance(gc.get("cells"), list) and gc["cells"]:
                                            extracted_id = gc["cells"][0].get("id")
                                    for id_key in ("cellId", "cell_id", "id", "index", "cell_index"):
                                        if id_key in run_props and extracted_id is not None:
                                            run_args[id_key] = extracted_id
                                            break
                                    if not run_args and "code" in run_props:
                                        run_args["code"] = code
                                    run_res = await session.call_tool(run_tool.name, run_args)
                                    steps["run_cell"] = _extract_result_payload(run_res)
                                    if _is_tool_error(run_res):
                                        has_error = True

                                if "get_cells" in tool_map:
                                    gc_props = _tool_schema(tool_map["get_cells"]).get("properties", {})
                                    gc_args = {"includeOutputs": True} if "includeOutputs" in gc_props else {}
                                    cells_res = await session.call_tool("get_cells", gc_args)
                                    steps["cells"] = _extract_result_payload(cells_res)

                                return {"status": "error" if has_error else "ok", **steps}
            except TimeoutError:
                return {
                    "status": "connection_timeout",
                    "message": f"Colab MCP operation timed out after {timeout}s.",
                    "cdp": cdp_status(self.config),
                }
        finally:
            await self._cleanup_temp_tabs(
                cdp_url, keep_alive=keep_alive, close_tabs=(not started_by_us and not keep_alive)
            )
            if started_by_us:
                stop_isolated_chrome(self.config)

    async def _run_sessions_action(
        self,
        *,
        terminate_all: bool,
        close_colab_tabs: bool = False,
        timeout: float = 35.0,
    ) -> dict[str, Any]:
        cdp = cdp_status(self.config)
        if not cdp.get("profile_initialized"):
            return {
                "status": "auth_required",
                "message": (
                    f"Isolated Chrome profile ({self.config.profile_dir}) is not signed in yet. "
                    "Run `supergravity login` once."
                ),
                "cdp": cdp,
            }

        started_by_us = not cdp.get("running")
        if started_by_us:
            launch = launch_chrome(headless=True, config=self.config)
            if not launch.get("running"):
                return {"status": "error", "error": "Failed to start headless Chrome CDP.", "cdp": launch}
            cdp = launch

        cdp_url = cdp["cdp_url"]
        try:
            async with asyncio.timeout(timeout):
                async with async_playwright() as pw:
                    pw_browser = await pw.chromium.connect_over_cdp(cdp_url)
                    ctx = pw_browser.contexts[0]
                    page = await ctx.new_page()
                    try:
                        await page.goto(
                            "https://colab.research.google.com/notebooks/empty.ipynb",
                            wait_until="domcontentloaded",
                            timeout=25000,
                        )
                        await asyncio.sleep(1.5)
                        if "accounts.google.com" in (page.url or ""):
                            return {
                                "status": "auth_required",
                                "message": "Colab redirected to accounts.google.com. Run `supergravity login`.",
                                "tab_url": page.url,
                            }
                        if terminate_all:
                            res = await self._terminate_sessions_on_page(page, only_temp=False)
                            if not res.get("dialog_opened"):
                                return {
                                    "status": "error",
                                    "error": "Failed to open Colab Manage sessions dialog.",
                                    **res,
                                }
                            status = "ok" if res.get("active_count_after", 0) == 0 else "partial"
                            out = {"status": status, **res}
                        else:
                            opened = await self._open_manage_sessions_dialog(page)
                            if not opened:
                                return {
                                    "status": "error",
                                    "error": "Failed to open Colab Manage sessions dialog.",
                                }
                            sessions = await page.evaluate(_JS_READ_ACTIVE_SESSIONS)
                            sessions = sessions if isinstance(sessions, list) else []
                            out = {"status": "ok", "active_count": len(sessions), "sessions": sessions}
                    finally:
                        with contextlib.suppress(Exception):
                            await page.close()
                        if terminate_all and close_colab_tabs and not started_by_us:
                            remaining = list(ctx.pages)
                            colab_pages = [
                                p
                                for p in remaining
                                if "colab.research.google.com" in (p.url or "")
                                or "colab.google.com" in (p.url or "")
                            ]
                            if colab_pages and len(colab_pages) == len(remaining):
                                with contextlib.suppress(Exception):
                                    await ctx.new_page()
                            for colab_p in colab_pages:
                                with contextlib.suppress(Exception):
                                    await colab_p.close()
                    return out
        except TimeoutError:
            return {
                "status": "connection_timeout",
                "message": f"Colab session inspection timed out after {timeout}s.",
                "cdp": cdp_status(self.config),
            }
        finally:
            if started_by_us:
                stop_isolated_chrome(self.config)

    async def sessions(self, timeout: float = 35.0) -> dict[str, Any]:
        return await self._run_sessions_action(terminate_all=False, close_colab_tabs=False, timeout=timeout)

    async def disconnect_all(self, close_colab_tabs: bool = True, timeout: float = 45.0) -> dict[str, Any]:
        return await self._run_sessions_action(terminate_all=True, close_colab_tabs=close_colab_tabs, timeout=timeout)
