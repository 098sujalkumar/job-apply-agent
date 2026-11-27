from __future__ import annotations

import httpx

from .base import JobPosting, strip_html


async def fetch_remoteok(client: httpx.AsyncClient) -> list[JobPosting]:
    """Fetch public remote tech jobs from RemoteOK JSON API."""
    resp = await client.get("https://remoteok.com/api", headers={"Accept": "application/json"})
    if resp.status_code != 200:
        return []
    items = resp.json()
    if not isinstance(items, list):
        return []

    results: list[JobPosting] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("position"):
            continue
        job_id = str(item.get("id") or item.get("slug") or "").strip()
        title = str(item.get("position", "")).strip()
        company = str(item.get("company", "")).strip() or "Unknown"
        url = str(item.get("url") or "").strip()
        apply_url = str(item.get("apply_url") or url).strip()
        if not job_id or not title or not url:
            continue
        location = str(item.get("location", "")).strip() or "Remote"
        tags = item.get("tags") or []
        dept = ", ".join(str(t) for t in tags[:5]) if isinstance(tags, list) else ""
        desc = strip_html(item.get("description", ""))
        sal_min = item.get("salary_min")
        sal_max = item.get("salary_max")
        salary = f"${sal_min}-${sal_max}" if sal_min and sal_max else ""

        results.append(
            JobPosting(
                external_id=job_id,
                source="remoteok",
                company=company,
                title=title,
                location=location,
                remote=True,
                url=url,
                apply_url=apply_url,
                description=desc[:8000],
                department=dept,
                salary=salary,
                posted_at=str(item.get("date", "")),
            )
        )
    return results
