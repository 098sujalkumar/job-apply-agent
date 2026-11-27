from __future__ import annotations

import httpx

from .base import JobPosting, strip_html


async def fetch_remotive(client: httpx.AsyncClient, categories: list[str] | None = None) -> list[JobPosting]:
    """Fetch public remote tech jobs from Remotive API."""
    cats = categories or ["software-dev"]
    results: list[JobPosting] = []
    seen: set[str] = set()

    for category in cats:
        resp = await client.get(
            "https://remotive.com/api/remote-jobs",
            params={"category": category, "limit": 100},
        )
        if resp.status_code != 200:
            continue
        payload = resp.json()
        jobs_raw = payload.get("jobs", []) if isinstance(payload, dict) else []
        for item in jobs_raw:
            job_id = str(item.get("id", "")).strip()
            if not job_id or job_id in seen:
                continue
            seen.add(job_id)
            title = str(item.get("title", "")).strip()
            company = str(item.get("company_name", "")).strip() or "Unknown"
            url = str(item.get("url", "")).strip()
            if not title or not url:
                continue
            location = str(item.get("candidate_required_location", "")).strip() or "Remote"
            desc = strip_html(item.get("description", ""))

            results.append(
                JobPosting(
                    external_id=job_id,
                    source="remotive",
                    company=company,
                    title=title,
                    location=location,
                    remote=True,
                    url=url,
                    apply_url=url,
                    description=desc[:8000],
                    department=str(item.get("category", "")),
                    salary=str(item.get("salary", "")),
                    posted_at=str(item.get("publication_date", "")),
                )
            )
    return results
