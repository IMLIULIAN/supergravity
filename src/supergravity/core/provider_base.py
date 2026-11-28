"""Reusable base class for Supergravity web subscription providers.

Community contributors can subclass `BaseWebProvider` to integrate any web-based AI
subscription while inheriting isolated Chrome CDP handling, CAPTCHA/auth guards,
DOM control inspection, media download helpers, and single-job locking.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.async_api import Page

from supergravity.config import SupergravityConfig, load_config
from supergravity.core.selectors import load_selectors


class BaseWebProvider:
    """Common Playwright CDP automation helpers shared by all web providers."""

    provider_id: str = "base"

    def __init__(self, config: SupergravityConfig | None = None) -> None:
        self.config = config or load_config()
        self.selectors = load_selectors(self.config.selectors_override)

    def section_selectors(self, key: str | None = None) -> dict[str, Any]:
        return dict(self.selectors.get(key or self.provider_id, {}))

    async def check_blockers(
        self,
        page: Page,
        target: str,
        *,
        signed_out_button_name: str | None = None,
        signed_out_selectors: list[str] | None = None,
        onboarding_text: str | None = None,
    ) -> dict[str, Any] | None:
        """Stop immediately on sign-in redirects, CAPTCHAs, or onboarding dialogs (never bypass)."""
        url = page.url or ""
        if "accounts.google.com" in url:
            return {
                "status": "auth_required",
                "target": target,
                "url": url,
                "message": (
                    "Redirected to accounts.google.com. "
                    "Run `supergravity login` once to sign in manually."
                ),
            }

        captcha_count = await page.locator(
            'iframe[src*="recaptcha"], iframe[src*="turnstile"], iframe[src*="hcaptcha"]'
        ).count()
        body_text = ""
        with contextlib.suppress(Exception):
            body_text = await page.locator("body").inner_text(timeout=3000)
        lower_text = body_text.lower()
        if captcha_count > 0 or "verify you are human" in lower_text:
            return {
                "status": "captcha_blocked",
                "target": target,
                "url": url,
                "message": (
                    "CAPTCHA or human verification detected; stopping immediately without attempting bypass. "
                    "Open `supergravity login` to resolve manually."
                ),
            }

        if onboarding_text:
            onboarding = page.locator("dialog, [role='dialog']").filter(has_text=onboarding_text)
            with contextlib.suppress(Exception):
                if await onboarding.count() > 0 and await onboarding.first.is_visible():
                    return {
                        "status": "onboarding_required",
                        "target": target,
                        "url": url,
                        "message": (
                            f"Onboarding/consent modal is open on {target}. "
                            "Run `supergravity login` and complete onboarding manually."
                        ),
                    }

        if signed_out_button_name:
            login_btn = page.get_by_role("button", name=signed_out_button_name)
            with contextlib.suppress(Exception):
                if await login_btn.count() > 0 and await login_btn.first.is_visible():
                    return {
                        "status": "auth_required",
                        "target": target,
                        "url": url,
                        "message": (
                            f"{target} appears signed out ('{signed_out_button_name}' button visible). "
                            "Run `supergravity login` to sign in."
                        ),
                    }

        if signed_out_selectors:
            for sel in signed_out_selectors:
                loc = page.locator(sel).first
                with contextlib.suppress(Exception):
                    if await loc.count() > 0 and await loc.is_visible(timeout=1000):
                        return {
                            "status": "auth_required",
                            "target": target,
                            "url": url,
                            "message": (
                                f"{target} appears signed out ({sel} visible). "
                                "Run `supergravity login` to sign in."
                            ),
                        }

        return None

    async def get_or_open_page(
        self,
        context: Any,
        host_match: str,
        target_url: str,
        *,
        force_navigate: bool = True,
        wait_seconds: float = 0.8,
        nav_timeout_ms: int = 35000,
    ) -> Page:
        async def _safe_goto(page: Page) -> None:
            try:
                await page.goto(target_url, wait_until="domcontentloaded", timeout=nav_timeout_ms)
            except Exception:
                # Some streaming SSR apps (e.g. Next.js) render interactively before domcontentloaded fires.
                if not page.url or page.url == "about:blank":
                    raise
            await asyncio.sleep(wait_seconds)

        for page in context.pages:
            if host_match in (page.url or ""):
                if force_navigate:
                    await _safe_goto(page)
                return page
        page = await context.new_page()
        await _safe_goto(page)
        return page

    async def inspect_controls(self, page: Page) -> dict[str, Any]:
        """Dump visible buttons, text inputs, file inputs, media srcs, and credit indicators."""
        return await page.evaluate(
            """() => {
                const takeText = (el) => (
                    el.innerText
                    || el.getAttribute('aria-label')
                    || el.getAttribute('placeholder')
                    || ''
                ).trim().replace(/\\s+/g, ' ').slice(0, 100);
                const buttons = Array.from(document.querySelectorAll('button, [role="button"]'))
                    .filter(el => el.offsetParent !== null)
                    .slice(0, 40)
                    .map(el => ({
                        text: takeText(el),
                        ariaLabel: el.getAttribute('aria-label') || '',
                        disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true')
                    }));
                const inputs = Array.from(
                    document.querySelectorAll('textarea, input:not([type="hidden"]), [contenteditable="true"], [role="textbox"]')
                )
                    .filter(el => el.offsetParent !== null || el.tagName === 'TEXTAREA')
                    .slice(0, 20)
                    .map(el => ({
                        tag: el.tagName.toLowerCase(),
                        type: el.getAttribute('type') || '',
                        ariaLabel: el.getAttribute('aria-label') || '',
                        placeholder: el.getAttribute('placeholder') || '',
                        role: el.getAttribute('role') || ''
                    }));
                const fileInputs = Array.from(document.querySelectorAll('input[type="file"]')).map(el => ({
                    accept: el.getAttribute('accept') || '',
                    multiple: el.hasAttribute('multiple')
                }));
                const media = {
                    videos: Array.from(document.querySelectorAll('video')).map(v => v.currentSrc || v.src).filter(Boolean).slice(0, 10),
                    audios: Array.from(document.querySelectorAll('audio')).map(a => a.currentSrc || a.src).filter(Boolean).slice(0, 10),
                    images: Array.from(document.querySelectorAll('img')).map(i => i.currentSrc || i.src).filter(Boolean).slice(0, 10),
                };
                const creditMatches = (document.body.innerText || '').match(/\\b\\d[\\d,]*\\s*(?:credits?|points?)\\b/gi) || [];
                return {
                    title: document.title,
                    url: location.href,
                    buttons,
                    inputs,
                    fileInputs,
                    media,
                    creditMatches: creditMatches.slice(0, 5),
                };
            }"""
        )

    async def find_first_locator(self, page: Page, selectors: list[str], timeout_ms: int = 3000):
        for sel in selectors:
            loc = page.locator(sel).first
            with contextlib.suppress(Exception):
                if await loc.count() > 0 and await loc.is_visible(timeout=timeout_ms):
                    return loc, sel
        return None, ""

    async def download_url(self, page: Page, url: str, dest_path: Path) -> dict[str, Any]:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if url.startswith("blob:") or url.startswith("data:"):
            data_b64 = await page.evaluate(
                """async (blobUrl) => {
                    const res = await fetch(blobUrl);
                    const buf = await res.arrayBuffer();
                    const bytes = new Uint8Array(buf);
                    let binary = '';
                    const chunk = 0x8000;
                    for (let i = 0; i < bytes.byteLength; i += chunk) {
                        binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
                    }
                    return btoa(binary);
                }""",
                url,
            )
            dest_path.write_bytes(base64.b64decode(data_b64))
        else:
            resp = await page.request.get(url, timeout=60000)
            if not resp.ok:
                raise RuntimeError(f"Failed downloading {url}: HTTP {resp.status}")
            dest_path.write_bytes(await resp.body())
        return {
            "path": str(dest_path),
            "size_bytes": dest_path.stat().st_size,
            "source_url": url[:240],
        }

    def default_output_path(self, prefix: str, ext: str, explicit: Path | str | None = None) -> Path:
        if explicit:
            return Path(explicit).expanduser()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        return self.config.output_dir / f"{prefix}_{ts}.{ext.lstrip('.')}"
