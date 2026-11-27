from __future__ import annotations

import httpx

from .base import JobPosting, strip_html


async def fetch_himalayas(client: httpx.AsyncClient, limit: int = 100) -> list[JobPosting]:
    """Fetch remote jobs from Himalayas public API."""
    results: list[JobPosting] = []
    seen: set[str] = set()

    for offset in (0, 50):
        resp = await client.get(
            "https://himalayas.app/jobs/api",
            params={"limit": min(limit, 50), "offset": offset},
        )
        if resp.status_code != 200:
            break
        payload = resp.json()
        jobs_raw = payload.get("jobs", []) if isinstance(payload, dict) else []
        if not jobs_raw:
            break

        for item in jobs_raw:
            guid = str(item.get("guid") or item.get("applicationLink") or "").strip()
            title = str(item.get("title", "")).strip()
            company = str(item.get("companyName", "")).strip() or "Unknown"
            apply_url = str(item.get("applicationLink") or guid).strip()
            if not guid or not title or not apply_url or guid in seen:
                continue
            seen.add(guid)

            loc_restrictions = item.get("locationRestrictions") or []
            if isinstance(loc_restrictions, list) and loc_restrictions:
                location = "Remote (" + ", ".join(str(x) for x in loc_restrictions[:4]) + ")"
            else:
                location = "Remote (Worldwide)"

            cats = item.get("categories") or []
            dept = ", ".join(str(c) for c in cats[:4]) if isinstance(cats, list) else ""
            desc = strip_html(item.get("description") or item.get("excerpt") or "")
            min_sal = item.get("minSalary")
            max_sal = item.get("maxSalary")
            curr = item.get("currency") or "USD"
            salary = f"{curr} {min_sal}-{max_sal}" if min_sal and max_sal else ""

            results.append(
                JobPosting(
                    external_id=guid,
                    source="himalayas",
                    company=company,
                    title=title,
                    location=location,
                    remote=True,
                    url=apply_url,
                    apply_url=apply_url,
                    description=desc[:8000],
                    department=dept,
                    salary=salary,
                    posted_at=str(item.get("pubDate", "")),
                )
            )
    return results
