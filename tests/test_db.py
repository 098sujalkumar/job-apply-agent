from pathlib import Path

from job_agent.db import JobDatabase


def test_upsert_dedupe_and_csv_export(tmp_path: Path):
    db = JobDatabase(tmp_path / "jobs.db")
    postings = [
        {
            "external_id": "stripe:101",
            "source": "greenhouse",
            "company": "Stripe",
            "title": "Software Engineer",
            "location": "Remote",
            "remote": True,
            "url": "https://boards.greenhouse.io/stripe/jobs/101",
            "apply_url": "https://boards.greenhouse.io/stripe/jobs/101",
            "description": "Build Python and TypeScript services.",
        },
        {
            "external_id": "openai:202",
            "source": "ashby",
            "company": "OpenAI",
            "title": "Backend Engineer",
            "location": "Bengaluru, India",
            "remote": False,
            "url": "https://jobs.ashbyhq.com/openai/202",
            "apply_url": "https://jobs.ashbyhq.com/openai/202/application",
            "description": "FastAPI, distributed systems.",
        },
    ]

    inserted, total = db.upsert_jobs(postings)
    assert inserted == 2
    assert total == 2

    # Second upsert should dedupe
    inserted2, total2 = db.upsert_jobs(postings)
    assert inserted2 == 0
    assert total2 == 2

    jobs = db.list_jobs(status="discovered")
    assert len(jobs) == 2

    first_id = jobs[0]["id"]
    db.update_match(
        first_id,
        score=88.5,
        reason="Strong skill fit",
        status="queued",
        cover_letter="Dear Team...",
        tailored_answers={"why_interested": "Great mission"},
    )
    db.update_status(first_id, "applied", notes="Submitted via Playwright")

    stats = db.stats()
    assert stats["total"] == 2
    assert stats["applied_today"] == 1
    assert stats["by_status"]["applied"] == 1

    csv_path = db.export_csv(tmp_path / "out.csv")
    content = csv_path.read_text(encoding="utf-8")
    assert "Stripe" in content
    assert "applied" in content
