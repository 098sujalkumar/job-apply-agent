from __future__ import annotations

import httpx

from .base import JobPosting, looks_remote, strip_html


async def fetch_lever_board(client: httpx.AsyncClient, company_slug: str) -> list[JobPosting]:
    """Fetch public jobs from Lever Postings API."""
    url = f"https://api.lever.co/v0/postings/{company_slug}?mode=json"
    resp = await client.get(url)
    if resp.status_code != 200:
        return []
    items = resp.json()
    if not isinstance(items, list):
        return []

    results: list[JobPosting] = []
    company_name = company_slug.replace("-", " ").title()

    for item in items:
        job_id = str(item.get("id", "")).strip()
        title = str(item.get("text", "")).strip()
        hosted_url = str(item.get("hostedUrl", "")).strip()
        apply_url = str(item.get("applyUrl") or hosted_url).strip()
        if not job_id or not title or not hosted_url:
            continue
        categories = item.get("categories") or {}
        location = str(categories.get("location", "")).strip()
        dept = str(categories.get("team") or categories.get("department") or "").strip()
        workplace = str(item.get("workplaceType", "")).lower()

        desc_parts = [strip_html(item.get("description", ""))]
        for lst in item.get("lists") or []:
            if isinstance(lst, dict):
                desc_parts.append(str(lst.get("text", "")))
                desc_parts.append(strip_html(lst.get("content", "")))
        desc_parts.append(strip_html(item.get("additional", "")))
        description = " ".join(p for p in desc_parts if p)[:8000]

        results.append(
            JobPosting(
                external_id=f"{company_slug}:{job_id}",
                source="lever",
                company=company_name,
                title=title,
                location=location,
                remote=(workplace == "remote") or looks_remote(location, title),
                url=hosted_url,
                apply_url=apply_url,
                description=description,
                department=dept,
                posted_at=str(item.get("createdAt", "")),
            )
        )
    return results
