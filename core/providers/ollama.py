"""Ollama adapter (local). Documented REST API: POST /api/chat with `format` set
to a JSON schema for structured output. Default host http://localhost:11434
(override with OLLAMA_HOST). Not exercised against a live server in tests.
"""

from __future__ import annotations

import os
from typing import Any

from .base import ProviderError, ProviderResult, Usage, parse_json_object
from .openai_compat import _post


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str, *, host: str | None = None, timeout: float = 600.0) -> None:
        self.model = model
        self.host = (host or os.environ.get("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.timeout = timeout

    def complete_json(self, system: str, user: str, schema: dict[str, Any], *,
                      max_tokens: int = 16000) -> ProviderResult:
        body = {"model": self.model, "stream": False, "format": schema,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "options": {"num_predict": max_tokens}}
        data = _post(f"{self.host}/api/chat", body, {}, self.timeout)
        content = (data.get("message") or {}).get("content")
        if content is None:
            raise ProviderError("Ollama returned no message content")
        return ProviderResult(parse_json_object(content),
                              Usage(data.get("prompt_eval_count", 0), data.get("eval_count", 0)),
                              data.get("model", self.model), self.name)
