from __future__ import annotations

import csv
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

VALID_STATUSES = {
    "discovered",
    "queued",
    "in_progress",
    "needs_review",
    "applied",
    "skipped",
    "rejected_filter",
    "failed",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class JobDatabase:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    external_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    company TEXT NOT NULL,
                    title TEXT NOT NULL,
                    location TEXT DEFAULT '',
                    remote INTEGER DEFAULT 0,
                    url TEXT NOT NULL,
                    apply_url TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    department TEXT DEFAULT '',
                    salary TEXT DEFAULT '',
                    posted_at TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'discovered',
                    match_score REAL,
                    match_reason TEXT DEFAULT '',
                    tailored_cover_letter TEXT DEFAULT '',
                    tailored_answers_json TEXT DEFAULT '{}',
                    notes TEXT DEFAULT '',
                    discovered_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    applied_at TEXT,
                    UNIQUE(source, external_id)
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
                CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(match_score DESC);
                CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company);

                CREATE TABLE IF NOT EXISTS run_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_type TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    discovered_count INTEGER DEFAULT 0,
                    matched_count INTEGER DEFAULT 0,
                    applied_count INTEGER DEFAULT 0,
                    needs_review_count INTEGER DEFAULT 0,
                    error_message TEXT DEFAULT ''
                );
                """
            )

    def upsert_jobs(self, postings: list[dict[str, Any]]) -> tuple[int, int]:
        """Insert new jobs; update metadata if already seen. Returns (inserted, total)."""
        now = utc_now_iso()
        inserted = 0
        with self.connect() as conn:
            for item in postings:
                cur = conn.execute(
                    "SELECT id FROM jobs WHERE source = ? AND external_id = ?",
                    (item["source"], item["external_id"]),
                )
                row = cur.fetchone()
                if row is None:
                    conn.execute(
                        """
                        INSERT INTO jobs (
                            external_id, source, company, title, location, remote,
                            url, apply_url, description, department, salary, posted_at,
                            status, discovered_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'discovered', ?, ?)
                        """,
                        (
                            item["external_id"],
                            item["source"],
                            item["company"],
                            item["title"],
                            item.get("location", ""),
                            1 if item.get("remote") else 0,
                            item["url"],
                            item.get("apply_url") or item["url"],
                            item.get("description", ""),
                            item.get("department", ""),
                            item.get("salary", ""),
                            item.get("posted_at", ""),
                            now,
                            now,
                        ),
                    )
                    inserted += 1
                else:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET title = ?, location = ?, url = ?, apply_url = ?,
                            description = CASE WHEN length(?) > length(description) THEN ? ELSE description END,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            item["title"],
                            item.get("location", ""),
                            item["url"],
                            item.get("apply_url") or item["url"],
                            item.get("description", ""),
                            item.get("description", ""),
                            now,
                            row["id"],
                        ),
                    )
        return inserted, len(postings)

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_jobs(
        self,
        status: str | None = None,
        min_score: float | None = None,
        search: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if min_score is not None:
            clauses.append("match_score >= ?")
            params.append(min_score)
        if search:
            clauses.append("(lower(title) LIKE ? OR lower(company) LIKE ? OR lower(location) LIKE ?)")
            term = f"%{search.lower()}%"
            params.extend([term, term, term])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM jobs
            {where}
            ORDER BY COALESCE(match_score, -1) DESC, id DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])
        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def update_match(
        self,
        job_id: int,
        score: float,
        reason: str,
        status: str,
        cover_letter: str = "",
        tailored_answers: dict[str, str] | None = None,
    ) -> None:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET match_score = ?,
                    match_reason = ?,
                    status = ?,
                    tailored_cover_letter = CASE WHEN ? != '' THEN ? ELSE tailored_cover_letter END,
                    tailored_answers_json = CASE WHEN ? != '{}' THEN ? ELSE tailored_answers_json END,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    score,
                    reason,
                    status,
                    cover_letter,
                    cover_letter,
                    json.dumps(tailored_answers or {}),
                    json.dumps(tailored_answers or {}),
                    now,
                    job_id,
                ),
            )

    def update_status(self, job_id: int, status: str, notes: str | None = None) -> None:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        now = utc_now_iso()
        applied_at = now if status == "applied" else None
        with self.connect() as conn:
            if notes is not None:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        notes = ?,
                        applied_at = COALESCE(?, applied_at),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (status, notes, applied_at, now, job_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        applied_at = COALESCE(?, applied_at),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (status, applied_at, now, job_id),
                )

    def reset_unapplied_to_discovered(self) -> int:
        """Reset queued/skipped/rejected_filter jobs back to discovered for re-matching."""
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = 'discovered',
                    match_score = NULL,
                    match_reason = '',
                    updated_at = ?
                WHERE status IN ('queued', 'skipped', 'rejected_filter')
                """,
                (now,),
            )
            return cur.rowcount

    def count_applied_today(self) -> int:
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM jobs WHERE status = 'applied' AND applied_at LIKE ?",
                (f"{today_prefix}%",),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status").fetchall()
            total = conn.execute("SELECT COUNT(*) AS cnt FROM jobs").fetchone()["cnt"]
            avg_row = conn.execute(
                "SELECT AVG(match_score) AS avg_score FROM jobs WHERE match_score IS NOT NULL"
            ).fetchone()
            recent_runs = conn.execute(
                "SELECT * FROM run_logs ORDER BY id DESC LIMIT 10"
            ).fetchall()

        by_status = {r["status"]: r["cnt"] for r in rows}
        return {
            "total": total,
            "applied_today": self.count_applied_today(),
            "avg_match_score": round(avg_row["avg_score"], 1) if avg_row and avg_row["avg_score"] is not None else 0.0,
            "by_status": by_status,
            "recent_runs": [dict(r) for r in recent_runs],
        }

    def start_run(self, run_type: str) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO run_logs (run_type, started_at) VALUES (?, ?)",
                (run_type, utc_now_iso()),
            )
            return int(cur.lastrowid)

    def finish_run(
        self,
        run_id: int,
        discovered: int = 0,
        matched: int = 0,
        applied: int = 0,
        needs_review: int = 0,
        error_message: str = "",
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE run_logs
                SET finished_at = ?,
                    discovered_count = ?,
                    matched_count = ?,
                    applied_count = ?,
                    needs_review_count = ?,
                    error_message = ?
                WHERE id = ?
                """,
                (utc_now_iso(), discovered, matched, applied, needs_review, error_message, run_id),
            )

    def export_csv(self, output_path: Path, status: str | None = None) -> Path:
        jobs = self.list_jobs(status=status, limit=10000)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "id",
            "status",
            "match_score",
            "company",
            "title",
            "location",
            "source",
            "apply_url",
            "match_reason",
            "notes",
            "discovered_at",
            "applied_at",
        ]
        with output_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for j in jobs:
                writer.writerow({k: j.get(k, "") for k in fieldnames})
        return output_path

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["tailored_answers"] = json.loads(d.get("tailored_answers_json") or "{}")
        except json.JSONDecodeError:
            d["tailored_answers"] = {}
        d["remote"] = bool(d.get("remote"))
        return d
