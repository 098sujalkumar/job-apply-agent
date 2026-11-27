from __future__ import annotations

import argparse
import asyncio
import logging
import shutil
from pathlib import Path

from .config import load_config
from .dashboard import run_dashboard
from .db import JobDatabase
from .notifier import EmailNotifier
from .pipeline import run_apply, run_daily_pipeline, run_discover, run_match
from .scheduler import run_daily_scheduler


def cmd_init(root: Path) -> None:
    profile_dst = root / "config/profile.yaml"
    profile_src = root / "config/profile.example.yaml"
    env_dst = root / ".env"
    env_src = root / ".env.example"
    (root / "data").mkdir(parents=True, exist_ok=True)

    if not profile_dst.exists() and profile_src.exists():
        shutil.copyfile(profile_src, profile_dst)
        print(f"Created {profile_dst} — edit it with your resume path, links, and preferences.")
    else:
        print(f"Profile already exists at {profile_dst}")

    if not env_dst.exists() and env_src.exists():
        shutil.copyfile(env_src, env_dst)
        print(f"Created {env_dst} — add GEMINI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY if desired.")
    else:
        print(f".env already exists at {env_dst}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="job-agent",
        description="Automated tech job discovery, AI tailoring, and human-in-the-loop Playwright form auto-filler.",
    )
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Project root directory")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Copy profile.example.yaml -> config/profile.yaml and .env.example -> .env")
    sub.add_parser("discover", help="Fetch latest jobs from configured Greenhouse, Lever, Ashby, RemoteOK & Remotive boards")

    p_match = sub.add_parser("match", help="Score discovered jobs and generate tailored cover letters")
    p_match.add_argument("--limit", type=int, default=10000, help="Max discovered jobs to evaluate")
    p_match.add_argument("--rematch", action="store_true", help="Re-evaluate all unapplied jobs with updated filters")
    p_match.add_argument("--no-llm", action="store_true", help="Use local heuristic scoring & templates only")

    p_apply = sub.add_parser("apply", help="Open Chromium and auto-fill queued applications with review pause")
    p_apply.add_argument("--max", type=int, default=None, help="Max applications to process in this session")
    p_apply.add_argument("--ids", type=int, nargs="*", default=None, help="Specific job IDs to apply to")

    p_daily = sub.add_parser("run-daily", help="Run discover -> match & tailor (-> optionally apply)")
    p_daily.add_argument("--apply", action="store_true", help="Also open Chromium review queue right after matching")
    p_daily.add_argument("--no-llm", action="store_true", help="Disable LLM calls for this run")
    p_daily.add_argument("--csv", type=Path, default=Path("data/applications.csv"), help="Export tracker CSV after run")

    sub.add_parser("dashboard", help="Launch local FastAPI web dashboard")

    p_csv = sub.add_parser("export-csv", help="Export jobs tracker to CSV")
    p_csv.add_argument("--out", type=Path, default=Path("data/applications.csv"))
    p_csv.add_argument("--status", type=str, default=None)

    p_sched = sub.add_parser("schedule", help="Run built-in daily scheduler daemon")
    p_sched.add_argument("--now", action="store_true", help="Also execute one run immediately on startup")

    sub.add_parser("stats", help="Print database summary counts")
    sub.add_parser("test-email", help="Send a test email notification using SMTP settings in .env")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    root = args.root.resolve()
    if args.command == "init":
        cmd_init(root)
        return 0

    cfg = load_config(root)
    db = JobDatabase(cfg.db_path)

    if args.command == "discover":
        inserted, total = asyncio.run(run_discover(cfg, db))
        print(f"Discovered {total} postings ({inserted} new added to {cfg.db_path}).")
        return 0

    if args.command == "match":
        if args.rematch:
            reset_cnt = db.reset_unapplied_to_discovered()
            print(f"Reset {reset_cnt} unapplied jobs for re-matching...")
        evaluated, queued, rejected = asyncio.run(
            run_match(cfg, db, limit=args.limit, use_llm=not args.no_llm)
        )
        csv_path = cfg.resolve_path("data/applications.csv")
        db.export_csv(csv_path)
        print(f"Evaluated {evaluated} jobs -> {queued} queued for application, {rejected} filtered out. CSV: {csv_path}")
        return 0

    if args.command == "apply":
        applied, review, skipped = asyncio.run(
            run_apply(cfg, db, max_jobs=args.max, interactive=True, job_ids=args.ids)
        )
        print(f"Session finished: {applied} applied, {review} needs_review, {skipped} skipped.")
        return 0

    if args.command == "run-daily":
        summary = asyncio.run(
            run_daily_pipeline(cfg, db, auto_open_browser=args.apply, use_llm=not args.no_llm)
        )
        csv_path = cfg.resolve_path(args.csv)
        db.export_csv(csv_path)
        print(
            f"Daily run complete: {summary.discovered_new} new / {summary.discovered_total} fetched | "
            f"{summary.queued} queued | {summary.applied} applied | CSV: {csv_path}"
        )
        return 0

    if args.command == "dashboard":
        print(f"Starting dashboard at http://{cfg.profile.automation.dashboard_host}:{cfg.profile.automation.dashboard_port}")
        run_dashboard(cfg)
        return 0

    if args.command == "export-csv":
        out = db.export_csv(cfg.resolve_path(args.out), status=args.status)
        print(f"Exported CSV to {out}")
        return 0

    if args.command == "schedule":
        asyncio.run(run_daily_scheduler(cfg, db, run_immediately=args.now))
        return 0

    if args.command == "stats":
        st = db.stats()
        print(f"Total tracked: {st['total']} | Applied today: {st['applied_today']} | Avg match score: {st['avg_match_score']}")
        for status, cnt in sorted(st["by_status"].items()):
            print(f"  {status:16s}: {cnt}")
        return 0

    if args.command == "test-email":
        ok, msg = EmailNotifier().send_email(
            "[Job Agent] Test Notification",
            "Your Job Apply Agent email notifications are working!",
            "<h3>Job Apply Agent</h3><p>Your email notifications are connected and working!</p>",
        )
        print(msg)
        return 0 if ok else 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
