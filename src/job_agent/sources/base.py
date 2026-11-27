from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    text = _TAG_RE.sub(" ", unescaped)
    return _WS_RE.sub(" ", text).strip()


def looks_remote(location: str, title: str = "") -> bool:
    combined = f"{location} {title}".lower()
    return any(tok in combined for tok in ("remote", "anywhere", "distributed", "work from home"))


@dataclass
class JobPosting:
    external_id: str
    source: str
    company: str
    title: str
    location: str
    remote: bool
    url: str
    apply_url: str
    description: str = ""
    department: str = ""
    salary: str = ""
    posted_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
