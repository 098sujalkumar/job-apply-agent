from __future__ import annotations

import httpx

from .base import JobPosting, strip_html


async def fetch_arbeitnow(client: httpx.AsyncClient, pages: int = 2) -> list[JobPosting]:
    """Fetch remote jobs from Arbeitnow public job board API."""
    results: list[JobPosting] = []
    seen: set[str] = set()

    for page in range(1, pages + 1):
        resp = await client.get("https://www.arbeitnow.com/api/job-board-api", params={"page": page})
        if resp.status_code != 200:
            break
        payload = resp.json()
        items = payload.get("data", []) if isinstance(payload, dict) else []
        if not items:
            break

        for item in items:
            if not item.get("remote"):
                continue
            slug = str(item.get("slug", "")).strip()
            if not slug or slug in seen:
                continue
            seen.add(slug)
            title = str(item.get("title", "")).strip()
            company = str(item.get("company_name", "")).strip() or "Unknown"
            url = str(item.get("url", "")).strip()
            if not title or not url:
                continue
            loc = str(item.get("location", "")).strip()
            location = f"Remote ({loc})" if loc else "Remote"
            tags = item.get("tags") or []
            dept = ", ".join(str(t) for t in tags[:4]) if isinstance(tags, list) else ""
            desc = strip_html(item.get("description", ""))

            results.append(
                JobPosting(
                    external_id=slug,
                    source="arbeitnow",
                    company=company,
                    title=title,
                    location=location,
                    remote=True,
                    url=url,
                    apply_url=url,
                    description=desc[:8000],
                    department=dept,
                    posted_at=str(item.get("created_at", "")),
                )
            )
    return results
