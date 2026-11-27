from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .config import AppConfig, extract_resume_text
from .llm import LLMClient


INDIA_LOCATION_KEYWORDS = (
    "india",
    "bengaluru",
    "bangalore",
    "hyderabad",
    "pune",
    "mumbai",
    "delhi",
    "noida",
    "gurgaon",
    "gurugram",
    "chennai",
    "kolkata",
)

GLOBAL_REMOTE_KEYWORDS = (
    "worldwide",
    "anywhere",
    "global",
    "international",
    "apac",
    "asia",
)

FOREIGN_LOCKED_KEYWORDS = (
    "united states",
    "usa",
    "u.s.",
    "us only",
    "us-only",
    "us remote",
    "remote - us",
    "remote, us",
    "remote (us",
    "north america",
    "canada",
    "united kingdom",
    "uk only",
    "remote - uk",
    "remote, uk",
    "germany",
    "france",
    "spain",
    "sweden",
    "netherlands",
    "poland",
    "ireland",
    "italy",
    "portugal",
    "switzerland",
    "austria",
    "belgium",
    "denmark",
    "norway",
    "finland",
    "brazil",
    "mexico",
    "colombia",
    "argentina",
    "latam",
    "emea",
    "europe",
    "australia",
    "new zealand",
    "japan",
    "singapore",
    "san francisco",
    "new york",
    "seattle",
    "austin",
    "boston",
    "chicago",
    "los angeles",
    "london",
    "berlin",
    "munich",
    "paris",
    "dublin",
    "toronto",
    "sydney",
)

ENTRY_LEVEL_KEYWORDS = (
    "junior",
    "entry",
    "fresher",
    "new grad",
    "graduate",
    "intern",
    "associate",
    "early career",
    "trainee",
    "apprentice",
)


@dataclass
class MatchResult:
    score: float
    reason: str
    passed_filter: bool
    cover_letter: str = ""
    tailored_answers: dict[str, str] | None = None


