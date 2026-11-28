"""Unified CLI for Supergravity (install, login, doctor, browser, colab, flow, whisk, research, notebooklm)."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from supergravity import __version__
from supergravity.config import SupergravityConfig, load_config
from supergravity.core.browser_session import (
    LOGIN_URLS,
    cdp_status,
    launch_chrome,
    launch_chrome_with_proc,
    open_tab,
    stop_isolated_chrome,
)
from supergravity.providers import (
    GeminiResearchProvider,
    GoogleColabProvider,
    GoogleFlowProvider,
    GoogleWhiskProvider,
    NotebookLMProvider,
)


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)


def _cmd_login(cfg: SupergravityConfig, args: argparse.Namespace) -> int:
    urls = list(args.url) if args.url else list(LOGIN_URLS)
    if cdp_status(cfg)["running"]:
        stop_isolated_chrome(cfg)

    print("=" * 72)
    print(f"Supergravity v{__version__} — Isolated Profile Sign-In")
    print(f"Profile: {cfg.profile_dir}")
    print(f"CDP:     http://{cfg.cdp_host}:{cfg.cdp_port}")
    print("Opening tabs:")
    for u in urls:
        print(f"  - {u}")
    print("=" * 72, flush=True)

    out, _ = launch_chrome_with_proc(headless=False, config=cfg, urls=urls)
    if not out.get("running"):
        _emit(out)
        return 1

    if args.no_wait:
        _emit(out)
        return 0

    try:
        input("\nComplete Google sign-in & first-time onboarding in Chrome, then press Enter to continue... ")
    except EOFError:
        pass

    nlm_sync: dict[str, Any] | None = None
    if not args.no_nlm_sync and cfg.nlm_bin:
        print("\nSyncing NotebookLM session cookies from isolated Chrome CDP...", flush=True)
        nlm_sync = asyncio.run(NotebookLMProvider(cfg).sync_cookies_from_cdp())
        print(f"NotebookLM sync status: {nlm_sync.get('status')}", flush=True)

    if not args.keep_open:
        stop_isolated_chrome(cfg)

    _emit({"status": "ok", "login": out, "notebooklm_sync": nlm_sync})
    return 0


async def _cmd_doctor(cfg: SupergravityConfig, live: bool = False) -> dict[str, Any]:
    from supergravity.installer import detect_agent_installations

    cdp = cdp_status(cfg)
    nlm_provider = NotebookLMProvider(cfg)
    colab_provider = GoogleColabProvider(cfg)

    checks: dict[str, Any] = {
        "version": __version__,
        "config": cfg.to_dict(),
        "chrome_found": cfg.chrome_path is not None and cfg.chrome_path.is_file(),
        "cdp": cdp,
        "colab_mcp_installed": cfg.colab_mcp_bin is not None and cfg.colab_mcp_bin.is_file(),
        "nlm_installed": cfg.nlm_bin is not None and cfg.nlm_bin.is_file(),
        "agents": detect_agent_installations(),
    }

    if checks["nlm_installed"]:
        checks["notebooklm_auth"] = await nlm_provider.auth_check()
    else:
        checks["notebooklm_auth"] = {"status": "not_installed"}

    if checks["colab_mcp_installed"]:
        try:
            tools_res = await colab_provider.tools()
            checks["colab_mcp_probe"] = {
                "status": tools_res.get("status"),
                "tool_count": tools_res.get("tool_count"),
            }
        except Exception as exc:
            checks["colab_mcp_probe"] = {"status": "error", "error": str(exc)}
    else:
        checks["colab_mcp_probe"] = {"status": "not_installed"}

    if live and cdp.get("profile_initialized"):
        checks["live"] = {
            "flow": await GoogleFlowProvider(cfg).status(),
            "whisk": await GoogleWhiskProvider(cfg).status(),
            "gemini_research": await GeminiResearchProvider(cfg).status(),
        }

    issues: list[str] = []
    if not checks["chrome_found"]:
        issues.append("Google Chrome / Chromium executable not found.")
    if not cdp.get("profile_initialized"):
        issues.append("Isolated Chrome profile is not signed in yet. Run `supergravity login`.")
    if not checks["colab_mcp_installed"]:
        issues.append("Optional `colab-mcp` not installed (`uv tool install git+https://github.com/googlecolab/colab-mcp.git`).")
    if not checks["nlm_installed"]:
        issues.append("Optional `nlm` not installed (`uv tool install notebooklm-mcp-cli`).")

    checks["issues"] = issues
    checks["status"] = "ok" if checks["chrome_found"] else "degraded"
    return checks


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="supergravity",
        description="Supergravity — Unified CLI, MCP server & multi-agent plugin for web AI subscription perks.",
    )
    parser.add_argument("--version", action="version", version=f"supergravity {__version__}")
    parser.add_argument("--profile", default=None, help="Named browser profile under ~/.supergravity/profiles/")
    parser.add_argument("--profile-dir", type=Path, default=None, help="Explicit Chrome profile directory")
    parser.add_argument("--host", default=None, help="CDP bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="CDP port (default: 9335)")

    sub = parser.add_subparsers(dest="command", required=True)

    # Top-level lifecycle commands
    sub.add_parser("status", help="Show resolved config and isolated CDP readiness.")

    doc = sub.add_parser("doctor", help="Diagnose browser, tools, auth, and 4-agent registrations.")
    doc.add_argument("--live", action="store_true", help="Also probe Flow/Whisk/Gemini readiness over headless CDP.")

    log = sub.add_parser("login", help="Launch visible isolated Chrome for one-time interactive sign-in.")
    log.add_argument("--url", action="append", default=None, help="Custom URL(s) to open (repeatable).")
    log.add_argument("--no-wait", action="store_true", help="Return immediately without waiting for Enter.")
    log.add_argument("--no-nlm-sync", action="store_true", help="Skip syncing NotebookLM cookies from CDP.")
    log.add_argument("--keep-open", action="store_true", help="Leave Chrome open after login completes.")

    inst = sub.add_parser("install", help="Register Supergravity plugin/skills/MCP for AI coding agents.")
    inst.add_argument(
        "--target",
        choices=("auto", "all", "antigravity", "claude", "gemini", "codex"),
        default="auto",
        help="Target agent(s) to configure (default: auto-detect installed agents).",
    )
    inst.add_argument(
        "--install-extras",
        action="store_true",
        help="Also install colab-mcp and notebooklm-mcp-cli via `uv tool install`.",
    )
    inst.add_argument("--dry-run", action="store_true", help="Preview installation actions without writing files.")

    uninst = sub.add_parser("uninstall", help="Remove Supergravity registrations from AI coding agents.")
    uninst.add_argument(
        "--target",
        choices=("all", "antigravity", "claude", "gemini", "codex"),
        default="all",
    )
    uninst.add_argument("--dry-run", action="store_true")

    sub.add_parser("mcp", help="Run the unified Supergravity stdio MCP server.")

    # browser subcommands
    br = sub.add_parser("browser", help="Manage isolated Chrome CDP session.")
    br_sub = br.add_subparsers(dest="browser_cmd", required=True)
    br_sub.add_parser("status")
    br_sub.add_parser("start-headless")
    br_ot = br_sub.add_parser("open-tab")
    br_ot.add_argument("--url", required=True)
    br_ot.add_argument("--no-start", action="store_true")
    br_sub.add_parser("stop")

    # colab subcommands
    co = sub.add_parser("colab", help="Google Colab Pro+ headless execution & compute hygiene.")
    co_sub = co.add_subparsers(dest="colab_cmd", required=True)
    co_sub.add_parser("tools", help="List tools exposed by colab-mcp.")
    co_run = co_sub.add_parser("run", help="Run Python code on Colab Pro+.")
    co_src = co_run.add_mutually_exclusive_group(required=True)
    co_src.add_argument("--code")
    co_src.add_argument("--file", type=Path)
    co_run.add_argument("--timeout", type=float, default=60.0)
    co_run.add_argument("--keep-alive", action="store_true")
    co_sess = co_sub.add_parser("sessions", help="List active Colab backend sessions.")
    co_sess.add_argument("--timeout", type=float, default=35.0)
    co_disc = co_sub.add_parser("disconnect-all", help="Terminate all active Colab sessions.")
    co_disc.add_argument("--timeout", type=float, default=45.0)
    co_disc.add_argument("--keep-colab-tabs", action="store_true")
    co_hook = co_sub.add_parser("check-idle", help="Hook-friendly quick check for lingering Colab tabs/sessions.")
    co_hook.add_argument("--auto-disconnect", action="store_true", help="Terminate sessions if Colab tabs are open.")
    co_hook.add_argument(
        "--hook",
        action="store_true",
        help="Read Stop-hook JSON on stdin and emit Antigravity/Claude Stop-hook JSON on stdout.",
    )

    # flow subcommands
    fl = sub.add_parser("flow", help="Google Flow & Flow Music web quota automation.")
    fl_sub = fl.add_subparsers(dest="flow_cmd", required=True)
    fl_sub.add_parser("status")
    fl_insp = fl_sub.add_parser("inspect")
    fl_insp.add_argument("--target", choices=("flow", "flowmusic"), default="flow")
    fl_vid = fl_sub.add_parser("video")
    fl_vid.add_argument("--prompt", required=True)
    fl_vid.add_argument("--first-frame", type=Path, default=None)
    fl_vid.add_argument("--last-frame", type=Path, default=None)
    fl_vid.add_argument("--aspect", default="16:9")
    fl_vid.add_argument("--submit", action="store_true")
    fl_vid.add_argument("--out", type=Path, default=None)
    fl_vid.add_argument("--timeout", type=int, default=240)
    fl_img = fl_sub.add_parser("image")
    fl_img.add_argument("--prompt", required=True)
    fl_img.add_argument("--aspect", default="16:9")
    fl_img.add_argument("--submit", action="store_true")
    fl_img.add_argument("--out", type=Path, default=None)
    fl_img.add_argument("--timeout", type=int, default=120)
    fl_mus = fl_sub.add_parser("music")
    fl_mus.add_argument("--prompt", required=True)
    fl_mus.add_argument("--lyrics", default="")
    fl_mus.add_argument("--submit", action="store_true")
    fl_mus.add_argument("--out", type=Path, default=None)
    fl_mus.add_argument("--timeout", type=int, default=180)
    fl_dl = fl_sub.add_parser("download-latest")
    fl_dl.add_argument("--target", choices=("flow", "flowmusic"), default="flow")
    fl_dl.add_argument("--out-dir", type=Path, default=None)
    fl_dl.add_argument("--limit", type=int, default=1)

    # whisk subcommands
    wh = sub.add_parser("whisk", help="Google Whisk & Whisk Animate automation.")
    wh_sub = wh.add_subparsers(dest="whisk_cmd", required=True)
    wh_sub.add_parser("status")
    wh_sub.add_parser("inspect")
    wh_img = wh_sub.add_parser("image")
    wh_img.add_argument("--prompt", required=True)
    wh_img.add_argument("--subject-image", type=Path, default=None)
    wh_img.add_argument("--scene-image", type=Path, default=None)
    wh_img.add_argument("--style-image", type=Path, default=None)
    wh_img.add_argument("--aspect", default="16:9")
    wh_img.add_argument("--submit", action="store_true")
    wh_img.add_argument("--out", type=Path, default=None)
    wh_img.add_argument("--timeout", type=int, default=120)
    wh_an = wh_sub.add_parser("animate")
    wh_an.add_argument("--prompt", required=True)
    wh_an.add_argument("--image", type=Path, default=None)
    wh_an.add_argument("--submit", action="store_true")
    wh_an.add_argument("--out", type=Path, default=None)
    wh_an.add_argument("--timeout", type=int, default=240)

    # research subcommands
    rs = sub.add_parser("research", help="Gemini Web Deep Research automation.")
    rs_sub = rs.add_subparsers(dest="research_cmd", required=True)
    rs_sub.add_parser("status")
    rs_sub.add_parser("inspect")
    rs_run = rs_sub.add_parser("run")
    rs_src = rs_run.add_mutually_exclusive_group(required=True)
    rs_src.add_argument("--query", default=None)
    rs_src.add_argument("--query-file", type=Path, default=None, help="UTF-8 file containing a multiline research prompt.")
    rs_src.add_argument("--resume-url", default=None, help="Existing Gemini Deep Research conversation URL to confirm/collect.")
    rs_run.add_argument("--submit", action="store_true")
    rs_run.add_argument("--no-auto-start", action="store_true")
    rs_run.add_argument("--out", type=Path, default=None)
    rs_run.add_argument("--timeout", type=int, default=1800)

    # notebooklm subcommands
    nb = sub.add_parser("notebooklm", help="NotebookLM Ultra CLI bridge.")
    nb_sub = nb.add_subparsers(dest="nb_cmd", required=True)
    nb_sub.add_parser("check")
    nb_sub.add_parser("list")
    nb_cr = nb_sub.add_parser("create")
    nb_cr.add_argument("--title", required=True)
    nb_q = nb_sub.add_parser("query")
    nb_q.add_argument("--notebook-id", required=True)
    nb_q.add_argument("--question", required=True)
    nb_cli = nb_sub.add_parser("cli")
    nb_cli.add_argument("nlm_args", nargs=argparse.REMAINDER)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    cfg = load_config(
        profile_name=args.profile,
        profile_dir=args.profile_dir,
        cdp_host=args.host,
        cdp_port=args.port,
    )

    if args.command == "mcp":
        from supergravity.mcp_server import main as mcp_main

        mcp_main()
        return 0

    if args.command == "status":
        _emit({"status": "ok", "version": __version__, "config": cfg.to_dict(), "cdp": cdp_status(cfg)})
        return 0

    if args.command == "doctor":
        payload = asyncio.run(_cmd_doctor(cfg, live=args.live))
        _emit(payload)
        return 0 if payload.get("status") == "ok" else 1

    if args.command == "login":
        return _cmd_login(cfg, args)

    if args.command == "install":
        from supergravity.installer import install_for_agents

        payload = install_for_agents(
            target=args.target,
            install_extras=args.install_extras,
            dry_run=args.dry_run,
        )
        _emit(payload)
        return 0 if payload.get("status") == "ok" else 1

    if args.command == "uninstall":
        from supergravity.installer import uninstall_for_agents

        payload = uninstall_for_agents(target=args.target, dry_run=args.dry_run)
        _emit(payload)
        return 0 if payload.get("status") == "ok" else 1

    if args.command == "browser":
        if args.browser_cmd == "status":
            res = cdp_status(cfg)
        elif args.browser_cmd == "start-headless":
            res = launch_chrome(headless=True, config=cfg)
        elif args.browser_cmd == "open-tab":
            res = open_tab(args.url, config=cfg, auto_start=not args.no_start)
        else:
            res = stop_isolated_chrome(cfg)
        _emit(res)
        return 0

    if args.command == "colab":
        provider = GoogleColabProvider(cfg)
        if args.colab_cmd == "tools":
            res = asyncio.run(provider.tools())
        elif args.colab_cmd == "run":
            code = args.code if args.code is not None else args.file.read_text(encoding="utf-8")
            res = asyncio.run(provider.connect_and_run(code=code, timeout=args.timeout, keep_alive=args.keep_alive))
        elif args.colab_cmd == "sessions":
            res = asyncio.run(provider.sessions(timeout=args.timeout))
        elif args.colab_cmd == "disconnect-all":
            res = asyncio.run(provider.disconnect_all(close_colab_tabs=not args.keep_colab_tabs, timeout=args.timeout))
        else:
            # Fast hook-friendly check: only inspects live CDP tabs without launching a fresh browser
            hook_payload: dict[str, Any] = {}
            if args.hook:
                raw_in = sys.stdin.read().strip() if not sys.stdin.isatty() else ""
                if raw_in:
                    try:
                        hook_payload = json.loads(raw_in)
                    except ValueError:
                        hook_payload = {}
                if hook_payload.get("continuationActive") or hook_payload.get("terminationReason") in (
                    "USER_CANCELED",
                    "ERROR",
                ):
                    _emit({})
                    return 0

            cur = cdp_status(cfg)
            colab_tabs = [
                t for t in cur.get("tabs", [])
                if "colab.research.google.com" in (t.get("url") or "") or "colab.google.com" in (t.get("url") or "")
            ]
            if args.hook:
                if colab_tabs:
                    _emit(
                        {
                            "decision": "continue",
                            "reason": (
                                f"Detected {len(colab_tabs)} open Google Colab tab(s) in Supergravity's isolated Chrome. "
                                "If your Colab workload has finished, call `colab_disconnect_all` (or `supergravity colab disconnect-all`) "
                                "to terminate runtimes and prevent burning compute units."
                            ),
                        }
                    )
                else:
                    _emit({})
                return 0
            if colab_tabs and args.auto_disconnect:
                res = asyncio.run(provider.disconnect_all(close_colab_tabs=True, timeout=35.0))
            else:
                res = {
                    "status": "ok",
                    "cdp_running": cur.get("running", False),
                    "open_colab_tabs": len(colab_tabs),
                    "warning": (
                        "Open Colab tab(s) detected; run `supergravity colab disconnect-all` if no GPU job is running."
                        if colab_tabs
                        else ""
                    ),
                }
        _emit(res)
        return 0 if res.get("status") in ("ok", "prepared") else 1

    if args.command == "flow":
        provider = GoogleFlowProvider(cfg)
        if args.flow_cmd == "status":
            res = asyncio.run(provider.status())
        elif args.flow_cmd == "inspect":
            res = asyncio.run(provider.inspect(args.target))
        elif args.flow_cmd == "video":
            res = asyncio.run(
                provider.generate_media(
                    kind="video",
                    prompt=args.prompt,
                    first_frame=args.first_frame,
                    last_frame=args.last_frame,
                    aspect=args.aspect,
                    submit=args.submit,
                    out_path=args.out,
                    timeout=args.timeout,
                )
            )
        elif args.flow_cmd == "image":
            res = asyncio.run(
                provider.generate_media(
                    kind="image",
                    prompt=args.prompt,
                    aspect=args.aspect,
                    submit=args.submit,
                    out_path=args.out,
                    timeout=args.timeout,
                )
            )
        elif args.flow_cmd == "music":
            res = asyncio.run(
                provider.generate_music(
                    prompt=args.prompt,
                    lyrics=args.lyrics,
                    submit=args.submit,
                    out_path=args.out,
                    timeout=args.timeout,
                )
            )
        else:
            res = asyncio.run(
                provider.download_latest(target=args.target, out_dir=args.out_dir, limit=args.limit)
            )
        _emit(res)
        return 0 if res.get("status") in ("ok", "prepared") else 1

    if args.command == "whisk":
        provider = GoogleWhiskProvider(cfg)
        if args.whisk_cmd == "status":
            res = asyncio.run(provider.status())
        elif args.whisk_cmd == "inspect":
            res = asyncio.run(provider.inspect())
        elif args.whisk_cmd == "image":
            res = asyncio.run(
                provider.generate_image(
                    prompt=args.prompt,
                    subject_image=args.subject_image,
                    scene_image=args.scene_image,
                    style_image=args.style_image,
                    aspect=args.aspect,
                    submit=args.submit,
                    out_path=args.out,
                    timeout=args.timeout,
                )
            )
        else:
            res = asyncio.run(
                provider.animate(
                    prompt=args.prompt,
                    image_path=args.image,
                    submit=args.submit,
                    out_path=args.out,
                    timeout=args.timeout,
                )
            )
        _emit(res)
        return 0 if res.get("status") in ("ok", "prepared") else 1

    if args.command == "research":
        provider = GeminiResearchProvider(cfg)
        if args.research_cmd == "status":
            res = asyncio.run(provider.status())
        elif args.research_cmd == "inspect":
            res = asyncio.run(provider.inspect())
        else:
            q_text = ""
            if args.query is not None:
                q_text = args.query
            elif args.query_file is not None:
                q_text = args.query_file.read_text(encoding="utf-8")
            res = asyncio.run(
                provider.run_deep_research(
                    query=q_text,
                    submit=args.submit,
                    auto_start=not args.no_auto_start,
                    out_path=args.out,
                    timeout=args.timeout,
                    resume_url=args.resume_url or "",
                )
            )
        _emit(res)
        return 0 if res.get("status") in ("ok", "prepared") else 1

    if args.command == "notebooklm":
        provider = NotebookLMProvider(cfg)
        if args.nb_cmd == "check":
            res = asyncio.run(provider.auth_check())
        elif args.nb_cmd == "list":
            res = asyncio.run(provider.list_notebooks())
        elif args.nb_cmd == "create":
            res = asyncio.run(provider.create_notebook(args.title))
        elif args.nb_cmd == "query":
            res = asyncio.run(provider.query(notebook_id=args.notebook_id, question=args.question))
        else:
            raw_args = [a for a in args.nlm_args if a != "--"]
            res = asyncio.run(provider.run_nlm(raw_args))
        _emit(res)
        return 0 if res.get("status") == "ok" else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
