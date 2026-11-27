from __future__ import annotations

import httpx

from .base import JobPosting, looks_remote, strip_html


async def fetch_ashby_board(client: httpx.AsyncClient, board_name: str) -> list[JobPosting]:
    """Fetch public jobs from Ashby Posting API."""
    url = f"https://api.ashbyhq.com/posting-api/job-board/{board_name}?includeCompensation=true"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    payload = resp.json()
    jobs_raw = payload.get("jobs", []) if isinstance(payload, dict) else []
    results: list[JobPosting] = []
    company_name = board_name.replace("-", " ").title()

    for item in jobs_raw:
        if item.get("isListed") is False:
            continue
        job_id = str(item.get("id", "")).strip()
        title = str(item.get("title", "")).strip()
        job_url = str(item.get("jobUrl", "")).strip()
        apply_url = str(item.get("applyUrl") or job_url).strip()
        if not job_id or not title or not job_url:
            continue
        location = str(item.get("location", "")).strip()
        is_remote = bool(item.get("isRemote")) or looks_remote(location, title)
        dept = str(item.get("department") or item.get("team") or "").strip()
        desc = strip_html(item.get("descriptionHtml") or item.get("descriptionPlain") or "")
        comp = item.get("compensation") or {}
        salary = str(comp.get("compensationTierSummary", "")).strip() if isinstance(comp, dict) else ""

        results.append(
            JobPosting(
                external_id=f"{board_name}:{job_id}",
                source="ashby",
                company=company_name,
                title=title,
                location=location,
                remote=is_remote,
                url=job_url,
                apply_url=apply_url,
                description=desc[:8000],
                department=dept,
                salary=salary,
                posted_at=str(item.get("publishedAt", "")),
            )
        )
    return results