class JobMatcher:
    def __init__(self, cfg: AppConfig, llm: LLMClient | None = None):
        self.cfg = cfg
        self.profile = cfg.profile
        self.llm = llm or LLMClient(cfg)
        resume_file = cfg.resolve_path(self.profile.candidate.resume_path)
        self.resume_text = extract_resume_text(resume_file)

    def _candidate_context(self) -> str:
        c = self.profile.candidate
        skills = ", ".join(c.skills)
        parts = [
            f"Name: {c.full_name}",
            f"Current Role: {c.current_title} at {c.current_company} ({c.years_experience} yrs exp)",
            f"Location: {c.location}",
            f"Skills: {skills}",
            f"Summary: {c.summary}",
        ]
        if self.resume_text:
            parts.append(f"Resume Excerpt:\n{self.resume_text[:3500]}")
        return "\n".join(parts)

    def passes_hard_filters(self, job: dict[str, Any]) -> tuple[bool, str]:
        prefs = self.profile.preferences
        title = (job.get("title") or "").lower()
        location = (job.get("location") or "").lower().strip()
        is_remote = bool(job.get("remote")) or ("remote" in location)

        for excluded in prefs.excluded_titles:
            if excluded and excluded.lower() in title:
                return False, f"Excluded title keyword: {excluded}"

        if re.search(r"\b(iii|iv|v|l5|l6|l7|level\s*[456])\b", title):
            return False, "Senior engineering level title"

        if prefs.remote_only and not is_remote:
            return False, "Non-remote role (remote_only=true)"

        # India-based jobs (on-site, hybrid, or remote) always pass location check when India is preferred
        prefers_india = any(k in [p.lower() for p in prefs.preferred_locations] for k in ("india", "bengaluru", "bangalore"))
        if prefers_india and any(k in location for k in INDIA_LOCATION_KEYWORDS):
            return True, ""

        # For remote jobs outside India, reject roles restricted solely to foreign countries/regions
        if is_remote:
            has_global = any(k in location for k in GLOBAL_REMOTE_KEYWORDS)
            has_foreign_lock = any(k in location for k in FOREIGN_LOCKED_KEYWORDS)
            if has_foreign_lock and not has_global:
                return False, f"Country-restricted remote location: '{job.get('location')}'"
            # Pure "Remote" or Worldwide/Global/APAC remote passes
            if not prefs.preferred_locations or any(p.lower() in ("remote", "worldwide", "anywhere", "global") for p in prefs.preferred_locations):
                return True, ""

        if prefs.preferred_locations:
            matched_loc = any(loc.lower() in location for loc in prefs.preferred_locations if loc)
            if not matched_loc:
                return False, f"Location '{job.get('location')}' outside preferred locations"

        return True, ""

    def heuristic_score(self, job: dict[str, Any]) -> tuple[float, str]:
        """Fast local 0-100 scoring based on title fit, skill overlap, and remote/location fit."""
        prefs = self.profile.preferences
        title = (job.get("title") or "").lower()
        desc = (job.get("description") or "").lower()
        combined = f"{title} {desc}"

        score = 25.0
        reasons: list[str] = []

        # Target title matching (up to +35)
        title_hits = [t for t in prefs.target_titles if t and t.lower() in title]
        if title_hits:
            score += 35.0
            reasons.append(f"Title matches '{title_hits[0]}'")
        else:
            # Partial token overlap on target titles
            target_tokens = {
                tok
                for t in prefs.target_titles
                for tok in re.findall(r"[a-z0-9+#.]+", t.lower())
                if len(tok) > 2 and tok not in {"engineer", "developer"}
            }
            partial = [tok for tok in target_tokens if tok in title]
            if partial:
                score += 18.0
                reasons.append(f"Title keywords: {', '.join(partial[:3])}")
            elif any(w in title for w in ("engineer", "developer", "swe", "sde")):
                score += 12.0
                reasons.append("Engineering role")

        # Skill overlap (up to +35)
        skills = self.profile.candidate.skills
        matched_skills = []
        for skill in skills:
            s_low = skill.lower().strip()
            if not s_low:
                continue
            pattern = rf"(?<![a-z0-9]){re.escape(s_low)}(?![a-z0-9])"
            if re.search(pattern, combined):
                matched_skills.append(skill)

        if skills:
            ratio = min(len(matched_skills) / max(min(len(skills), 6), 1), 1.0)
            score += round(ratio * 35.0, 1)
            if matched_skills:
                reasons.append(f"Skills matched ({len(matched_skills)}): {', '.join(matched_skills[:6])}")

        # Entry-level / fresher boost (+10)
        if any(k in title for k in ENTRY_LEVEL_KEYWORDS):
            score += 10.0
            reasons.append("Entry-level / fresher friendly")

        # Remote bonus (+12 to prioritize remote roles)
        if job.get("remote"):
            score += 12.0
            reasons.append("Remote-friendly")

        score = min(max(round(score, 1), 0.0), 100.0)
        reason = "; ".join(reasons) if reasons else "General technical alignment"
        return score, reason

    def template_cover_letter(self, job: dict[str, Any]) -> str:
        c = self.profile.candidate
        skills_str = ", ".join(c.skills[:6]) or "software engineering"
        return (
            f"Hi {job.get('company', 'Hiring')} Team,\n\n"
            f"I am excited to apply for the {job.get('title', 'engineering')} role at {job.get('company', 'your company')}. "
            f"With hands-on experience in {skills_str}, I enjoy building reliable, user-focused software systems "
            f"and shipping high-quality code quickly.\n\n"
            f"{c.summary.strip()}\n\n"
            f"I would welcome the chance to contribute to your engineering team and discuss how my background "
            f"fits this role.\n\n"
            f"Best regards,\n{c.full_name}"
        ).strip()

    async def evaluate_and_tailor(self, job: dict[str, Any], use_llm: bool = True) -> MatchResult:
        ok, reject_reason = self.passes_hard_filters(job)
        if not ok:
            return MatchResult(score=0.0, reason=reject_reason, passed_filter=False)

        h_score, h_reason = self.heuristic_score(job)
        min_score = self.profile.preferences.min_match_score

        # Skip LLM call if clearly far below threshold (saves API quota)
        if not use_llm or not self.llm.enabled or h_score < max(min_score - 20, 30):
            cover = self.template_cover_letter(job) if h_score >= min_score else ""
            answers = {
                "why_interested": self.profile.custom_answers.get(
                    "why_interested",
                    f"Excited to apply my skills to the {job.get('title')} role at {job.get('company')}.",
                )
            }
            return MatchResult(
                score=h_score,
                reason=h_reason,
                passed_filter=True,
                cover_letter=cover,
                tailored_answers=answers,
            )

        system_prompt = (
            "You are a truthful career assistant helping a candidate evaluate job fit and draft concise, "
            "authentic application materials. Never invent experience, degrees, or employers not in the "
            "candidate profile. Respond ONLY with valid JSON."
        )
        user_prompt = (
            f"Candidate Profile:\n{self._candidate_context()}\n\n"
            f"Job Posting:\n"
            f"Company: {job.get('company')}\n"
            f"Title: {job.get('title')}\n"
            f"Location: {job.get('location')}\n"
            f"Description:\n{(job.get('description') or '')[:3500]}\n\n"
            "Return JSON with exactly these keys:\n"
            '{\n'
            '  "score": <number 0-100>,\n'
            '  "reason": "<1-2 concise sentences explaining fit or gaps>",\n'
            '  "cover_letter": "<concise 130-180 word tailored cover letter>",\n'
            '  "why_interested": "<2-3 sentence tailored answer for why this company/role>"\n'
            '}'
        )

        data = await self.llm.complete_json(system_prompt, user_prompt, max_tokens=900)
        if not data or "score" not in data:
            return MatchResult(
                score=h_score,
                reason=h_reason,
                passed_filter=True,
                cover_letter=self.template_cover_letter(job),
                tailored_answers={"why_interested": self.profile.custom_answers.get("why_interested", "")},
            )

        try:
            llm_score = float(data["score"])
        except (TypeError, ValueError):
            llm_score = h_score
        llm_score = min(max(round(llm_score, 1), 0.0), 100.0)

        return MatchResult(
            score=llm_score,
            reason=str(data.get("reason") or h_reason).strip(),
            passed_filter=True,
            cover_letter=str(data.get("cover_letter") or self.template_cover_letter(job)).strip(),
            tailored_answers={
                "why_interested": str(
                    data.get("why_interested") or self.profile.custom_answers.get("why_interested", "")
                ).strip()
            },
        )

    async def answer_custom_question(self, job: dict[str, Any], question_label: str) -> str:
        """Draft an answer for an arbitrary ATS screening question."""
        q_low = question_label.lower()
        c = self.profile.candidate
        wa = self.profile.work_authorization

        if any(k in q_low for k in ("linkedin",)):
            return c.linkedin_url
        if any(k in q_low for k in ("github", "git hub")):
            return c.github_url
        if any(k in q_low for k in ("portfolio", "website", "personal site")):
            return c.portfolio_url
        if any(k in q_low for k in ("salary", "compensation", "pay expectation")):
            return wa.expected_salary or "Open to discussing based on total compensation and scope."
        if any(k in q_low for k in ("notice period", "start date", "when can you start")):
            return wa.notice_period
        if any(k in q_low for k in ("how did you hear", "referral source")):
            return self.profile.custom_answers.get("how_did_you_hear", "Company Careers Page")
        if any(k in q_low for k in ("sponsorship", "visa")):
            return wa.require_sponsorship
        if any(k in q_low for k in ("authorized to work", "legally authorized", "right to work")):
            return wa.authorized_in_country
        if any(k in q_low for k in ("relocate",)):
            return wa.willing_to_relocate
        if any(k in q_low for k in ("why", "interest", "excited", "about this role")):
            tailored = (job.get("tailored_answers") or {}).get("why_interested")
            if tailored:
                return tailored

        if self.llm.enabled:
            system_prompt = (
                "You answer job application screening questions truthfully and concisely (1-3 sentences) "
                "using only facts from the candidate profile. Do not fabricate anything."
            )
            user_prompt = (
                f"Candidate:\n{self._candidate_context()}\n\n"
                f"Role: {job.get('title')} at {job.get('company')}\n"
                f"Question: {question_label}\n"
                "Write a direct, professional answer:"
            )
            ans = await self.llm.complete_text(system_prompt, user_prompt, max_tokens=220)
            if ans:
                return ans

        return self.profile.custom_answers.get("why_interested", "")
