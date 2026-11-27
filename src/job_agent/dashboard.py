from __future__ import annotations

import asyncio
import csv
import io
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from .applier import PlaywrightApplier
from .config import AppConfig, load_config
from .db import VALID_STATUSES, JobDatabase
from .matcher import JobMatcher
from .notifier import EmailNotifier
from .pipeline import run_daily_pipeline

DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Job Apply Agent — Tracker & Review Queue</title>
  <style>
    :root { --bg:#0f172a; --card:#1e293b; --muted:#94a3b8; --text:#f8fafc; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --bad:#ef4444; --border:#334155; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:var(--bg); color:var(--text); }
    header { display:flex; justify-content:space-between; align-items:center; padding:18px 28px; border-bottom:1px solid var(--border); background:#0b1220; }
    h1 { margin:0; font-size:20px; letter-spacing:.2px; }
    .actions { display:flex; gap:10px; }
    button, .btn { background:var(--accent); color:#082f49; border:none; border-radius:8px; padding:8px 14px; font-weight:600; cursor:pointer; text-decoration:none; font-size:13px; }
    button.secondary, .btn.secondary { background:#334155; color:var(--text); }
    button.small { padding:5px 9px; font-size:12px; }
    button:disabled { opacity:.5; cursor:not-allowed; }
    main { max-width:1280px; margin:0 auto; padding:22px 24px 60px; }
    .stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:14px; margin-bottom:22px; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }
    .card .label { color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.6px; }
    .card .val { font-size:28px; font-weight:700; margin-top:6px; }
    .toolbar { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:16px; }
    .tabs { display:flex; gap:6px; flex-wrap:wrap; }
    .tab { background:#1e293b; color:var(--muted); border:1px solid var(--border); padding:7px 12px; border-radius:8px; cursor:pointer; font-size:13px; }
    .tab.active { background:var(--accent); color:#082f49; border-color:var(--accent); font-weight:600; }
    input[type=search] { margin-left:auto; background:#1e293b; border:1px solid var(--border); color:var(--text); border-radius:8px; padding:8px 12px; width:260px; }
    table { width:100%; border-collapse:collapse; background:var(--card); border-radius:12px; overflow:hidden; border:1px solid var(--border); }
    th, td { padding:12px 14px; text-align:left; border-bottom:1px solid var(--border); vertical-align:top; font-size:13px; }
    th { background:#162032; color:var(--muted); font-weight:600; font-size:12px; text-transform:uppercase; }
    a { color:var(--accent); text-decoration:none; }
    a:hover { text-decoration:underline; }
    .badge { display:inline-block; padding:3px 8px; border-radius:999px; font-size:11px; font-weight:600; text-transform:uppercase; }
    .b-queued { background:#0ea5e933; color:#7dd3fc; }
    .b-applied { background:#22c55e33; color:#86efac; }
    .b-needs_review { background:#f59e0b33; color:#fcd34d; }
    .b-discovered { background:#64748b33; color:#cbd5e1; }
    .b-skipped, .b-rejected_filter, .b-failed { background:#ef444433; color:#fca5a5; }
    .score { font-weight:700; font-size:14px; }
    .muted { color:var(--muted); font-size:12px; }
    details summary { cursor:pointer; color:var(--accent); font-size:12px; margin-top:6px; }
    pre { white-space:pre-wrap; background:#0f172a; padding:10px; border-radius:8px; border:1px solid var(--border); font-size:12px; font-family:inherit; margin:8px 0 0; }
    .row-actions { display:flex; gap:6px; flex-wrap:wrap; }
    #toast { position:fixed; bottom:20px; right:20px; background:#0284c7; color:white; padding:10px 16px; border-radius:8px; display:none; font-size:13px; box-shadow:0 8px 24px rgba(0,0,0,.4); }
  </style>
</head>
<body>
  <header>
    <h1>Job Apply Agent</h1>
    <div class="actions">
      <button id="runBtn" onclick="triggerRun()">Run Discover &amp; Match</button>
      <button class="secondary" onclick="sendTestEmail()">Test Email</button>
      <a class="btn secondary" href="/api/export.csv">Export CSV</a>
    </div>
  </header>
  <main>
    <div style="background:#1e293b;border:1px solid #38bdf8;border-radius:10px;padding:12px 16px;margin-bottom:16px;font-size:13px;color:#e2e8f0">
      <strong>Simple Workflow (No Limit):</strong> Click <strong>Auto-Fill</strong> on any job to launch Chromium and automatically fill your resume &amp; profile fields (or run <code>job-agent apply</code> in Terminal for continuous batches).
      After clicking Submit on the company page, click <strong>Mark Applied</strong> to log it and send an email confirmation to your inbox.
    </div>
    <section class="stats" id="stats"></section>
    <div class="toolbar">
      <div class="tabs" id="tabs"></div>
      <input id="search" type="search" placeholder="Search company, role, location..." oninput="loadJobs()" />
    </div>
    <table>
      <thead>
        <tr>
          <th style="width:70px">Score</th>
          <th>Role &amp; Company</th>
          <th>Location / Source</th>
          <th style="width:120px">Status</th>
          <th style="width:240px">Actions</th>
        </tr>
      </thead>
      <tbody id="tbody"></tbody>
    </table>
  </main>
  <div id="toast"></div>
  <script>
    const STATUSES = ['queued', 'needs_review', 'applied', 'discovered', 'skipped', 'all'];
    let currentStatus = 'queued';

    function toast(msg) {
      const t = document.getElementById('toast');
      t.textContent = msg;
      t.style.display = 'block';
      setTimeout(() => t.style.display = 'none', 3200);
    }

    function renderTabs() {
      document.getElementById('tabs').innerHTML = STATUSES.map(s =>
        `<button class="tab ${s === currentStatus ? 'active' : ''}" onclick="setStatus('${s}')">${s.replace('_', ' ')}</button>`
      ).join('');
    }

    function setStatus(s) {
      currentStatus = s;
      renderTabs();
      loadJobs();
    }

    async function loadStats() {
      const res = await fetch('/api/stats');
      const d = await res.json();
      const bs = d.by_status || {};
      const cards = [
        ['Total Tracked', d.total],
        ['Queued to Apply', bs.queued || 0],
        ['Needs Review', bs.needs_review || 0],
        ['Applied Today', d.applied_today || 0],
        ['Total Applied', bs.applied || 0],
        ['Avg Match Score', d.avg_match_score || 0]
      ];
      document.getElementById('stats').innerHTML = cards.map(([k,v]) =>
        `<div class="card"><div class="label">${k}</div><div class="val">${v}</div></div>`
      ).join('');
    }

    function esc(s) {
      return String(s || '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
    }

    async function loadJobs() {
      const q = encodeURIComponent(document.getElementById('search').value || '');
      const res = await fetch(`/api/jobs?status=${currentStatus}&search=${q}&limit=200`);
      const jobs = await res.json();
      const tbody = document.getElementById('tbody');
      if (!jobs.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="muted" style="text-align:center;padding:28px">No jobs in this view yet. Click "Run Discover &amp; Match" or run <code>job-agent run-daily</code>.</td></tr>';
        return;
      }
      tbody.innerHTML = jobs.map(j => {
        const cl = j.tailored_cover_letter
          ? `<details><summary>Tailored cover letter</summary><pre>${esc(j.tailored_cover_letter)}</pre></details>` : '';
        const reason = j.match_reason ? `<div class="muted" style="margin-top:4px">${esc(j.match_reason)}</div>` : '';
        const notes = j.notes ? `<div class="muted" style="margin-top:4px">Note: ${esc(j.notes)}</div>` : '';
        return `<tr>
          <td><span class="score">${j.match_score !== null && j.match_score !== undefined ? j.match_score : '—'}</span></td>
          <td>
            <a href="${esc(j.apply_url)}" target="_blank" rel="noopener"><strong>${esc(j.title)}</strong></a>
            <div class="muted">${esc(j.company)} ${j.salary ? '· ' + esc(j.salary) : ''}</div>
            ${reason}${notes}${cl}
          </td>
          <td>${esc(j.location || 'Unspecified')}<div class="muted">${esc(j.source)}${j.remote ? ' · remote' : ''}</div></td>
          <td><span class="badge b-${esc(j.status)}">${esc(j.status.replace('_',' '))}</span></td>
          <td>
            <div class="row-actions">
              <button class="small" onclick="autoFillJob(${j.id})">Auto-Fill</button>
              <a class="btn small secondary" href="${esc(j.apply_url)}" target="_blank" rel="noopener">Open</a>
              <button class="small" style="background:#22c55e;color:#052e16" title="Tracker + email alert — click after submitting on the company site" onclick="updateStatus(${j.id},'applied')">Mark Applied</button>
              <button class="small secondary" onclick="updateStatus(${j.id},'skipped')">Skip</button>
            </div>
          </td>
        </tr>`;
      }).join('');
    }

    async function updateStatus(id, status) {
      await fetch(`/api/jobs/${id}/status`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({status})
      });
      toast(`Marked #${id} as ${status}`);
      loadStats();
      loadJobs();
    }

    async function autoFillJob(id) {
      toast(`Launching Chromium auto-fill for #${id}...`);
      const res = await fetch(`/api/jobs/${id}/autofill`, {method: 'POST'});
      const d = await res.json();
      toast(d.message || d.detail || 'Browser launched');
    }

    async function sendTestEmail() {
      const res = await fetch('/api/test-email', {method: 'POST'});
      const d = await res.json();
      toast(d.message || d.detail || 'Done');
    }

    async function triggerRun() {
      const btn = document.getElementById('runBtn');
      btn.disabled = true;
      btn.textContent = 'Running...';
      try {
        const res = await fetch('/api/run-daily', {method: 'POST'});
        const d = await res.json();
        toast(`Discovered ${d.discovered_new} new jobs, queued ${d.queued} matches`);
        loadStats();
        loadJobs();
      } catch (e) {
        toast('Run failed: ' + e);
      } finally {
        btn.disabled = false;
        btn.textContent = 'Run Discover & Match';
      }
    }

    renderTabs();
    loadStats();
    loadJobs();
  </script>
</body>
</html>
"""


class StatusUpdateBody(BaseModel):
    status: str
    notes: str | None = None


def create_app(cfg: AppConfig | None = None) -> FastAPI:
    app_cfg = cfg or load_config()
    db = JobDatabase(app_cfg.db_path)
    app = FastAPI(title="Job Apply Agent Dashboard", version="0.1.0")
    run_lock = asyncio.Lock()

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return DASHBOARD_HTML

    @app.get("/api/stats")
    async def get_stats() -> dict:
        return db.stats()

    @app.get("/api/jobs")
    async def list_jobs(
        status: str = Query("all"),
        search: str | None = Query(None),
        limit: int = Query(200, ge=1, le=1000),
    ) -> list[dict]:
        return db.list_jobs(status=status, search=search, limit=limit)

    @app.post("/api/jobs/{job_id}/status")
    async def set_job_status(job_id: int, body: StatusUpdateBody) -> dict:
        if body.status not in VALID_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status '{body.status}'")
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        db.update_status(job_id, body.status, notes=body.notes)
        if body.status == "applied":
            EmailNotifier().notify_applied([job])
        return {"ok": True, "id": job_id, "status": body.status}

    @app.post("/api/jobs/{job_id}/autofill")
    async def autofill_job(job_id: int) -> dict:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")

        async def _run_bg() -> None:
            matcher = JobMatcher(app_cfg)
            applier = PlaywrightApplier(app_cfg, matcher)
            await applier.open_and_autofill_single(job)

        asyncio.create_task(_run_bg())
        return {
            "ok": True,
            "message": f"Opened Chromium & auto-filling {job['company']} — {job['title']}. Review & click Submit in Chromium!",
        }

    @app.post("/api/test-email")
    async def test_email() -> dict:
        ok, msg = EmailNotifier().send_email(
            "[Job Agent] Test Notification",
            "Your Job Apply Agent email notifications are working!",
            "<h3>Job Apply Agent</h3><p>Your email notifications are connected and working!</p>",
        )
        return {"ok": ok, "message": msg}

    @app.post("/api/run-daily")
    async def trigger_daily() -> dict:
        if run_lock.locked():
            raise HTTPException(status_code=409, detail="A pipeline run is already in progress")
        async with run_lock:
            summary = await run_daily_pipeline(app_cfg, db, auto_open_browser=False)
            return summary.__dict__

    @app.get("/api/export.csv")
    async def export_csv(status: str | None = Query(None)) -> StreamingResponse:
        jobs = db.list_jobs(status=status, limit=10000)
        buf = io.StringIO()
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
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for j in jobs:
            writer.writerow({k: j.get(k, "") for k in fieldnames})
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="job_applications.csv"'},
        )

    return app


def run_dashboard(cfg: AppConfig) -> None:
    import uvicorn

    app = create_app(cfg)
    uvicorn.run(
        app,
        host=cfg.profile.automation.dashboard_host,
        port=cfg.profile.automation.dashboard_port,
    )
