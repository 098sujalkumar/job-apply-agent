from __future__ import annotations

import asyncio
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import AppConfig
from .matcher import JobMatcher

logger = logging.getLogger(__name__)

CAPTCHA_KEYWORDS = (
    "recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "challenges.cloudflare.com",
    "verify you are human",
    "i am not a robot",
    "captcha",
)


@dataclass
class ApplyOutcome:
    status: str  # applied | needs_review | skipped | failed | stop
    notes: str = ""
    fields_filled: int = 0
    detected_gate: str = ""


def detect_ats(url: str) -> str:
    low = (url or "").lower()
    if "greenhouse.io" in low or "gh_jid=" in low:
        return "greenhouse"
    if "lever.co" in low:
        return "lever"
    if "ashbyhq.com" in low:
        return "ashby"
    if "workday" in low or "myworkdayjobs" in low:
        return "workday"
    return "generic"


def infer_field_value(label_text: str, cfg: AppConfig, job: dict[str, Any]) -> str | None:
    """Map an HTML input's label/name/placeholder to a candidate profile value."""
    text = label_text.lower().strip()
    if not text:
        return None
    c = cfg.profile.candidate
    wa = cfg.profile.work_authorization

    if any(k in text for k in ("first name", "first_name", "firstname", "given name")):
        return c.first_name
    if any(k in text for k in ("last name", "last_name", "lastname", "family name", "surname")):
        return c.last_name
    if any(k in text for k in ("full name", "your name", "candidate name", "legal name")) or text == "name":
        return c.full_name
    if "email" in text:
        return c.email
    if any(k in text for k in ("phone", "mobile", "telephone", "contact number")):
        return c.phone
    if "linkedin" in text:
        return c.linkedin_url or None
    if "github" in text:
        return c.github_url or None
    if any(k in text for k in ("portfolio", "website", "personal url", "other website", "blog")):
        return c.portfolio_url or None
    if any(k in text for k in ("current company", "current employer", "company name", "organization", "org")):
        return c.current_company
    if any(k in text for k in ("current title", "current role", "headline")):
        return c.current_title
    if any(k in text for k in ("location", "city", "where are you based", "current address", "country")):
        return c.location
    if any(k in text for k in ("cover letter", "additional information", "cover_letter", "summary", "about yourself")):
        return job.get("tailored_cover_letter") or ""
    if any(k in text for k in ("salary", "compensation", "ctc")):
        return wa.expected_salary or None
    if any(k in text for k in ("notice period", "earliest start", "start date", "when can you start")):
        return wa.notice_period
    if any(k in text for k in ("how did you hear", "where did you hear", "referral source")):
        return cfg.profile.custom_answers.get("how_did_you_hear", "Company Careers Page")
    if "pronoun" in text and cfg.profile.custom_answers.get("pronouns"):
        return cfg.profile.custom_answers["pronouns"]
    if any(k in text for k in ("university", "school", "college", "institution")):
        return "Dayananda Sagar University"
    if any(k in text for k in ("degree", "education")):
        return "M.Sc. Data Science"
    if any(k in text for k in ("years of experience", "experience (years)")):
        return str(int(c.years_experience)) if c.years_experience == int(c.years_experience) else str(c.years_experience)
    return None


