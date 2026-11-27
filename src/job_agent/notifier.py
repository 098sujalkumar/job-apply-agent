from __future__ import annotations

import logging
import os
import smtplib
import subprocess
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

logger = logging.getLogger(__name__)


def send_desktop_notification(title: str, message: str) -> None:
    """Best-effort macOS desktop notification (no external deps)."""
    if sys.platform != "darwin":
        return
    try:
        safe_title = title.replace('"', '\\"')
        safe_msg = message.replace('"', '\\"')
        subprocess.run(
            ["osascript", "-e", f'display notification "{safe_msg}" with title "{safe_title}"'],
            check=False,
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass


class EmailNotifier:
    """Sends application confirmation & daily summary emails via SMTP (Gmail App Password)."""

    def __init__(self) -> None:
        self.smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_user = os.getenv("SMTP_USER", "").strip()
        self.smtp_password = os.getenv("SMTP_APP_PASSWORD", "").strip()
        self.notify_to = os.getenv("NOTIFY_EMAIL", "").strip() or self.smtp_user

    @property
    def enabled(self) -> bool:
        return bool(self.smtp_user and self.smtp_password and self.notify_to)

    def send_email(self, subject: str, text_body: str, html_body: str | None = None) -> tuple[bool, str]:
        if not self.enabled:
            return False, "Email notifications not configured (set SMTP_USER and SMTP_APP_PASSWORD in .env)."

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.smtp_user
        msg["To"] = self.notify_to
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        if html_body:
            msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=20) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(self.smtp_user, self.smtp_password)
                server.sendmail(self.smtp_user, [self.notify_to], msg.as_string())
            return True, f"Sent email to {self.notify_to}"
        except Exception as exc:
            logger.warning("Failed to send email notification: %s", exc)
            return False, f"SMTP error: {exc}"

    def notify_applied(self, jobs: list[dict[str, Any]]) -> tuple[bool, str]:
        if not jobs:
            return False, "No applied jobs to report"

        count = len(jobs)
        subject = f"[Job Agent] Applied to {count} job{'s' if count != 1 else ''}"
        lines = [f"You applied to {count} job(s) via Job Apply Agent:\n"]
        html_rows = []
        for j in jobs:
            comp = j.get("company", "Company")
            title = j.get("title", "Role")
            loc = j.get("location", "")
            url = j.get("apply_url") or j.get("url") or ""
            lines.append(f"- {comp} — {title} ({loc})\n  {url}")
            html_rows.append(
                f"<li><strong>{comp}</strong> — {title} <em>({loc})</em><br>"
                f'<a href="{url}">{url}</a></li>'
            )

        text_body = "\n".join(lines)
        html_body = (
            f"<h3>Applied to {count} job(s)</h3>"
            f"<ul>{''.join(html_rows)}</ul>"
            "<p>Check your tracker at <code>http://127.0.0.1:8765</code>.</p>"
        )
        send_desktop_notification("Job Apply Agent", f"Logged {count} applied job(s)!")
        return self.send_email(subject, text_body, html_body)

    def notify_daily_summary(self, discovered_new: int, queued: int) -> tuple[bool, str]:
        subject = f"[Job Agent] Daily Digest: {queued} matching jobs queued"
        text_body = (
            f"Daily Job Discovery Summary:\n"
            f"- New jobs fetched: {discovered_new}\n"
            f"- Matching jobs queued for you: {queued}\n\n"
            f"Open your dashboard at http://127.0.0.1:8765 or run `job-agent apply` to start auto-filling."
        )
        html_body = (
            f"<h3>Daily Job Discovery Summary</h3>"
            f"<p><strong>New jobs fetched:</strong> {discovered_new}<br>"
            f"<strong>Matching jobs queued:</strong> {queued}</p>"
            f"<p>Open your dashboard at <code>http://127.0.0.1:8765</code> or run <code>job-agent apply</code>.</p>"
        )
        send_desktop_notification("Job Apply Agent", f"{queued} matching jobs ready in your queue")
        return self.send_email(subject, text_body, html_body)
