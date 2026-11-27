from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from .config import AppConfig
from .db import JobDatabase
from .pipeline import run_daily_pipeline

logger = logging.getLogger(__name__)


def seconds_until_next_run(schedule_hhmm: str, now: datetime | None = None) -> float:
    """Compute seconds until the next local HH:MM occurrence."""
    current = now or datetime.now()
    hour_s, min_s = schedule_hhmm.strip().split(":")
    target = current.replace(hour=int(hour_s), minute=int(min_s), second=0, microsecond=0)
    if target <= current:
        target += timedelta(days=1)
    return (target - current).total_seconds()


async def run_daily_scheduler(cfg: AppConfig, db: JobDatabase, run_immediately: bool = False) -> None:
    """Background daemon loop that runs discovery + matching every day at HH:MM."""
    schedule_time = cfg.profile.automation.daily_schedule_time
    csv_out = cfg.resolve_path("data/applications.csv")

    if run_immediately:
        logger.info("Running initial daily discovery & matching immediately...")
        summary = await run_daily_pipeline(cfg, db, auto_open_browser=False)
        db.export_csv(csv_out)
        logger.info(
            "Initial run done: %d new jobs discovered, %d matched & queued. CSV exported to %s",
            summary.discovered_new,
            summary.queued,
            csv_out,
        )

    while True:
        wait_secs = seconds_until_next_run(schedule_time)
        next_at = datetime.now() + timedelta(seconds=wait_secs)
        logger.info("Next daily run scheduled at %s (in %.0f seconds)", next_at.strftime("%Y-%m-%d %H:%M"), wait_secs)
        await asyncio.sleep(wait_secs)
        try:
            summary = await run_daily_pipeline(cfg, db, auto_open_browser=False)
            db.export_csv(csv_out)
            logger.info(
                "Scheduled run finished: %d new discovered, %d queued. Run `job-agent apply` or open the dashboard to review.",
                summary.discovered_new,
                summary.queued,
            )
        except Exception as exc:
            logger.exception("Scheduled run failed: %s", exc)
