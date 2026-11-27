# Job Apply Agent

A local **Python + Playwright + LLM** job application assistant that automatically discovers matching tech roles every day, scores them against your resume, tailors cover letters & custom screening answers, tracks everything in SQLite/CSV + a local web dashboard, and auto-fills application forms in Chromium while pausing safely for your review, logins, or CAPTCHAs.

## Features
- **Direct Public ATS & Remote Connectors**: Fetches live engineering roles from **Greenhouse**, **Lever**, **Ashby** company career boards plus **RemoteOK** and **Remotive** (`config/sources.yaml`).
- **AI Matching & Tailoring**: Works with **Gemini**, **OpenAI**, **Anthropic**, local **Ollama**, or **no-API fallback** (local keyword/skill scoring + tailored templates).
- **Safe Playwright Auto-Filler**: Uses a persistent Chromium profile (`data/browser_profile`), uploads your PDF resume, fills standard & custom ATS fields, and **always pauses** for human review, logins, and CAPTCHAs/anti-bot checks (never bypasses security gates).
- **Tracker, Web Dashboard & Daily Scheduler**: SQLite storage (`data/jobs.db`), one-click CSV export, FastAPI web UI (`http://127.0.0.1:8765`), built-in daemon scheduler, and macOS `launchd` installer.

## Quickstart

```bash
cd /Users/sujalkumar/job-apply-agent
source .venv/bin/activate

# 1. Initialize your personal config & .env
job-agent init

# 2. Place your PDF resume at data/resume.pdf and edit config/profile.yaml
#    (Optional) Add GEMINI_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY in .env

# 3. Install Playwright's Chromium browser (one-time)
playwright install chromium

# 4. Run daily job discovery + AI matching & tailoring
job-agent run-daily

# 5. Open the local web dashboard to browse queued matches & cover letters
job-agent dashboard

# 6. Run interactive Playwright auto-fill queue (pauses for review / CAPTCHA / login)
job-agent apply --max 25
```

## Scaling Up Your Company List
Edit `config/sources.yaml` to add more company tokens on Greenhouse (`boards.greenhouse.io/<token>`), Lever (`jobs.lever.co/<slug>`), or Ashby (`jobs.ashbyhq.com/<board>`). Adding 50–100 tech companies easily surfaces hundreds of fresh engineering listings every week without triggering aggregator account bans.

## Daily Scheduling on macOS

**Option A — macOS `launchd` (recommended, survives reboots):**
```bash
# Runs discovery + AI matching + CSV export every day at 09:00
bash scripts/install_launchd.sh 9 0

# To remove:
bash scripts/uninstall_launchd.sh
```
Then whenever you're ready each day, run `job-agent apply` (or open `job-agent dashboard`) to blitz through your pre-filled review queue.

**Option B — Built-in foreground scheduler:**
```bash
job-agent schedule --now
```
