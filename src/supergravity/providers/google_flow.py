"""Playwright CDP provider for Google Flow (video/image) and Google Flow Music."""
from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Page, async_playwright

from supergravity.core.browser_session import cdp_session, cdp_status
from supergravity.core.lock import acquire_job_lock
from supergravity.core.provider_base import BaseWebProvider


class GoogleFlowProvider(BaseWebProvider):
    """Automates flow.google.com and www.flowmusic.app using the user's web subscription quota."""

    provider_id = "flow"

    async def status(self) -> dict[str, Any]:
        cdp = cdp_status(self.config)
        out: dict[str, Any] = {"cdp": cdp, "flow": None, "flowmusic": None}
        if not cdp.get("profile_initialized"):
            out["status"] = "auth_required"
            out["message"] = (
                f"Isolated Chrome profile ({self.config.profile_dir}) is not initialized yet. "
                "Run `supergravity login` once."
            )
            return out

        flow_sel = self.section_selectors("flow")
        music_sel = self.section_selectors("flowmusic")

        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                context = browser.contexts[0]
                checks = (
                    ("flow", flow_sel["host_match"], flow_sel["url"], flow_sel.get("onboarding_dialog_text"), None),
                    ("flowmusic", music_sel["host_match"], music_sel["url"], None, music_sel.get("signed_out_button_name")),
                )
                for key, host, url, onboarding_txt, signed_out_btn in checks:
                    page = await self.get_or_open_page(context, host, url)
                    blocker = await self.check_blockers(
                        page,
                        key,
                        onboarding_text=onboarding_txt,
                        signed_out_button_name=signed_out_btn,
                    )
                    if blocker:
                        out[key] = blocker
                    else:
                        inspected = await self.inspect_controls(page)
                        out[key] = {
                            "status": "ready",
                            "url": inspected["url"],
                            "title": inspected["title"],
                            "creditMatches": inspected["creditMatches"],
                        }
        out["status"] = "ok"
        return out

    async def inspect(self, target: str = "flow") -> dict[str, Any]:
        sel = self.section_selectors(target)
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                page = await self.get_or_open_page(browser.contexts[0], sel["host_match"], sel["url"])
                blocker = await self.check_blockers(
                    page,
                    target,
                    onboarding_text=sel.get("onboarding_dialog_text"),
                    signed_out_button_name=sel.get("signed_out_button_name"),
                )
                inspected = await self.inspect_controls(page)
                return {
                    "status": blocker["status"] if blocker else "ok",
                    "target": target,
                    "blocker": blocker,
                    "page": inspected,
                }

    async def _prepare_flow_editor(self, page: Page, *, wait_timeout: float = 15.0) -> dict[str, Any] | None:
        sel = self.section_selectors("flow")
        deadline = time.monotonic() + wait_timeout
        while time.monotonic() < deadline:
            blocker = await self.check_blockers(
                page, "flow", onboarding_text=sel.get("onboarding_dialog_text")
            )
            if blocker:
                return blocker
            loc, _ = await self.find_first_locator(page, sel.get("prompt_inputs", []), timeout_ms=1000)
            if loc is not None:
                return None
            clicked = False
            for btn_sel in sel.get("enter_editor_buttons", []):
                btn = page.locator(btn_sel).first
                with contextlib.suppress(Exception):
                    if await btn.count() > 0 and await btn.is_visible(timeout=500):
                        await btn.click()
                        await asyncio.sleep(2.0)
                        clicked = True
                        break
            if not clicked:
                await asyncio.sleep(1.0)
        return await self.check_blockers(
            page, "flow", onboarding_text=sel.get("onboarding_dialog_text")
        )

    async def generate_media(
        self,
        *,
        kind: str,
        prompt: str,
        first_frame: Path | None = None,
        last_frame: Path | None = None,
        aspect: str = "16:9",
        submit: bool = False,
        out_path: Path | None = None,
        timeout: int = 240,
    ) -> dict[str, Any]:
        for img in (first_frame, last_frame):
            if img is not None and not img.is_file():
                return {"status": "error", "error": f"Reference image not found: {img}"}

        sel = self.section_selectors("flow")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready

            with acquire_job_lock(self.config.lock_file("flow"), label="Google Flow"):
                async with async_playwright() as pw:
                    browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                    page = await self.get_or_open_page(browser.contexts[0], sel["host_match"], sel["url"])
                    blocker = await self._prepare_flow_editor(page)
                    if blocker:
                        return blocker

                    mode_label = "Videos" if kind == "video" else "Images"
                    for candidate in (
                        f'button:has-text("{mode_label}")',
                        f'[role="tab"]:has-text("{mode_label[:-1]}")',
                    ):
                        tab = page.locator(candidate).first
                        with contextlib.suppress(Exception):
                            if await tab.count() > 0 and await tab.is_visible(timeout=1500):
                                await tab.click()
                                await asyncio.sleep(0.5)
                                break

                    if aspect:
                        ratio_btn = page.locator(
                            f'button:has-text("{aspect}"), [role="option"]:has-text("{aspect}")'
                        ).first
                        with contextlib.suppress(Exception):
                            if await ratio_btn.count() > 0 and await ratio_btn.is_visible(timeout=1500):
                                await ratio_btn.click()

                    frames = [p for p in (first_frame, last_frame) if p is not None]
                    if frames:
                        file_inputs = page.locator('input[type="file"]')
                        count = await file_inputs.count()
                        if count == 0:
                            return {
                                "status": "selector_not_found",
                                "error": "No input[type='file'] found on Flow editor.",
                                "url": page.url,
                            }
                        await file_inputs.first.set_input_files(
                            [str(p) for p in frames] if len(frames) == 1 else str(frames[0])
                        )
                        if len(frames) > 1 and count > 1:
                            await file_inputs.nth(1).set_input_files(str(frames[1]))
                        await asyncio.sleep(1.5)

                    prompt_box, matched_sel = await self.find_first_locator(page, sel.get("prompt_inputs", []))
                    if prompt_box is None:
                        return {
                            "status": "selector_not_found",
                            "error": "Could not locate prompt input on Google Flow.",
                            "page": await self.inspect_controls(page),
                        }

                    await prompt_box.click()
                    await prompt_box.fill(prompt)

                    gen_btn, gen_sel = await self.find_first_locator(page, sel.get("generate_buttons", []))
                    if not submit:
                        return {
                            "status": "prepared",
                            "submitted": False,
                            "kind": kind,
                            "url": page.url,
                            "prompt_selector": matched_sel,
                            "generate_selector": gen_sel,
                            "generate_disabled": await gen_btn.is_disabled() if gen_btn is not None else None,
                        }

                    if gen_btn is None:
                        return {
                            "status": "selector_not_found",
                            "error": "Could not locate Generate button on Google Flow.",
                            "page": await self.inspect_controls(page),
                        }

                    media_tag = "video" if kind == "video" else "img"
                    existing = set(
                        await page.evaluate(
                            "(tag) => Array.from(document.querySelectorAll(tag)).map(el => el.currentSrc || el.src).filter(Boolean)",
                            media_tag,
                        )
                    )
                    await gen_btn.click()

                    deadline = time.monotonic() + timeout
                    found_url = ""
                    while time.monotonic() < deadline:
                        blocker = await self.check_blockers(
                            page, "flow", onboarding_text=sel.get("onboarding_dialog_text")
                        )
                        if blocker:
                            return blocker
                        current = await page.evaluate(
                            "(tag) => Array.from(document.querySelectorAll(tag)).map(el => el.currentSrc || el.src).filter(Boolean)",
                            media_tag,
                        )
                        for candidate_url in current:
                            if candidate_url not in existing and (
                                candidate_url.startswith("http") or candidate_url.startswith("blob:")
                            ):
                                found_url = candidate_url
                                break
                        if found_url:
                            break
                        await asyncio.sleep(3.0)

                    if not found_url:
                        return {
                            "status": "timeout",
                            "message": f"Timed out after {timeout}s waiting for new {media_tag} output.",
                            "url": page.url,
                        }

                    ext = "mp4" if kind == "video" else "png"
                    dest = self.default_output_path(f"flow_{kind}", ext, out_path)
                    saved = await self.download_url(page, found_url, dest)
                    return {"status": "ok", "submitted": True, "kind": kind, "url": page.url, **saved}

    async def generate_music(
        self,
        *,
        prompt: str,
        lyrics: str = "",
        submit: bool = False,
        out_path: Path | None = None,
        timeout: int = 180,
    ) -> dict[str, Any]:
        composed = prompt if not lyrics else f"{prompt}\n\nLyrics:\n{lyrics}"
        sel = self.section_selectors("flowmusic")

        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready

            with acquire_job_lock(self.config.lock_file("flow"), label="Google Flow Music"):
                async with async_playwright() as pw:
                    browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                    page = await self.get_or_open_page(
                        browser.contexts[0], sel["host_match"], sel.get("session_url", sel["url"])
                    )
                    blocker = await self.check_blockers(
                        page,
                        "flowmusic",
                        signed_out_button_name=sel.get("signed_out_button_name"),
                        signed_out_selectors=sel.get("signed_out_selectors"),
                    )
                    if blocker:
                        return blocker

                    box, matched_sel = await self.find_first_locator(page, sel.get("prompt_inputs", []))
                    if box is None:
                        return {
                            "status": "selector_not_found",
                            "error": "Could not locate Flow Music prompt textarea.",
                            "page": await self.inspect_controls(page),
                        }

                    await box.click()
                    await box.fill(composed)

                    send_btn, send_sel = await self.find_first_locator(page, sel.get("send_buttons", []))
                    if not submit:
                        return {
                            "status": "prepared",
                            "submitted": False,
                            "url": page.url,
                            "prompt_selector": matched_sel,
                            "send_selector": send_sel,
                            "send_disabled": await send_btn.is_disabled() if send_btn is not None else None,
                        }

                    if send_btn is None:
                        return {
                            "status": "selector_not_found",
                            "error": "Could not locate Send message button on Flow Music.",
                        }

                    existing = set(
                        await page.evaluate(
                            "() => Array.from(document.querySelectorAll('audio')).map(a => a.currentSrc || a.src).filter(Boolean)"
                        )
                    )
                    await send_btn.click()

                    deadline = time.monotonic() + timeout
                    found_url = ""
                    while time.monotonic() < deadline:
                        blocker = await self.check_blockers(
                            page,
                            "flowmusic",
                            signed_out_button_name=sel.get("signed_out_button_name"),
                        )
                        if blocker:
                            return blocker
                        current = await page.evaluate(
                            "() => Array.from(document.querySelectorAll('audio')).map(a => a.currentSrc || a.src).filter(Boolean)"
                        )
                        for candidate_url in current:
                            if candidate_url not in existing:
                                found_url = candidate_url
                                break
                        if found_url:
                            break
                        await asyncio.sleep(3.0)

                    if not found_url:
                        return {
                            "status": "timeout",
                            "message": f"Timed out after {timeout}s waiting for Flow Music audio output.",
                            "url": page.url,
                        }

                    ext = Path(urlparse(found_url).path).suffix.lstrip(".") or "mp3"
                    dest = self.default_output_path("flow_music", ext, out_path)
                    saved = await self.download_url(page, found_url, dest)
                    return {"status": "ok", "submitted": True, "url": page.url, **saved}

    async def download_latest(
        self,
        *,
        target: str = "flow",
        out_dir: Path | None = None,
        limit: int = 1,
    ) -> dict[str, Any]:
        sel = self.section_selectors(target)
        dest_dir = out_dir or self.config.output_dir
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready

            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                page = await self.get_or_open_page(browser.contexts[0], sel["host_match"], sel["url"])
                blocker = await self.check_blockers(
                    page,
                    target,
                    onboarding_text=sel.get("onboarding_dialog_text"),
                    signed_out_button_name=sel.get("signed_out_button_name"),
                )
                if blocker:
                    return blocker

                items = await page.evaluate(
                    """(limit) => {
                        const out = [];
                        for (const v of document.querySelectorAll('video')) {
                            const src = v.currentSrc || v.src;
                            if (src) out.push({kind: 'video', src});
                        }
                        for (const a of document.querySelectorAll('audio')) {
                            const src = a.currentSrc || a.src;
                            if (src) out.push({kind: 'audio', src});
                        }
                        for (const i of document.querySelectorAll('img')) {
                            const src = i.currentSrc || i.src;
                            if (src && (i.naturalWidth || 0) >= 256) out.push({kind: 'image', src});
                        }
                        return out.slice(0, limit);
                    }""",
                    limit,
                )
                downloads = []
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                for idx, item in enumerate(items, start=1):
                    ext = {"video": "mp4", "audio": "mp3", "image": "png"}.get(item["kind"], "bin")
                    dest = dest_dir / f"{target}_{item['kind']}_{ts}_{idx}.{ext}"
                    downloads.append(await self.download_url(page, item["src"], dest))
                return {"status": "ok", "target": target, "count": len(downloads), "files": downloads}
