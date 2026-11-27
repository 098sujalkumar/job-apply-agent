from pathlib import Path

import pytest

from job_agent.config import AppConfig, CandidateInfo, JobPreferences, ProfileConfig, SourcesConfig
from job_agent.matcher import JobMatcher


def _make_cfg(tmp_path: Path) -> AppConfig:
    profile = ProfileConfig(
        candidate=CandidateInfo(
            first_name="Sujal",
            last_name="Kumar",
            email="sujal@example.com",
            skills=["Python", "FastAPI", "React", "SQL", "Docker"],
            summary="Full-stack & AI engineer.",
        ),
        preferences=JobPreferences(
            target_titles=["Software Engineer", "Backend Engineer", "AI Engineer"],
            excluded_titles=["Staff", "Principal", "Sales"],
            preferred_locations=["Remote", "Bengaluru", "India"],
            min_match_score=60,
        ),
    )
    return AppConfig(
        root_dir=tmp_path,
        profile_path=tmp_path / "profile.yaml",
        sources_path=tmp_path / "sources.yaml",
        db_path=tmp_path / "jobs.db",
        profile=profile,
        sources=SourcesConfig(),
        llm_provider="none",
    )


@pytest.mark.asyncio
async def test_matcher_filters_and_scores_locally(tmp_path: Path):
    matcher = JobMatcher(_make_cfg(tmp_path))

    good_job = {
        "company": "Acme",
        "title": "Backend Engineer",
        "location": "Remote",
        "remote": True,
        "description": "We use Python, FastAPI, Docker, and SQL every day.",
    }
    res_good = await matcher.evaluate_and_tailor(good_job, use_llm=False)
    assert res_good.passed_filter is True
    assert res_good.score >= 70
    assert "Acme" in res_good.cover_letter

    excluded_job = {
        "company": "Acme",
        "title": "Staff Software Engineer",
        "location": "Remote",
        "remote": True,
        "description": "Python",
    }
    res_excl = await matcher.evaluate_and_tailor(excluded_job, use_llm=False)
    assert res_excl.passed_filter is False

    wrong_loc = {
        "company": "Acme",
        "title": "Software Engineer",
        "location": "Austin, TX (On-site)",
        "remote": False,
        "description": "Python",
    }
    res_loc = await matcher.evaluate_and_tailor(wrong_loc, use_llm=False)
    assert res_loc.passed_filter is False

    us_only_remote = {
        "company": "Acme",
        "title": "AI Engineer",
        "location": "Remote - United States",
        "remote": True,
        "description": "Python FastAPI",
    }
    res_us = await matcher.evaluate_and_tailor(us_only_remote, use_llm=False)
    assert res_us.passed_filter is False

    india_onsite = {
        "company": "Acme",
        "title": "Junior AI Engineer",
        "location": "Bengaluru, India",
        "remote": False,
        "description": "Python FastAPI",
    }
    res_in = await matcher.evaluate_and_tailor(india_onsite, use_llm=False)
    assert res_in.passed_filter is True

    worldwide_remote = {
        "company": "Acme",
        "title": "AI Automation Engineer",
        "location": "Remote (Worldwide)",
        "remote": True,
        "description": "Python FastAPI",
    }
    res_ww = await matcher.evaluate_and_tailor(worldwide_remote, use_llm=False)
    assert res_ww.passed_filter is True


def test_extract_docx_resume():
    from job_agent.config import extract_resume_text

    resume = Path("/Users/sujalkumar/job-apply-agent/data/Sujal_Kumar_Resume.docx")
    if resume.exists():
        text = extract_resume_text(resume)
        assert "SUJAL KUMAR" in text
        assert "FastAPI" in text

