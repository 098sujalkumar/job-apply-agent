from __future__ import annotations

import httpx

from .base import JobPosting, strip_html


async def fetch_jobicy(client: httpx.AsyncClient, industries: list[str] | None = None) -> list[JobPosting]:
    """Fetch remote tech jobs from Jobicy public v2 API."""
    inds = industries or ["dev", "data-science", "engineering"]
    results: list[JobPosting] = []
    seen: set[str] = set()

    for ind in inds:
        resp = await client.get(
            "https://jobicy.com/api/v2/remote-jobs",
            params={"count": 50, "industry": ind},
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
            title = str(item.get("jobTitle", "")).strip()
            company = str(item.get("companyName", "")).strip() or "Unknown"
            url = str(item.get("url", "")).strip()
            if not title or not url:
                continue
            geo = str(item.get("jobGeo", "")).strip()
            location = f"Remote ({geo})" if geo else "Remote (Worldwide)"
            desc = strip_html(item.get("jobDescription") or item.get("jobExcerpt") or "")
            sal_min = item.get("annualSalaryMin")
            sal_max = item.get("annualSalaryMax")
            curr = item.get("salaryCurrency") or "USD"
            salary = f"{curr} {sal_min}-{sal_max}" if sal_min and sal_max else ""

            results.append(
                JobPosting(
                    external_id=job_id,
                    source="jobicy",
                    company=company,
                    title=title,
                    location=location,
                    remote=True,
                    url=url,
                    apply_url=url,
                    description=desc[:8000],
                    department=ind,
                    salary=salary,
                    posted_at=str(item.get("pubDate", "")),
                )
            )
    return results
