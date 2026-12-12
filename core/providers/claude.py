"""Claude adapter (official `anthropic` Python SDK).

- Default model: claude-opus-5-5. Thinking is always on for it (adaptive);
  depth is set with `output_config.effort`.
- JSON comes back through structured outputs (`output_config.format`), so the
  first text block is schema-valid JSON.
- Server-side refusal fallbacks are on by default (`fallbacks="default"`,
  beta `server-side-fallback-2026-07-01`): if the model declines on policy
  grounds, the API reruns the request on a fallback model in the same call.
  Pass `fallbacks=False` to turn this off.
- Credentials: the SDK's own chain (ANTHROPIC_API_KEY, or `ant auth login`), unless the
  caller passes `api_key`.
"""

from __future__ import annotations

from typing import Any

from .base import ProviderError, ProviderRefusal, ProviderResult, Usage, parse_json_object

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeProvider:
    name = "claude"

    def __init__(self, model: str = "claude-opus-5-5", *, effort: str = "high", fallbacks: bool = True,
                 client: Any = None, api_key: str | None = None) -> None:
        if client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover - optional dependency
                raise ProviderError("install the Claude extra: pip install 'minebrain[claude]'") from e
            client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.client = client
        self.model = model
        self.effort = effort
        self.fallbacks = fallbacks

    def complete_json(self, system: str, user: str, schema: dict[str, Any], *,
                      max_tokens: int = 16000) -> ProviderResult:
        params: dict[str, Any] = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
        )
        try:
            if self.fallbacks:
                response = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **params)
            else:
                response = self.client.messages.create(**params)
        except TypeError as e:  # the SDK raises TypeError when no credential is configured
            raise ProviderError(f"Claude credentials missing: run `ant auth login` or set ANTHROPIC_API_KEY ({e})") \
                from None
        except Exception as e:
            if type(e).__module__.startswith("anthropic"):
                raise ProviderError(f"Claude API error: {type(e).__name__}: {str(e)[:300]}") from None
            raise
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise ProviderRefusal(f"Claude declined the request ({getattr(details, 'category', None)})")
        if response.stop_reason == "max_tokens":
            raise ProviderError("Claude hit max_tokens before finishing the JSON")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise ProviderError("Claude returned no text block")
        usage = Usage(getattr(response.usage, "input_tokens", 0) or 0,
                      getattr(response.usage, "output_tokens", 0) or 0)
        return ProviderResult(parse_json_object(text), usage, getattr(response, "model", self.model), self.name)
