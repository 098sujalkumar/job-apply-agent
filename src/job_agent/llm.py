from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from .config import AppConfig

logger = logging.getLogger(__name__)

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


class LLMClient:
    """Lightweight multi-provider LLM client using httpx (Gemini, OpenAI, Anthropic, Ollama)."""

    def __init__(self, cfg: AppConfig):
        self.cfg = cfg
        self.provider = cfg.llm_provider.lower().strip()

    @property
    def enabled(self) -> bool:
        if self.provider == "gemini":
            return bool(self.cfg.gemini_api_key)
        if self.provider == "openai":
            return bool(self.cfg.openai_api_key)
        if self.provider == "anthropic":
            return bool(self.cfg.anthropic_api_key)
        if self.provider == "ollama":
            return True
        return False

    async def complete_text(self, system_prompt: str, user_prompt: str, max_tokens: int = 800) -> str:
        if not self.enabled:
            return ""
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                if self.provider == "gemini":
                    return await self._call_gemini(client, system_prompt, user_prompt, max_tokens)
                if self.provider == "openai":
                    return await self._call_openai(
                        client,
                        "https://api.openai.com/v1/chat/completions",
                        self.cfg.openai_api_key,
                        self.cfg.openai_model,
                        system_prompt,
                        user_prompt,
                        max_tokens,
                    )
                if self.provider == "ollama":
                    url = self.cfg.ollama_base_url.rstrip("/") + "/chat/completions"
                    return await self._call_openai(
                        client,
                        url,
                        "ollama",
                        self.cfg.ollama_model,
                        system_prompt,
                        user_prompt,
                        max_tokens,
                    )
                if self.provider == "anthropic":
                    return await self._call_anthropic(client, system_prompt, user_prompt, max_tokens)
        except Exception as exc:
            logger.warning("LLM request (%s) failed: %s", self.provider, exc)
        return ""

    async def complete_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 900) -> dict[str, Any]:
        raw = await self.complete_text(system_prompt, user_prompt, max_tokens=max_tokens)
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            match = _JSON_BLOCK_RE.search(raw)
            if match:
                try:
                    return json.loads(match.group(0))
                except json.JSONDecodeError:
                    return {}
        return {}

    async def _call_gemini(
        self, client: httpx.AsyncClient, system_prompt: str, user_prompt: str, max_tokens: int
    ) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.cfg.gemini_model}:generateContent"
        )
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": max_tokens},
        }
        resp = await client.post(url, params={"key": self.cfg.gemini_api_key}, json=payload)
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            return ""
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(str(p.get("text", "")) for p in parts).strip()

    async def _call_openai(
        self,
        client: httpx.AsyncClient,
        url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
    ) -> str:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        payload = {
            "model": model,
            "temperature": 0.3,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return ""
        return str((choices[0].get("message") or {}).get("content", "")).strip()

    async def _call_anthropic(
        self, client: httpx.AsyncClient, system_prompt: str, user_prompt: str, max_tokens: int
    ) -> str:
        headers = {
            "x-api-key": self.cfg.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self.cfg.anthropic_model,
            "max_tokens": max_tokens,
            "temperature": 0.3,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        resp = await client.post("https://api.anthropic.com/v1/messages", headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        blocks = data.get("content") or []
        return "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()
