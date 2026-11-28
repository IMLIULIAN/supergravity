"""Playwright CDP provider for Google Whisk (multi-image remix) and Whisk Animate (image-to-video)."""
from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path
from typing import Any

from playwright.async_api import Page, async_playwright

from supergravity.core.browser_session import cdp_session, cdp_status
from supergravity.core.lock import acquire_job_lock
from supergravity.core.provider_base import BaseWebProvider


class GoogleWhiskProvider(BaseWebProvider):
    """Automates labs.google/fx/tools/whisk using the user's Google AI Ultra web quota."""

    provider_id = "whisk"

    async def _prepare_whisk_workspace(self, page: Page, *, wait_timeout: float = 15.0) -> dict[str, Any] | None:
        sel = self.section_selectors("whisk")
        deadline = time.monotonic() + wait_timeout
        while time.monotonic() < deadline:
            blocker = await self.check_blockers(page, "whisk")
            if blocker:
                return blocker

            prompt_loc, _ = await self.find_first_locator(page, sel.get("prompt_inputs", []), timeout_ms=1000)
            if prompt_loc is not None:
                return None

            clicked = False
            for btn_sel in sel.get("enter_tool_buttons", []):
                btn = page.locator(btn_sel).first
                with contextlib.suppress(Exception):
                    if await btn.count() > 0 and await btn.is_visible(timeout=500):
                        await btn.click()
                        await asyncio.sleep(2.0)
                        clicked = True
                        break
            if not clicked:
                await asyncio.sleep(1.0)

        return await self.check_blockers(page, "whisk")

    async def status(self) -> dict[str, Any]:
        cdp = cdp_status(self.config)
        if not cdp.get("profile_initialized"):
            return {
                "status": "auth_required",
                "message": (
                    f"Isolated Chrome profile ({self.config.profile_dir}) is not initialized yet. "
                    "Run `supergravity login` once."
                ),
                "cdp": cdp,
            }
        sel = self.section_selectors("whisk")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                page = await self.get_or_open_page(
                    browser.contexts[0], sel["host_match"], sel["url"], wait_seconds=2.5
                )
                blocker = await self._prepare_whisk_workspace(page)
                if blocker:
                    return {"status": blocker["status"], "whisk": blocker, "cdp": cdp}
                inspected = await self.inspect_controls(page)
                return {
                    "status": "ok",
                    "whisk": {
                        "status": "ready",
                        "url": inspected["url"],
                        "title": inspected["title"],
                        "redirected_to_flow": "flow.google.com" in (inspected["url"] or ""),
                        "file_input_count": len(inspected["fileInputs"]),
                        "creditMatches": inspected["creditMatches"],
                    },
                }

    async def inspect(self) -> dict[str, Any]:
        sel = self.section_selectors("whisk")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                page = await self.get_or_open_page(browser.contexts[0], sel["host_match"], sel["url"])
                blocker = await self._prepare_whisk_workspace(page)
                inspected = await self.inspect_controls(page)
                return {
                    "status": blocker["status"] if blocker else "ok",
                    "target": "whisk",
                    "blocker": blocker,
                    "page": inspected,
                }

    async def generate_image(
        self,
        *,
        prompt: str,
        subject_image: Path | None = None,
        scene_image: Path | None = None,
        style_image: Path | None = None,
        aspect: str = "16:9",
        submit: bool = False,
        out_path: Path | None = None,
        timeout: int = 120,
    ) -> dict[str, Any]:
        slots = [
            ("subject", subject_image),
            ("scene", scene_image),
            ("style", style_image),
        ]
        for role, img in slots:
            if img is not None and not img.is_file():
                return {"status": "error", "error": f"{role}_image not found: {img}"}

        sel = self.section_selectors("whisk")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready

            with acquire_job_lock(self.config.lock_file("whisk"), label="Google Whisk"):
                async with async_playwright() as pw:
                    browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                    page = await self.get_or_open_page(browser.contexts[0], sel["host_match"], sel["url"])
                    blocker = await self._prepare_whisk_workspace(page)
                    if blocker:
                        return blocker

                    # Attach Subject / Scene / Style reference images if provided
                    uploaded_roles: list[str] = []
                    provided = [(idx, role, img) for idx, (role, img) in enumerate(slots) if img is not None]
                    if provided:
                        file_inputs = page.locator('input[type="file"]')
                        input_count = await file_inputs.count()
                        if input_count == 0:
                            return {
                                "status": "selector_not_found",
                                "error": "No input[type='file'] found on Whisk workspace.",
                                "page": await self.inspect_controls(page),
                            }
                        for idx, role, img in provided:
                            target_idx = min(idx, input_count - 1)
                            await file_inputs.nth(target_idx).set_input_files(str(img))
                            uploaded_roles.append(f"{role}->input[{target_idx}]")
                            await asyncio.sleep(1.0)

                    if aspect:
                        ratio_btn = page.locator(
                            f'button:has-text("{aspect}"), [role="option"]:has-text("{aspect}")'
                        ).first
                        with contextlib.suppress(Exception):
                            if await ratio_btn.count() > 0 and await ratio_btn.is_visible(timeout=1500):
                                await ratio_btn.click()

                    prompt_box, matched_sel = await self.find_first_locator(page, sel.get("prompt_inputs", []))
                    if prompt_box is None:
                        return {
                            "status": "selector_not_found",
                            "error": "Could not locate prompt input on Google Whisk.",
                            "page": await self.inspect_controls(page),
                        }

                    await prompt_box.click()
                    await prompt_box.fill(prompt)

                    gen_btn, gen_sel = await self.find_first_locator(page, sel.get("generate_buttons", []))
                    if not submit:
                        return {
                            "status": "prepared",
                            "submitted": False,
                            "url": page.url,
                            "uploaded_roles": uploaded_roles,
                            "prompt_selector": matched_sel,
                            "generate_selector": gen_sel,
                            "generate_disabled": await gen_btn.is_disabled() if gen_btn is not None else None,
                        }

                    if gen_btn is None:
                        return {
                            "status": "selector_not_found",
                            "error": "Could not locate Generate/Submit button on Google Whisk.",
                            "page": await self.inspect_controls(page),
                        }

                    existing = set(
                        await page.evaluate(
                            "() => Array.from(document.querySelectorAll('img')).filter(i => (i.naturalWidth || 0) >= 256).map(i => i.currentSrc || i.src).filter(Boolean)"
                        )
                    )
                    await gen_btn.click()

                    deadline = time.monotonic() + timeout
                    found_url = ""
                    while time.monotonic() < deadline:
                        blocker = await self.check_blockers(page, "whisk")
                        if blocker:
                            return blocker
                        current = await page.evaluate(
                            "() => Array.from(document.querySelectorAll('img')).filter(i => (i.naturalWidth || 0) >= 256).map(i => i.currentSrc || i.src).filter(Boolean)"
                        )
                        for candidate in current:
                            if candidate not in existing and (
                                candidate.startswith("http")
                                or candidate.startswith("blob:")
                                or candidate.startswith("data:image")
                            ):
                                found_url = candidate
                                break
                        if found_url:
                            break
                        await asyncio.sleep(2.5)

                    if not found_url:
                        return {
                            "status": "timeout",
                            "message": f"Timed out after {timeout}s waiting for Whisk generated image.",
                            "url": page.url,
                        }

                    dest = self.default_output_path("whisk_image", "png", out_path)
                    saved = await self.download_url(page, found_url, dest)
                    return {
                        "status": "ok",
                        "submitted": True,
                        "uploaded_roles": uploaded_roles,
                        "url": page.url,
                        **saved,
                    }

    async def animate(
        self,
        *,
        prompt: str,
        image_path: Path | None = None,
        submit: bool = False,
        out_path: Path | None = None,
        timeout: int = 240,
    ) -> dict[str, Any]:
        """Turn an image into an 8s animated clip via Whisk Animate (submit=False prepares only)."""
        if image_path is not None and not image_path.is_file():
            return {"status": "error", "error": f"Image not found: {image_path}"}

        sel = self.section_selectors("whisk")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready

            with acquire_job_lock(self.config.lock_file("whisk"), label="Google Whisk Animate"):
                async with async_playwright() as pw:
                    browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                    page = await self.get_or_open_page(
                        browser.contexts[0], sel["host_match"], sel["url"], force_navigate=image_path is not None
                    )
                    blocker = await self._prepare_whisk_workspace(page)
                    if blocker:
                        return blocker

                    if image_path is not None:
                        file_inputs = page.locator('input[type="file"]')
                        if await file_inputs.count() > 0:
                            await file_inputs.first.set_input_files(str(image_path))
                            await asyncio.sleep(1.5)

                    anim_btn, anim_sel = await self.find_first_locator(page, sel.get("animate_buttons", []))
                    if anim_btn is None:
                        return {
                            "status": "selector_not_found",
                            "error": (
                                "Could not locate an 'Animate' button on Whisk. "
                                "Generate or select an image in Whisk first, or run `supergravity whisk inspect`."
                            ),
                            "page": await self.inspect_controls(page),
                        }

                    if not submit:
                        return {
                            "status": "prepared",
                            "submitted": False,
                            "url": page.url,
                            "animate_selector": anim_sel,
                            "animate_disabled": await anim_btn.is_disabled(),
                            "prompt": prompt,
                        }

                    existing_videos = set(
                        await page.evaluate(
                            "() => Array.from(document.querySelectorAll('video')).map(v => v.currentSrc || v.src).filter(Boolean)"
                        )
                    )
                    await anim_btn.click()
                    await asyncio.sleep(1.5)

                    # Fill motion prompt if Animate opens a dedicated motion prompt box
                    motion_box, _ = await self.find_first_locator(
                        page, sel.get("animate_prompt_inputs", []), timeout_ms=2500
                    )
                    if motion_box is not None and prompt:
                        await motion_box.click()
                        await motion_box.fill(prompt)
                        gen_btn, _ = await self.find_first_locator(page, sel.get("generate_buttons", []), timeout_ms=2500)
                        if gen_btn is not None:
                            await gen_btn.click()

                    deadline = time.monotonic() + timeout
                    found_url = ""
                    while time.monotonic() < deadline:
                        blocker = await self.check_blockers(page, "whisk")
                        if blocker:
                            return blocker
                        current = await page.evaluate(
                            "() => Array.from(document.querySelectorAll('video')).map(v => v.currentSrc || v.src).filter(Boolean)"
                        )
                        for candidate in current:
                            if candidate not in existing_videos and (
                                candidate.startswith("http") or candidate.startswith("blob:")
                            ):
                                found_url = candidate
                                break
                        if found_url:
                            break
                        await asyncio.sleep(3.0)

                    if not found_url:
                        return {
                            "status": "timeout",
                            "message": f"Timed out after {timeout}s waiting for Whisk Animate video.",
                            "url": page.url,
                        }

                    dest = self.default_output_path("whisk_animate", "mp4", out_path)
                    saved = await self.download_url(page, found_url, dest)
                    return {"status": "ok", "submitted": True, "url": page.url, **saved}
