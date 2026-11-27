from __future__ import annotations

import httpx

from .base import JobPosting, looks_remote, strip_html


async def fetch_greenhouse_board(client: httpx.AsyncClient, board_token: str) -> list[JobPosting]:
    """Fetch public jobs from Greenhouse Job Board API."""
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    payload = resp.json()
    jobs_raw = payload.get("jobs", []) if isinstance(payload, dict) else []
    results: list[JobPosting] = []
    company_name = board_token.replace("-", " ").title()

    for item in jobs_raw:
        job_id = str(item.get("id", "")).strip()
        title = str(item.get("title", "")).strip()
        abs_url = str(item.get("absolute_url", "")).strip()
        if not job_id or not title or not abs_url:
            continue
        loc_obj = item.get("location") or {}
        location = str(loc_obj.get("name", "")).strip()
        departments = item.get("departments") or []
        dept = ", ".join(str(d.get("name", "")) for d in departments if isinstance(d, dict) and d.get("name"))
        desc = strip_html(item.get("content", ""))
        posted_at = str(item.get("updated_at") or item.get("first_published") or "")

        results.append(
            JobPosting(
                external_id=f"{board_token}:{job_id}",
                source="greenhouse",
                company=company_name,
                title=title,
                location=location,
                remote=looks_remote(location, title),
                url=abs_url,
                apply_url=abs_url,
                description=desc[:8000],
                department=dept,
                posted_at=posted_at,
            )
        )
    return results
