"""OpenAI Chat Completions adapter, also used for LM Studio's local server.

Uses the documented REST API (`POST {base}/chat/completions`) with
`response_format: {"type": "json_schema", ...}`. API key from OPENAI_API_KEY.
LM Studio exposes the same API locally (default http://localhost:1234/v1).
Not exercised against a live endpoint in this repository's tests.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

from .base import ProviderError, ProviderRefusal, ProviderResult, Usage, parse_json_object


def _post(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed provider URLs
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:500].decode("utf-8", "replace")
        for value in headers.values():  # never repeat a credential the server echoed back
            detail = detail.replace(value.removeprefix("Bearer "), "[key]")
        raise ProviderError(f"{url} returned HTTP {e.code}: {detail!r}") from None
    except urllib.error.URLError as e:
        raise ProviderError(f"cannot reach {url}: {e.reason}") from None


class OpenAIProvider:
    name = "openai"
    default_base = "https://api.openai.com/v1"

    def __init__(self, model: str, *, base_url: str | None = None, api_key: str | None = None,
                 timeout: float = 300.0) -> None:
        self.model = model
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL") or self.default_base).rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")
        self.timeout = timeout
        if self.name == "openai" and not self.api_key:
            raise ProviderError("set OPENAI_API_KEY to use the OpenAI provider")

    def complete_json(self, system: str, user: str, schema: dict[str, Any], *,
                      max_tokens: int = 16000) -> ProviderResult:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "minebrain_output", "schema": schema, "strict": True}},
            "max_completion_tokens": max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = _post(f"{self.base_url}/chat/completions", body, headers, self.timeout)
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        if msg.get("refusal"):
            raise ProviderRefusal(str(msg["refusal"])[:300])
        if choice.get("finish_reason") == "length":
            raise ProviderError("model hit the token limit before finishing the JSON")
        u = data.get("usage") or {}
        return ProviderResult(parse_json_object(msg.get("content") or ""),
                              Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0)),
                              data.get("model", self.model), self.name)


class LMStudioProvider(OpenAIProvider):
    name = "lmstudio"
    default_base = "http://localhost:1234/v1"

    def __init__(self, model: str, *, base_url: str | None = None, timeout: float = 600.0) -> None:
        super().__init__(model, base_url=base_url or os.environ.get("LMSTUDIO_BASE_URL") or self.default_base,
                         api_key="", timeout=timeout)
