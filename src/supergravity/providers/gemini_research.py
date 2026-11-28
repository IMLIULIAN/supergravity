"""Playwright CDP provider for Gemini Web Deep Research (gemini.google.com)."""
from __future__ import annotations

import asyncio
import contextlib
import sys
import time
from pathlib import Path
from typing import Any

from playwright.async_api import Page, async_playwright

from supergravity.core.browser_session import cdp_session, cdp_status
from supergravity.core.lock import acquire_job_lock
from supergravity.core.provider_base import BaseWebProvider


class GeminiResearchProvider(BaseWebProvider):
    """Drives gemini.google.com Deep Research using the user's paid web subscription quota."""

    provider_id = "gemini_research"

    @staticmethod
    def _log(msg: str) -> None:
        print(f"[supergravity:gemini_research] {msg}", file=sys.stderr, flush=True)

    @staticmethod
    async def _is_checked(locator: Any) -> bool:
        with contextlib.suppress(Exception):
            aria_checked = (await locator.get_attribute("aria-checked") or "").lower()
            if aria_checked == "true":
                return True
            cls = (await locator.get_attribute("class") or "").lower()
            if "selected" in cls.split():
                return True
        return False

    async def _ensure_option_checked(self, page: Page, opt_btn: Any) -> bool:
        """Ensure a menuitemcheckbox option is checked without accidentally toggling it off."""
        if await self._is_checked(opt_btn):
            with contextlib.suppress(Exception):
                await page.keyboard.press("Escape")
            await asyncio.sleep(0.5)
            return True
        await opt_btn.click()
        await asyncio.sleep(0.9)
        return True

    async def _select_deep_research_mode(self, page: Page) -> dict[str, Any]:
        sel = self.section_selectors("gemini_research")

        # 0. Fast-path: detect active Deep Research pill ("Deselect Deep research") without touching menus
        active_pill, active_sel = await self.find_first_locator(
            page, sel.get("active_mode_indicators", []), timeout_ms=1000
        )
        if active_pill is not None:
            return {"selected": True, "already_selected": True, "via": "active_pill", "selector": active_sel}

        # 1. Check if Deep Research chip/button is directly visible on the composer bar
        direct_btn, direct_sel = await self.find_first_locator(
            page, sel.get("deep_research_options", []), timeout_ms=1200
        )
        if direct_btn is not None:
            already = await self._is_checked(direct_btn)
            await self._ensure_option_checked(page, direct_btn)
            return {"selected": True, "already_selected": already, "via": "direct", "selector": direct_sel}

        # 2. Otherwise open the Tools menu first, then select Deep Research (expanding "More tools" if nested)
        tools_btn, tools_sel = await self.find_first_locator(page, sel.get("tools_buttons", []), timeout_ms=3000)
        if tools_btn is not None:
            await tools_btn.click()
            await asyncio.sleep(1.0)
            opt_btn, opt_sel = await self.find_first_locator(
                page, sel.get("deep_research_options", []), timeout_ms=1500
            )
            if opt_btn is not None:
                already = await self._is_checked(opt_btn)
                await self._ensure_option_checked(page, opt_btn)
                return {
                    "selected": True,
                    "already_selected": already,
                    "via": "tools_menu",
                    "tools_selector": tools_sel,
                    "selector": opt_sel,
                }

            more_btn, more_sel = await self.find_first_locator(
                page, sel.get("more_tools_buttons", []), timeout_ms=2000
            )
            if more_btn is not None:
                # Angular gem-menu-item submenus (aria-haspopup="menu") may open on hover, ArrowRight, or click
                for trigger in ("hover", "arrow_right", "click"):
                    with contextlib.suppress(Exception):
                        if trigger == "hover":
                            await more_btn.hover()
                        elif trigger == "arrow_right":
                            await more_btn.focus()
                            await page.keyboard.press("ArrowRight")
                        else:
                            await more_btn.click()
                    await asyncio.sleep(0.8)
                    opt_btn, opt_sel = await self.find_first_locator(
                        page, sel.get("deep_research_options", []), timeout_ms=1500
                    )
                    if opt_btn is not None:
                        already = await self._is_checked(opt_btn)
                        await self._ensure_option_checked(page, opt_btn)
                        return {
                            "selected": True,
                            "already_selected": already,
                            "via": f"tools_menu>more_tools({trigger})",
                            "tools_selector": tools_sel,
                            "more_tools_selector": more_sel,
                            "selector": opt_sel,
                        }

            # Close menu gracefully if option wasn't found
            with contextlib.suppress(Exception):
                await page.keyboard.press("Escape")

        return {"selected": False, "already_selected": False, "via": None, "selector": ""}

    async def _fill_gemini_prompt(self, page: Page, prompt_box: Any, query: str) -> str:
        normalized = query.replace("\r\n", "\n").strip()
        await prompt_box.click()
        await asyncio.sleep(0.2)
        tag_name = await prompt_box.evaluate("el => el.tagName.toLowerCase()")
        if tag_name in ("textarea", "input"):
            await prompt_box.fill(normalized)
            return await prompt_box.input_value()
        # Quill / contenteditable composer on gemini.google.com
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")
        await asyncio.sleep(0.15)
        await page.keyboard.insert_text(normalized)
        await asyncio.sleep(0.4)
        return (await prompt_box.inner_text()).strip()

    async def _extract_latest_report(self, page: Page) -> dict[str, Any]:
        sel = self.section_selectors("gemini_research")
        containers = sel.get(
            "report_containers",
            ["deep-research-immersive-panel", "immersive-panel", "extended-response-panel", "model-response", "message-content", ".markdown", "article"],
        )
        return await page.evaluate(
            r"""(selectors) => {
                let bestText = '';
                let bestSel = '';
                let immersiveText = '';
                let immersiveSel = '';
                let hasImmersive = false;
                let hasPlanWidget = Boolean(document.querySelector('deep-research-confirmation-widget'));
                const responses = Array.from(document.querySelectorAll('model-response'));
                let responseCount = responses.length;
                let latestResponseText = responses.length ? (responses[responses.length - 1].innerText || '').trim() : '';
                for (const s of selectors) {
                    const nodes = Array.from(document.querySelectorAll(s));
                    if (!nodes.length) continue;
                    const isImm = s.includes('immersive') || s.includes('extended-response');
                    if (isImm) hasImmersive = true;
                    for (const node of nodes) {
                        const candidate = (node.innerText || '').trim();
                        if (isImm && candidate.length > immersiveText.length) {
                            immersiveText = candidate;
                            immersiveSel = s;
                        }
                        if (candidate.length > bestText.length) {
                            bestText = candidate;
                            bestSel = s;
                        }
                    }
                }
                const immEl = document.querySelector('deep-research-immersive-panel') || document.querySelector('immersive-panel');
                let immReportText = '';
                let immThinkingText = '';
                let immToolbarExport = false;
                if (immEl) {
                    const toolbarBtns = Array.from(immEl.querySelectorAll('toolbar button, header button, button'));
                    immToolbarExport = toolbarBtns.some(b =>
                        /export|share|copy|导出|共享|复制/i.test((b.innerText || '') + ' ' + (b.getAttribute('aria-label') || ''))
                        && !/copy prompt/i.test(b.getAttribute('aria-label') || '')
                    );
                    const tp = immEl.querySelector('thinking-panel');
                    if (tp) immThinkingText = (tp.innerText || '').trim();
                    const mdNodes = Array.from(immEl.querySelectorAll('message-content, .markdown, structured-content-container, response-element'));
                    for (const md of mdNodes) {
                        const isThought = Boolean(md.closest('thinking-panel, model-thoughts, [class*="thought" i], [class*="thinking" i], .research-steps, .processing-state'));
                        const t = (md.innerText || '').trim();
                        if (isThought) {
                            if (t.length > immThinkingText.length) immThinkingText = t;
                        } else if (t.length > immReportText.length) {
                            immReportText = t;
                        }
                    }
                    const immRaw = (immEl.innerText || '').trim();
                    if (/Starting research\.\.\.|Researching websites|Searching the web|正在生成您的报告/i.test(immRaw.slice(0, 260)) && !immToolbarExport) {
                        immThinkingText = immThinkingText || immRaw;
                        immReportText = '';
                    }
                }
                const hasEntryChip = Boolean(document.querySelector('immersive-entry-chip'));
                const hasProcessingCard = Boolean(document.querySelector('gem-processing-card'));
                const researchingHint = hasProcessingCard || /starting research|researching|analyzing|searching|正在研究|正在搜索|正在分析|正在生成您的报告|思考中/i.test(
                    (immersiveText || latestResponseText).slice(0, 320)
                );
                return {
                    text: immReportText.length >= 400 ? immReportText : bestText,
                    selector: immReportText.length >= 400 ? 'deep-research-immersive-panel' : bestSel,
                    immersiveText: immReportText,
                    immThinkingLen: immThinkingText.length,
                    immToolbarExport,
                    immersiveSel: immEl ? immEl.tagName.toLowerCase() : immersiveSel,
                    latestResponseText,
                    hasImmersive,
                    hasEntryChip,
                    hasProcessingCard,
                    hasPlanWidget,
                    researchingHint,
                    responseCount,
                };
            }""",
            containers,
        )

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
        sel = self.section_selectors("gemini_research")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                page = await self.get_or_open_page(
                    browser.contexts[0], sel["host_match"], sel["url"], wait_seconds=2.5
                )
                blocker = await self.check_blockers(
                    page,
                    "gemini_research",
                    signed_out_selectors=sel.get("signed_out_indicators"),
                )
                if blocker:
                    return {"status": blocker["status"], "gemini_research": blocker, "cdp": cdp}
                prompt_box, prompt_sel = await self.find_first_locator(
                    page, sel.get("prompt_inputs", []), timeout_ms=5000
                )
                inspected = await self.inspect_controls(page)
                return {
                    "status": "ok",
                    "gemini_research": {
                        "status": "ready" if prompt_box is not None else "composer_not_found",
                        "url": inspected["url"],
                        "title": inspected["title"],
                        "prompt_selector": prompt_sel,
                    },
                }

    async def inspect(self) -> dict[str, Any]:
        sel = self.section_selectors("gemini_research")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready
            async with async_playwright() as pw:
                browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                page = await self.get_or_open_page(browser.contexts[0], sel["host_match"], sel["url"])
                blocker = await self.check_blockers(
                    page,
                    "gemini_research",
                    signed_out_selectors=sel.get("signed_out_indicators"),
                )
                inspected = await self.inspect_controls(page)
                return {
                    "status": blocker["status"] if blocker else "ok",
                    "target": "gemini_research",
                    "blocker": blocker,
                    "page": inspected,
                }

    async def run_deep_research(
        self,
        *,
        query: str = "",
        submit: bool = False,
        auto_start: bool = True,
        out_path: Path | None = None,
        timeout: int = 1800,
        resume_url: str = "",
    ) -> dict[str, Any]:
        """Prepare, submit, or resume a Gemini Web Deep Research report (submit=False prepares only)."""
        sel = self.section_selectors("gemini_research")
        async with cdp_session(self.config) as ready:
            if not ready["ok"]:
                return ready

            with acquire_job_lock(self.config.lock_file("gemini_research"), label="Gemini Deep Research"):
                async with async_playwright() as pw:
                    browser = await pw.chromium.connect_over_cdp(ready["cdp"]["cdp_url"])
                    target_url = resume_url.strip() or sel["url"]
                    page = await self.get_or_open_page(
                        browser.contexts[0], sel["host_match"], target_url, wait_seconds=3.0
                    )
                    blocker = await self.check_blockers(
                        page,
                        "gemini_research",
                        signed_out_selectors=sel.get("signed_out_indicators"),
                    )
                    if blocker:
                        return blocker

                    mode_info: dict[str, Any] = {"selected": True, "via": "resumed"}
                    initial_response_count = 0

                    if resume_url.strip():
                        # Wait up to 60s for resumed chat DOM (model-response / confirmation widget) to hydrate
                        self._log(f"resuming {resume_url}")
                        for _ in range(60):
                            snap = await self._extract_latest_report(page)
                            if len(snap["text"]) > 100 or snap["hasPlanWidget"] or snap["hasImmersive"]:
                                break
                            await asyncio.sleep(1.0)
                    else:
                        if not query.strip():
                            return {"status": "error", "error": "Provide a non-empty query or resume_url."}
                        mode_info = await self._select_deep_research_mode(page)
                        self._log(f"mode_info={mode_info}")
                        prompt_box, prompt_sel = await self.find_first_locator(
                            page, sel.get("prompt_inputs", []), timeout_ms=5000
                        )
                        if prompt_box is None:
                            return {
                                "status": "selector_not_found",
                                "error": "Could not locate Gemini prompt input box.",
                                "mode": mode_info,
                                "page": await self.inspect_controls(page),
                            }

                        filled_text = await self._fill_gemini_prompt(page, prompt_box, query)
                        await asyncio.sleep(0.8)
                        send_btn, send_sel = await self.find_first_locator(
                            page, sel.get("send_buttons", []), timeout_ms=3000
                        )

                        if not submit:
                            return {
                                "status": "prepared",
                                "submitted": False,
                                "url": page.url,
                                "deep_research_mode": mode_info,
                                "prompt_selector": prompt_sel,
                                "filled_chars": len(filled_text),
                                "send_selector": send_sel,
                                "send_disabled": await send_btn.is_disabled() if send_btn is not None else None,
                            }

                        initial_url = page.url
                        if send_btn is not None:
                            await send_btn.click()
                        else:
                            await prompt_box.click()
                            await page.keyboard.press("Enter")

                        submitted_ok = False
                        for attempt in range(2):
                            verify_deadline = time.monotonic() + 14.0
                            while time.monotonic() < verify_deadline:
                                cur_url = page.url or ""
                                box_now = ""
                                with contextlib.suppress(Exception):
                                    box_now = (await prompt_box.inner_text()).strip()
                                stop_btn_now, _ = await self.find_first_locator(
                                    page, sel.get("stop_buttons", []), timeout_ms=400
                                )
                                start_btn_now, _ = await self.find_first_locator(
                                    page, sel.get("start_research_buttons", []), timeout_ms=400
                                )
                                snap_now = await self._extract_latest_report(page)
                                if (
                                    cur_url != initial_url
                                    or len(box_now) == 0
                                    or stop_btn_now is not None
                                    or start_btn_now is not None
                                    or len(snap_now["text"]) >= 40
                                ):
                                    submitted_ok = True
                                    break
                                await asyncio.sleep(1.0)
                            if submitted_ok:
                                break
                            if attempt == 0:
                                self._log("Initial send click did not dispatch; retrying via keyboard Enter.")
                                with contextlib.suppress(Exception):
                                    await prompt_box.click()
                                    await page.keyboard.press("Enter")

                        if not submitted_ok:
                            return {
                                "status": "submit_failed",
                                "error": "Prompt was filled but Gemini did not start a conversation after send.",
                                "url": page.url,
                                "deep_research_mode": mode_info,
                                "filled_chars": len(filled_text),
                                "page": await self.inspect_controls(page),
                            }
                        self._log(f"submitted ok; url={page.url}")

                    deadline = time.monotonic() + timeout
                    submit_ts = time.monotonic()
                    started_research = False
                    plan_text = ""
                    last_text = ""
                    last_sel = ""
                    last_imm_len = -1
                    last_progress_ts = time.monotonic()
                    plan_reloaded = False
                    stable_ticks = 0
                    completed = False

                    while time.monotonic() < deadline:
                        blocker = await self.check_blockers(
                            page,
                            "gemini_research",
                            signed_out_selectors=sel.get("signed_out_indicators"),
                        )
                        if blocker:
                            return blocker

                        # If research was already kicked off (2nd response / entry chip exists), don't re-click old plan widget
                        pre_snap = await self._extract_latest_report(page)
                        if not started_research and (pre_snap["hasImmersive"] or pre_snap["hasEntryChip"] or pre_snap["responseCount"] >= 2):
                            started_research = True

                        # If the report card collapsed to an immersive-entry-chip (e.g. after reload), click it to open panel
                        if pre_snap["hasEntryChip"] and not pre_snap["hasImmersive"]:
                            chip = page.locator("immersive-entry-chip").first
                            with contextlib.suppress(Exception):
                                if await chip.count() > 0 and await chip.is_visible():
                                    await chip.click()
                                    await asyncio.sleep(2.5)

                        # Click "Start research" / "开始研究" once Gemini presents <deep-research-confirmation-widget>
                        if auto_start and not started_research:
                            start_btn, start_sel = await self.find_first_locator(
                                page, sel.get("start_research_buttons", []), timeout_ms=1200
                            )
                            if start_btn is not None:
                                snap_before = await self._extract_latest_report(page)
                                plan_text = snap_before["text"]
                                initial_response_count = snap_before["responseCount"]
                                # Gemini's floating <back-to-bottom-fab> often overlaps the bottom of the plan card.
                                with contextlib.suppress(Exception):
                                    await start_btn.evaluate("el => el.scrollIntoView({block: 'center'})")
                                    await asyncio.sleep(0.3)
                                try:
                                    await start_btn.click(timeout=5000)
                                except Exception:
                                    await start_btn.evaluate("el => el.click()")
                                started_research = True
                                self._log(
                                    f"clicked Start research via {start_sel} (plan_chars={len(plan_text)}, responses={initial_response_count})"
                                )
                                last_text = ""
                                last_imm_len = -1
                                last_progress_ts = time.monotonic()
                                stable_ticks = 0
                                await asyncio.sleep(8.0)
                                continue

                        # Detect active generation, export controls, and best report container
                        stop_btn, _ = await self.find_first_locator(
                            page, sel.get("stop_buttons", []), timeout_ms=500
                        )
                        has_export, _ = await self.find_first_locator(
                            page, sel.get("export_buttons", []), timeout_ms=500
                        )
                        snap = await self._extract_latest_report(page)
                        imm_text = snap["immersiveText"]
                        has_any_export = has_export is not None or bool(snap.get("immToolbarExport"))
                        text = imm_text if len(imm_text) >= 1000 else snap["text"]
                        last_sel = snap["immersiveSel"] if len(imm_text) >= 1000 else snap["selector"]

                        progress_metric = len(imm_text) + int(snap.get("immThinkingLen", 0))
                        if progress_metric != last_imm_len:
                            last_imm_len = progress_metric
                            last_progress_ts = time.monotonic()

                        looks_like_plan = (
                            bool(plan_text and text[:120] == plan_text[:120])
                            or "我拟定了一个研究方案" in text[:160]
                            or "put together a research plan" in text[:160].lower()
                            or "here is my research plan" in text[:160].lower()
                        )
                        if resume_url.strip() and not started_research and (snap["hasImmersive"] or snap["hasEntryChip"] or not snap["hasPlanWidget"]):
                            started_research = True

                        # While waiting for the Research Plan to finish generating (can take 1–3 min on complex queries)
                        elapsed = time.monotonic() - submit_ts
                        if auto_start and not started_research and not snap["hasImmersive"] and not has_any_export:
                            if not plan_reloaded and elapsed >= 75.0 and len(text) < 200 and "/app/" in (page.url or ""):
                                self._log(f"reloading {page.url} to refresh pending research plan")
                                plan_reloaded = True
                                with contextlib.suppress(Exception):
                                    await page.reload(wait_until="domcontentloaded", timeout=35000)
                                    await asyncio.sleep(5.0)
                                continue
                            if elapsed < 240.0 or stop_btn is not None or snap["hasPlanWidget"]:
                                await asyncio.sleep(5.0)
                                continue

                        # Once started, never accept the old research plan, processing card (unless report+export ready), or thinking-only text
                        report_panel_ready = has_any_export and len(imm_text) >= 1500 and not looks_like_plan
                        still_loading_report = (
                            stop_btn is not None
                            or looks_like_plan
                            or (not report_panel_ready and bool(snap.get("hasProcessingCard")))
                            or (snap["hasImmersive"] and len(imm_text) < 1500)
                            or (snap["researchingHint"] and not report_panel_ready)
                        )
                        if still_loading_report:
                            if int(elapsed) % 30 < 7:
                                self._log(
                                    f"research in progress (elapsed={int(elapsed)}s, report_chars={len(imm_text)}, think_chars={snap.get('immThinkingLen', 0)}, proc_card={snap.get('hasProcessingCard')}, export={has_any_export}, stop={stop_btn is not None})"
                                )
                            # Only reload if there is NO active live stream (stop_btn is None) and progress stalled >= 120s
                            if (
                                started_research
                                and stop_btn is None
                                and (time.monotonic() - last_progress_ts) >= 120.0
                                and "/app/" in (page.url or "")
                            ):
                                self._log(f"reloading {page.url} to refresh cloud Deep Research progress")
                                with contextlib.suppress(Exception):
                                    await page.reload(wait_until="domcontentloaded", timeout=35000)
                                    await asyncio.sleep(5.0)
                                last_progress_ts = time.monotonic()
                            last_text = text
                            stable_ticks = 0
                            await asyncio.sleep(6.0)
                            continue

                        # Report is complete when immersive report or long non-plan report stabilizes
                        has_new_long_report = len(imm_text) >= 1500 or (
                            not looks_like_plan and len(text) >= max(2500, len(plan_text) + 1000)
                        )
                        if (has_any_export and len(text) >= 1200 and not looks_like_plan) or has_new_long_report:
                            if text == last_text:
                                stable_ticks += 1
                                if stable_ticks >= 3 or ((has_any_export or len(imm_text) >= 2000) and stable_ticks >= 2):
                                    self._log(
                                        f"report completed (chars={len(text)}, imm_chars={len(imm_text)}, sel={last_sel}, export={has_any_export})"
                                    )
                                    completed = True
                                    break
                            else:
                                last_text = text
                                stable_ticks = 0
                        else:
                            last_text = text
                            stable_ticks = 0

                        await asyncio.sleep(6.0)

                    if not completed:
                        return {
                            "status": "timeout",
                            "message": f"Timed out after {timeout}s waiting for Gemini Deep Research report.",
                            "url": page.url,
                            "started_research": started_research,
                            "last_chars": len(last_text),
                            "preview": last_text[:400],
                        }

                    dest = self.default_output_path("gemini_deep_research", "md", out_path)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    title = await page.title()
                    header_lines = [f"# {title or 'Gemini Deep Research'}", ""]
                    if query.strip():
                        header_lines.append(f"- Query: {query.strip().splitlines()[0][:200]}")
                    header_lines.append(f"- URL: {page.url}")
                    header_lines.append(f"- Extracted Container: `{last_sel}`")
                    header_lines.extend(["", "---", "", ""])
                    dest.write_text("\n".join(header_lines) + last_text + "\n", encoding="utf-8")
                    return {
                        "status": "ok",
                        "submitted": True,
                        "started_research": started_research,
                        "deep_research_mode": mode_info,
                        "url": page.url,
                        "title": title,
                        "path": str(dest),
                        "chars": len(last_text),
                        "preview": last_text[:800],
                    }
