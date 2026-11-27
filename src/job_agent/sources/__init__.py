from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

import httpx

from ..config import SourcesConfig
from .arbeitnow import fetch_arbeitnow
from .ashby import fetch_ashby_board
from .base import JobPosting
from .greenhouse import fetch_greenhouse_board
from .himalayas import fetch_himalayas
from .jobicy import fetch_jobicy
from .lever import fetch_lever_board
from .remoteok import fetch_remoteok
from .remotive import fetch_remotive

logger = logging.getLogger(__name__)


async def discover_all_jobs(sources: SourcesConfig, max_concurrency: int = 10) -> list[JobPosting]:
    """Concurrently discover jobs across all enabled public ATS & remote boards."""
    semaphore = asyncio.Semaphore(max_concurrency)
    headers = {
        "User-Agent": "job-apply-agent/0.1 (personal job search assistant)",
    }

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
        async def _guarded(label: str, coro_fn: Callable[[], Awaitable[list[JobPosting]]]) -> list[JobPosting]:
            async with semaphore:
                try:
                    items = await coro_fn()
                    logger.info("Source %s returned %d jobs", label, len(items))
                    return items
                except Exception as exc:
                    logger.warning("Source %s failed: %s", label, exc)
                    return []

        tasks: list[Awaitable[list[JobPosting]]] = []
        for token in sources.greenhouse_boards:
            tasks.append(_guarded(f"greenhouse:{token}", lambda t=token: fetch_greenhouse_board(client, t)))
        for slug in sources.lever_boards:
            tasks.append(_guarded(f"lever:{slug}", lambda s=slug: fetch_lever_board(client, s)))
        for board in sources.ashby_boards:
            tasks.append(_guarded(f"ashby:{board}", lambda b=board: fetch_ashby_board(client, b)))
        if sources.enable_remoteok:
            tasks.append(_guarded("remoteok", lambda: fetch_remoteok(client)))
        if sources.enable_remotive:
            tasks.append(_guarded("remotive", lambda: fetch_remotive(client, sources.remotive_categories)))
        if sources.enable_himalayas:
            tasks.append(_guarded("himalayas", lambda: fetch_himalayas(client)))
        if sources.enable_jobicy:
            tasks.append(_guarded("jobicy", lambda: fetch_jobicy(client)))
        if sources.enable_arbeitnow:
            tasks.append(_guarded("arbeitnow", lambda: fetch_arbeitnow(client)))

        batches = await asyncio.gather(*tasks)

    all_jobs: list[JobPosting] = []
    for batch in batches:
        all_jobs.extend(batch)
    return all_jobs
