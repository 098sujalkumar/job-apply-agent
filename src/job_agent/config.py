from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


class CandidateInfo(BaseModel):
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    current_company: str = ""
    current_title: str = ""
    years_experience: float = 0
    resume_path: str = "data/resume.pdf"
    summary: str = ""
    skills: list[str] = Field(default_factory=list)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class WorkAuthorization(BaseModel):
    authorized_in_country: str = "Yes"
    require_sponsorship: str = "No"
    willing_to_relocate: str = "Yes"
    notice_period: str = "Immediate"
    expected_salary: str = ""


class JobPreferences(BaseModel):
    target_titles: list[str] = Field(default_factory=list)
    excluded_titles: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    remote_only: bool = False
    min_match_score: int = 60


class AutomationSettings(BaseModel):
    daily_apply_limit: int = 50
    review_before_submit: bool = True
    delay_between_jobs_seconds: int = 4
    browser_profile_dir: str = "data/browser_profile"
    daily_schedule_time: str = "09:00"
    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8765


class ProfileConfig(BaseModel):
    candidate: CandidateInfo = Field(default_factory=CandidateInfo)
    work_authorization: WorkAuthorization = Field(default_factory=WorkAuthorization)
    preferences: JobPreferences = Field(default_factory=JobPreferences)
    automation: AutomationSettings = Field(default_factory=AutomationSettings)
    custom_answers: dict[str, str] = Field(default_factory=dict)


class SourcesConfig(BaseModel):
    greenhouse_boards: list[str] = Field(default_factory=list)
    lever_boards: list[str] = Field(default_factory=list)
    ashby_boards: list[str] = Field(default_factory=list)
    enable_remoteok: bool = True
    enable_remotive: bool = True
    enable_himalayas: bool = True
    enable_jobicy: bool = True
    enable_arbeitnow: bool = True
    remotive_categories: list[str] = Field(default_factory=lambda: ["software-dev", "data", "devops"])


class AppConfig(BaseModel):
    root_dir: Path
    profile_path: Path
    sources_path: Path
    db_path: Path
    profile: ProfileConfig
    sources: SourcesConfig
    llm_provider: str = "none"
    gemini_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_model: str = "gpt-4o-mini"
    anthropic_model: str = "claude-3-5-haiku-latest"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.1"

    def resolve_path(self, raw: str | Path) -> Path:
        p = Path(raw)
        if p.is_absolute():
            return p
        return (self.root_dir / p).resolve()


def extract_resume_text(resume_path: Path) -> str:
    """Extract plain text from PDF/DOCX/TXT/MD resume if it exists."""
    if not resume_path.exists():
        return ""
    suffix = resume_path.suffix.lower()
    if suffix in {".txt", ".md"}:
        return resume_path.read_text(encoding="utf-8", errors="ignore").strip()
    if suffix == ".docx":
        try:
            import xml.etree.ElementTree as ET
            import zipfile

            with zipfile.ZipFile(resume_path) as zf:
                root = ET.fromstring(zf.read("word/document.xml"))
            parts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
            return " ".join(parts).strip()
        except Exception:
            return ""
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(resume_path))
            pages = [page.extract_text() or "" for page in reader.pages]
            return "\n".join(pages).strip()
        except Exception:
            return ""
    return ""


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


def load_config(root_dir: Path | None = None) -> AppConfig:
    root = (root_dir or Path.cwd()).resolve()
    load_dotenv(root / ".env", override=False)

    profile_env = os.getenv("JOB_AGENT_PROFILE", "config/profile.yaml")
    sources_env = os.getenv("JOB_AGENT_SOURCES", "config/sources.yaml")
    db_env = os.getenv("JOB_AGENT_DB", "data/jobs.db")

    profile_path = (root / profile_env) if not Path(profile_env).is_absolute() else Path(profile_env)
    if not profile_path.exists():
        fallback = root / "config/profile.example.yaml"
        if fallback.exists():
            profile_path = fallback

    sources_path = (root / sources_env) if not Path(sources_env).is_absolute() else Path(sources_env)
    db_path = (root / db_env) if not Path(db_env).is_absolute() else Path(db_env)

    profile = ProfileConfig.model_validate(_read_yaml(profile_path))
    sources = SourcesConfig.model_validate(_read_yaml(sources_path))

    provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()

    if not provider:
        if gemini_key:
            provider = "gemini"
        elif openai_key:
            provider = "openai"
        elif anthropic_key:
            provider = "anthropic"
        else:
            provider = "none"

    return AppConfig(
        root_dir=root,
        profile_path=profile_path,
        sources_path=sources_path,
        db_path=db_path,
        profile=profile,
        sources=sources,
        llm_provider=provider,
        gemini_api_key=gemini_key,
        openai_api_key=openai_key,
        anthropic_api_key=anthropic_key,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1"),
    )
