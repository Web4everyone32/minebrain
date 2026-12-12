"""Gemini adapter. Documented REST API:
POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent
with generationConfig.responseMimeType = application/json and responseJsonSchema.
API key from GEMINI_API_KEY (sent as the x-goog-api-key header).
Not exercised against a live endpoint in this repository's tests.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

from .base import ProviderError, ProviderRefusal, ProviderResult, Usage, parse_json_object
from .openai_compat import _post

BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider:
    name = "gemini"

    def __init__(self, model: str, *, api_key: str | None = None, timeout: float = 300.0) -> None:
        self.model = model
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not self.api_key:
            raise ProviderError("set GEMINI_API_KEY to use the Gemini provider")
        self.timeout = timeout

    def complete_json(self, system: str, user: str, schema: dict[str, Any], *,
                      max_tokens: int = 16000) -> ProviderResult:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                                 "maxOutputTokens": max_tokens},
        }
        data = _post(f"{BASE}/models/{quote(self.model, safe='')}:generateContent", body,
                     {"x-goog-api-key": self.api_key}, self.timeout)
        cands = data.get("candidates") or []
        if not cands:
            reason = (data.get("promptFeedback") or {}).get("blockReason")
            raise ProviderRefusal(f"Gemini returned no candidates ({reason})")
        cand = cands[0]
        if cand.get("finishReason") in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT"):
            raise ProviderRefusal(f"Gemini stopped: {cand.get('finishReason')}")
        if cand.get("finishReason") == "MAX_TOKENS":
            raise ProviderError("Gemini hit the token limit before finishing the JSON")
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
        u = data.get("usageMetadata") or {}
        return ProviderResult(parse_json_object(text),
                              Usage(u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)),
                              self.model, self.name)
