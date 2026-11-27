from pathlib import Path

from fastapi.testclient import TestClient

from job_agent.applier import detect_ats, infer_field_value
from job_agent.config import AppConfig, CandidateInfo, ProfileConfig, SourcesConfig
from job_agent.dashboard import create_app
from job_agent.db import JobDatabase


def _cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        root_dir=tmp_path,
        profile_path=tmp_path / "profile.yaml",
        sources_path=tmp_path / "sources.yaml",
        db_path=tmp_path / "jobs.db",
        profile=ProfileConfig(
            candidate=CandidateInfo(
                first_name="Sujal",
                last_name="Kumar",
                email="sujal@example.com",
                phone="+91-9999999999",
                linkedin_url="https://linkedin.com/in/sujal",
                github_url="https://github.com/sujal",
                location="Bengaluru, India",
            )
        ),
        sources=SourcesConfig(),
        llm_provider="none",
    )


def test_ats_detection_and_field_mapping(tmp_path: Path):
    cfg = _cfg(tmp_path)
    job = {"tailored_cover_letter": "Hello hiring team!"}

    assert detect_ats("https://boards.greenhouse.io/stripe/jobs/1") == "greenhouse"
    assert detect_ats("https://jobs.lever.co/netflix/abc") == "lever"
    assert detect_ats("https://jobs.ashbyhq.com/openai/xyz") == "ashby"

    assert infer_field_value("First Name*", cfg, job) == "Sujal"
    assert infer_field_value("Last Name", cfg, job) == "Kumar"
    assert infer_field_value("Email Address", cfg, job) == "sujal@example.com"
    assert infer_field_value("LinkedIn Profile", cfg, job) == "https://linkedin.com/in/sujal"
    assert infer_field_value("GitHub URL", cfg, job) == "https://github.com/sujal"
    assert infer_field_value("Cover Letter", cfg, job) == "Hello hiring team!"


def test_dashboard_endpoints(tmp_path: Path):
    cfg = _cfg(tmp_path)
    db = JobDatabase(cfg.db_path)
    db.upsert_jobs(
        [
            {
                "external_id": "stripe:1",
                "source": "greenhouse",
                "company": "Stripe",
                "title": "Software Engineer",
                "location": "Remote",
                "remote": True,
                "url": "https://boards.greenhouse.io/stripe/jobs/1",
                "apply_url": "https://boards.greenhouse.io/stripe/jobs/1",
                "description": "Python",
            }
        ]
    )

    client = TestClient(create_app(cfg))
    assert client.get("/").status_code == 200
    stats = client.get("/api/stats").json()
    assert stats["total"] == 1

    jobs = client.get("/api/jobs?status=all").json()
    assert len(jobs) == 1
    jid = jobs[0]["id"]

    resp = client.post(f"/api/jobs/{jid}/status", json={"status": "applied"})
    assert resp.status_code == 200
    assert client.get("/api/stats").json()["by_status"]["applied"] == 1

    csv_resp = client.get("/api/export.csv")
    assert csv_resp.status_code == 200
    assert "Stripe" in csv_resp.text

    email_resp = client.post("/api/test-email")
    assert email_resp.status_code == 200
    assert "ok" in email_resp.json()