class PlaywrightApplier:
    """Human-in-the-loop Playwright form auto-filler across main pages & embedded ATS iframes.

    - Opens a visible Chromium browser with persistent profile.
    - Uploads resume & auto-fills text inputs, textareas, native selects, radio buttons,
      and ARIA comboboxes across both the main page and all iframes (e.g., Greenhouse embeds).
    - Detects CAPTCHAs, anti-bot challenges, and login walls and pauses for the human user
      (never attempts to solve or bypass anti-bot or auth gates).
    - Supports re-running auto-fill (`[f]`) on multi-step forms.
    """

    def __init__(self, cfg: AppConfig, matcher: JobMatcher):
        self.cfg = cfg
        self.matcher = matcher

    async def apply_batch(self, jobs: list[dict[str, Any]], interactive: bool = True) -> list[tuple[int, ApplyOutcome]]:
        if not jobs:
            return []

        if not interactive or not sys.stdin.isatty():
            logger.info("Non-interactive run: leaving %d jobs in queued/needs_review.", len(jobs))
            return [
                (int(j["id"]), ApplyOutcome(status="needs_review", notes="Run `job-agent apply` or use the dashboard to review & submit."))
                for j in jobs
            ]

        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install playwright && playwright install chromium`."
            ) from exc

        profile_dir = self.cfg.resolve_path(self.cfg.profile.automation.browser_profile_dir)
        profile_dir.mkdir(parents=True, exist_ok=True)
        outcomes: list[tuple[int, ApplyOutcome]] = []

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=False,
                viewport={"width": 1280, "height": 900},
            )
            page = context.pages[0] if context.pages else await context.new_page()

            try:
                for idx, job in enumerate(jobs, start=1):
                    print(f"\n[{idx}/{len(jobs)}] Opening: {job['company']} — {job['title']} (score {job.get('match_score')})")
                    print(f"URL: {job['apply_url']}")
                    outcome = await self._process_single_job(page, job)
                    outcomes.append((int(job["id"]), outcome))
                    if outcome.status == "stop":
                        break
                    delay = max(self.cfg.profile.automation.delay_between_jobs_seconds, 1)
                    if idx < len(jobs):
                        await asyncio.sleep(delay)
            finally:
                await context.close()

        return outcomes

    async def open_and_autofill_single(self, job: dict[str, Any]) -> ApplyOutcome:
        """Open a single job in Chromium, auto-fill all frames, and keep it open until user closes the tab."""
        from playwright.async_api import async_playwright

        profile_dir = self.cfg.resolve_path(self.cfg.profile.automation.browser_profile_dir)
        profile_dir.mkdir(parents=True, exist_ok=True)
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=False,
                viewport={"width": 1280, "height": 900},
            )
            page = context.pages[0] if context.pages else await context.new_page()
            try:
                url = job.get("apply_url") or job.get("url")
                ats = detect_ats(url)
                await page.goto(url, wait_until="domcontentloaded", timeout=35000)
                await asyncio.sleep(2.2)
                await self._open_application_form_if_needed(page, ats)
                filled = await self._fill_all_frames(page, job)
                gate = await self._detect_human_gate(page)
                # Keep browser open until the user closes the page/window
                close_evt = asyncio.Event()
                page.on("close", lambda *_: close_evt.set())
                context.on("close", lambda *_: close_evt.set())
                await close_evt.wait()
                return ApplyOutcome(
                    status="needs_review",
                    notes=f"Auto-filled {filled} fields in browser ({ats}).",
                    fields_filled=filled,
                    detected_gate=gate,
                )
            except Exception as exc:
                return ApplyOutcome(status="failed", notes=f"Browser session error: {exc}")
            finally:
                try:
                    await context.close()
                except Exception:
                    pass

    async def _process_single_job(self, page: Any, job: dict[str, Any]) -> ApplyOutcome:
        url = job.get("apply_url") or job.get("url")
        ats = detect_ats(url)
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=35000)
            await asyncio.sleep(2.2)
        except Exception as exc:
            return ApplyOutcome(status="failed", notes=f"Failed to load page: {exc}")

        await self._open_application_form_if_needed(page, ats)

        gate = await self._detect_human_gate(page)
        if gate:
            print(f"  [!] Detected {gate}. Please handle it directly in Chromium (never bypassed automatically).")
            choice = await self._prompt_user(
                "  Press [Enter] after handling it in Chromium to run auto-fill, [s] skip, [r] review later, [q] quit: "
            )
            if choice == "q":
                return ApplyOutcome(status="stop", notes="User ended session", detected_gate=gate)
            if choice == "s":
                return ApplyOutcome(status="skipped", notes=f"Skipped at {gate}", detected_gate=gate)
            if choice == "r":
                return ApplyOutcome(status="needs_review", notes=f"Paused at {gate}", detected_gate=gate)

        total_filled = await self._fill_all_frames(page, job)

        while True:
            post_gate = await self._detect_human_gate(page)
            gate_note = f" (Note: {post_gate} present — complete it in Chromium before submitting)" if post_gate else ""
            print(f"  [+] Auto-filled {total_filled} fields across page & iframes ({ats}).{gate_note}")
            print("  --> Review in Chromium and click Submit. (If there's a Next page, click Next then press [f] to auto-fill again!)")
            choice = await self._prompt_user(
                "  Outcome? [a] Applied  [f] Auto-fill again  [r] Review later  [s] Skip  [q] Stop: "
            )
            if choice == "f":
                more = await self._fill_all_frames(page, job)
                total_filled += more
                print(f"  [+] Re-filled {more} additional fields.")
                continue
            if choice == "a":
                return ApplyOutcome(
                    status="applied",
                    notes=f"Submitted after review ({total_filled} fields filled)",
                    fields_filled=total_filled,
                )
            if choice == "s":
                return ApplyOutcome(status="skipped", notes="Skipped by user during review", fields_filled=total_filled)
            if choice == "q":
                return ApplyOutcome(status="stop", notes="Session stopped by user", fields_filled=total_filled)
            return ApplyOutcome(
                status="needs_review",
                notes=f"Left for later review ({total_filled} fields filled)",
                fields_filled=total_filled,
            )

    async def _fill_all_frames(self, page: Any, job: dict[str, Any]) -> int:
        """Run resume upload & form filling across the main frame and all embedded iframes."""
        filled = 0
        frames = list(page.frames)
        for frame in frames:
            try:
                filled += await self._upload_resume(frame)
                filled += await self._fill_form_inputs(frame, job)
                filled += await self._fill_selects(frame)
                filled += await self._fill_radios(frame)
            except Exception:
                continue
        return filled

    async def _open_application_form_if_needed(self, page: Any, ats: str) -> None:
        """Click an 'Apply' tab/button on job description pages to reveal the form."""
        selectors = [
            "a:has-text('Apply for this job')",
            "button:has-text('Apply for this job')",
            "a:has-text('Apply Now')",
            "button:has-text('Apply Now')",
            "a:has-text('Apply')",
            "button:has-text('Apply')",
        ]
        # Skip clicking if the form inputs are already visible
        try:
            existing_inputs = await page.locator("input[type='email'], input[name*='email' i], input[type='file']").count()
            if existing_inputs > 0:
                return
        except Exception:
            pass

        for sel in selectors:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=1200):
                    await btn.click()
                    await asyncio.sleep(2.0)
                    return
            except Exception:
                continue

    async def _detect_human_gate(self, page: Any) -> str:
        """Detect CAPTCHA/anti-bot challenges or login walls without interacting with them."""
        for frame in page.frames:
            try:
                content = (await frame.content()).lower()
                for kw in CAPTCHA_KEYWORDS:
                    if kw in content:
                        return f"anti-bot/CAPTCHA ({kw})"
                pw_inputs = frame.locator("input[type='password']:visible")
                if await pw_inputs.count() > 0:
                    return "login/account wall"
            except Exception:
                continue
        return ""

    async def _upload_resume(self, frame: Any) -> int:
        resume_file: Path = self.cfg.resolve_path(self.cfg.profile.candidate.resume_path)
        if not resume_file.exists():
            return 0
        try:
            file_inputs = frame.locator("input[type='file']")
            count = await file_inputs.count()
            for i in range(count):
                inp = file_inputs.nth(i)
                attrs = await inp.evaluate(
                    "el => ((el.name||'') + ' ' + (el.id||'') + ' ' + (el.getAttribute('aria-label')||'')).toLowerCase()"
                )
                if "cover" in attrs:
                    continue
                if i == 0 or any(k in attrs for k in ("resume", "cv", "attachment", "file")):
                    await inp.set_input_files(str(resume_file))
                    await asyncio.sleep(0.6)
                    return 1
        except Exception as exc:
            logger.debug("Resume upload skipped: %s", exc)
        return 0

    async def _fill_form_inputs(self, frame: Any, job: dict[str, Any]) -> int:
        filled = 0
        locator = frame.locator(
            "input:not([type='hidden']):not([type='file']):not([type='submit']):not([type='button'])"
            ":not([type='checkbox']):not([type='radio']):not([type='password']):not([type='search']), textarea"
        )
        try:
            count = await locator.count()
        except Exception:
            return 0

        for i in range(min(count, 45)):
            el = locator.nth(i)
            try:
                if not await el.is_visible(timeout=400):
                    continue
                existing = (await el.input_value()).strip()
                if existing:
                    continue

                meta = await el.evaluate(
                    """el => {
                        let labelText = '';
                        if (el.id) {
                            const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                            if (lbl) labelText = lbl.innerText || '';
                        }
                        if (!labelText) {
                            const parentLabel = el.closest('label');
                            if (parentLabel) labelText = parentLabel.innerText || '';
                        }
                        if (!labelText) {
                            const container = el.closest('div, fieldset, li, section');
                            if (container) {
                                const lbl = container.querySelector('label, legend, p, span');
                                if (lbl) labelText = lbl.innerText || '';
                            }
                        }
                        return {
                            tag: el.tagName.toLowerCase(),
                            role: el.getAttribute('role') || '',
                            label: (labelText || '').slice(0, 200),
                            name: el.name || '',
                            id: el.id || '',
                            placeholder: el.placeholder || '',
                            aria: el.getAttribute('aria-label') || ''
                        };
                    }"""
                )
                # Skip custom comboboxes here unless it's a location input
                combined_label = " ".join(
                    str(meta.get(k, "")).strip() for k in ("label", "aria", "placeholder", "name", "id")
                ).strip()
                val = infer_field_value(combined_label, self.cfg, job)

                if not val and meta.get("tag") == "textarea" and len(meta.get("label", "")) >= 10:
                    val = await self.matcher.answer_custom_question(job, meta["label"])

                if val:
                    await el.fill(val)
                    # If it's a React/ARIA combobox (e.g. location/country), press Enter to pick top suggestion if shown
                    if meta.get("role") == "combobox":
                        await asyncio.sleep(0.4)
                        await el.press("Enter")
                    filled += 1
            except Exception:
                continue

        return filled

    async def _fill_selects(self, frame: Any) -> int:
        filled = 0
        wa = self.cfg.profile.work_authorization
        selects = frame.locator("select")
        try:
            count = await selects.count()
        except Exception:
            return 0

        for i in range(min(count, 25)):
            sel = selects.nth(i)
            try:
                if not await sel.is_visible(timeout=400):
                    continue
                label = await sel.evaluate(
                    """el => {
                        const c = el.closest('div, fieldset, li');
                        const l = c ? c.querySelector('label, legend') : null;
                        return ((l ? l.innerText : '') + ' ' + (el.name||'') + ' ' + (el.id||'')).toLowerCase();
                    }"""
                )
                target = ""
                if "sponsor" in label or "visa" in label:
                    target = wa.require_sponsorship
                elif "authorized" in label or "legally" in label or "right to work" in label:
                    target = wa.authorized_in_country
                elif "relocat" in label:
                    target = wa.willing_to_relocate
                elif "country" in label:
                    target = "India"
                if not target:
                    continue

                options = await sel.evaluate(
                    "el => Array.from(el.options).map(o => ({value: o.value, text: (o.text||'').trim()}))"
                )
                for opt in options:
                    if target.lower() in opt["text"].lower():
                        await sel.select_option(value=opt["value"])
                        filled += 1
                        break
            except Exception:
                continue
        return filled

    async def _fill_radios(self, frame: Any) -> int:
        """Auto-select Yes/No radio buttons for work authorization, sponsorship, and relocation."""
        filled = 0
        wa = self.cfg.profile.work_authorization
        fieldsets = frame.locator("fieldset, div[role='radiogroup']")
        try:
            count = await fieldsets.count()
        except Exception:
            return 0

        for i in range(min(count, 15)):
            group = fieldsets.nth(i)
            try:
                if not await group.is_visible(timeout=300):
                    continue
                text = (await group.inner_text()).lower()
                target = ""
                if "sponsor" in text or "visa" in text:
                    target = wa.require_sponsorship
                elif "authorized" in text or "legally" in text or "right to work" in text:
                    target = wa.authorized_in_country
                elif "relocat" in text:
                    target = wa.willing_to_relocate
                if not target:
                    continue

                opt = group.locator(f"label:has-text('{target}')").first
                if await opt.is_visible(timeout=300):
                    await opt.click()
                    filled += 1
            except Exception:
                continue
        return filled

    @staticmethod
    async def _prompt_user(prompt: str) -> str:
        loop = asyncio.get_running_loop()
        ans = await loop.run_in_executor(None, lambda: input(prompt))
        return ans.strip().lower()
