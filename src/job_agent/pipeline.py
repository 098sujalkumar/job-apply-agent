from __future__ import annotations

import logging
from dataclasses import dataclass

from .applier import PlaywrightApplier
from .config import AppConfig
from .db import JobDatabase
from .matcher import JobMatcher
from .notifier import EmailNotifier
from .sources import discover_all_jobs

logger = logging.getLogger(__name__)


@dataclass
class PipelineSummary:
    discovered_total: int = 0
    discovered_new: int = 0
    evaluated: int = 0
    queued: int = 0
    rejected_filter: int = 0
    applied: int = 0
    needs_review: int = 0
    skipped: int = 0


async def run_discover(cfg: AppConfig, db: JobDatabase) -> tuple[int, int]:
    postings = await discover_all_jobs(cfg.sources)
    inserted, total = db.upsert_jobs([p.to_dict() for p in postings])
    return inserted, total


async def run_match(
    cfg: AppConfig,
    db: JobDatabase,
    limit: int = 10000,
    use_llm: bool = True,
) -> tuple[int, int, int]:
    """Score & tailor all 'discovered' jobs. Returns (evaluated, queued, rejected_filter)."""
    matcher = JobMatcher(cfg)
    pending = db.list_jobs(status="discovered", limit=limit)
    min_score = cfg.profile.preferences.min_match_score

    evaluated = 0
    queued = 0
    rejected = 0

    for job in pending:
        res = await matcher.evaluate_and_tailor(job, use_llm=use_llm)
        evaluated += 1
        if not res.passed_filter:
            db.update_match(job["id"], score=0.0, reason=res.reason, status="rejected_filter")
            rejected += 1
            continue

        new_status = "queued" if res.score >= min_score else "skipped"
        db.update_match(
            job["id"],
            score=res.score,
            reason=res.reason,
            status=new_status,
            cover_letter=res.cover_letter,
            tailored_answers=res.tailored_answers,
        )
        if new_status == "queued":
            queued += 1

    return evaluated, queued, rejected


async def run_apply(
    cfg: AppConfig,
    db: JobDatabase,
    max_jobs: int | None = None,
    interactive: bool = True,
    job_ids: list[int] | None = None,
) -> tuple[int, int, int]:
    """Run Playwright auto-fill for queued jobs (daily_apply_limit <= 0 means unlimited)."""
    daily_limit = cfg.profile.automation.daily_apply_limit
    applied_today = db.count_applied_today()
    if daily_limit <= 0:
        batch_limit = max_jobs if max_jobs is not None else 10000
    else:
        remaining = max(daily_limit - applied_today, 0)
        batch_limit = min(remaining, max_jobs) if max_jobs is not None else remaining

    if job_ids:
        jobs = [j for jid in job_ids if (j := db.get_job(jid)) is not None]
    else:
        if batch_limit <= 0:
            logger.info("Daily apply limit (%d) reached for today.", daily_limit)
            return 0, 0, 0
        jobs = db.list_jobs(status="queued", limit=batch_limit)

    matcher = JobMatcher(cfg)
    applier = PlaywrightApplier(cfg, matcher)
    outcomes = await applier.apply_batch(jobs, interactive=interactive)

    applied = 0
    needs_review = 0
    skipped = 0
    applied_jobs = []
    jobs_by_id = {int(j["id"]): j for j in jobs}
    for job_id, outcome in outcomes:
        if outcome.status == "stop":
            break
        db.update_status(job_id, outcome.status, notes=outcome.notes)
        if outcome.status == "applied":
            applied += 1
            if job_id in jobs_by_id:
                applied_jobs.append(jobs_by_id[job_id])
        elif outcome.status == "needs_review":
            needs_review += 1
        elif outcome.status == "skipped":
            skipped += 1

    if applied_jobs:
        EmailNotifier().notify_applied(applied_jobs)

    return applied, needs_review, skipped


async def run_daily_pipeline(
    cfg: AppConfig,
    db: JobDatabase,
    auto_open_browser: bool = False,
    use_llm: bool = True,
) -> PipelineSummary:
    """Full daily run: discover -> match & tailor -> optionally launch browser review queue."""
    run_id = db.start_run("daily")
    summary = PipelineSummary()
    try:
        new_cnt, total_cnt = await run_discover(cfg, db)
        summary.discovered_new = new_cnt
        summary.discovered_total = total_cnt

        evaluated, queued, rejected = await run_match(cfg, db, use_llm=use_llm)
        summary.evaluated = evaluated
        summary.queued = queued
        summary.rejected_filter = rejected

        if auto_open_browser and queued > 0:
            applied, needs_review, skipped = await run_apply(cfg, db, interactive=True)
            summary.applied = applied
            summary.needs_review = needs_review
            summary.skipped = skipped

        db.finish_run(
            run_id,
            discovered=summary.discovered_new,
            matched=summary.queued,
            applied=summary.applied,
            needs_review=summary.needs_review,
        )
        if summary.queued > 0:
            EmailNotifier().notify_daily_summary(summary.discovered_new, summary.queued)
        return summary
    except Exception as exc:
        db.finish_run(run_id, error_message=str(exc))
        raise
