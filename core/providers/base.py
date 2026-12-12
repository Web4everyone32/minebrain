"""Provider-independent LLM interface.

Every provider answers one question: given a system prompt, a user prompt
and a JSON schema, return JSON that matches the schema. Nothing a provider
returns is trusted: callers validate it and run it through the gates.

Credentials come only from each provider's documented mechanism (environment
variables or the vendor SDK's own credential chain). MineBrain never reads
session cookies or tokens from consumer AI subscriptions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


class ProviderError(RuntimeError):
    pass


class ProviderRefusal(ProviderError):
    pass


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens)


@dataclass
class ProviderResult:
    data: dict[str, Any]
    usage: Usage
    model: str
    provider: str


class LLMProvider(Protocol):
    name: str
    model: str

    def complete_json(self, system: str, user: str, schema: dict[str, Any], *,
                      max_tokens: int = 16000) -> ProviderResult: ...


@dataclass
class TokenBudget:
    """Hard ceiling on tokens across one orchestration run."""

    max_input_tokens: int = 400_000
    max_output_tokens: int = 100_000
    max_calls: int = 30
    used: Usage = field(default_factory=Usage)
    calls: int = 0

    def before_call(self) -> None:
        if self.calls >= self.max_calls:
            raise BudgetExceeded(f"LLM call budget of {self.max_calls} exhausted")
        if self.used.input_tokens >= self.max_input_tokens or self.used.output_tokens >= self.max_output_tokens:
            raise BudgetExceeded("token budget exhausted")

    def charge(self, usage: Usage) -> None:
        self.calls += 1
        self.used = self.used + usage

    def to_json(self) -> dict[str, Any]:
        return {"calls": self.calls, "max_calls": self.max_calls,
                "input_tokens": self.used.input_tokens, "output_tokens": self.used.output_tokens,
                "max_input_tokens": self.max_input_tokens, "max_output_tokens": self.max_output_tokens}


def parse_json_object(text: str) -> dict[str, Any]:
    """Strictly parse a JSON object (tolerating only surrounding whitespace/fences)."""
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("\n") + 1:] if "\n" in t else t
    try:
        data = json.loads(t)
    except json.JSONDecodeError as e:
        raise ProviderError(f"provider returned invalid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ProviderError("provider returned JSON that is not an object")
    return data


class ScriptedProvider:
    """Deterministic provider for tests and offline demos: replays responses in order."""

    name = "scripted"

    def __init__(self, responses: list[dict[str, Any] | Callable[[str, str], dict[str, Any]]],
                 model: str = "scripted") -> None:
        self.responses = list(responses)
        self.model = model
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, system, user, schema, *, max_tokens=16000) -> ProviderResult:
        self.calls.append((system, user))
        if not self.responses:
            raise ProviderError("scripted provider has no responses left")
        r = self.responses.pop(0)
        data = r(system, user) if callable(r) else r
        return ProviderResult(data=data, usage=Usage(len(system + user) // 4, 50), model=self.model,
                              provider=self.name)


def get_provider(name: str, model: str | None = None, **kwargs) -> LLMProvider:
    name = name.lower()
    if name in ("claude", "anthropic"):
        from .claude import ClaudeProvider
        return ClaudeProvider(model=model or "claude-opus-5-5", **kwargs)
    if name == "openai":
        from .openai_compat import OpenAIProvider
        if not model:
            raise ValueError("name an OpenAI model explicitly (--model)")
        return OpenAIProvider(model=model, **kwargs)
    if name in ("lmstudio", "lm-studio"):
        from .openai_compat import LMStudioProvider
        if not model:
            raise ValueError("name the LM Studio model loaded locally (--model)")
        return LMStudioProvider(model=model, **kwargs)
    if name == "ollama":
        from .ollama import OllamaProvider
        if not model:
            raise ValueError("name the Ollama model (--model)")
        return OllamaProvider(model=model, **kwargs)
    if name == "gemini":
        from .gemini import GeminiProvider
        if not model:
            raise ValueError("name a Gemini model explicitly (--model)")
        return GeminiProvider(model=model, **kwargs)
    raise ValueError(f"unknown provider {name!r}; choose claude, openai, gemini, ollama or lmstudio")
