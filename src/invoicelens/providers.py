"""Model providers behind one small interface, so the rest of the code doesn't care who serves the model.

- fastrouter: an OpenAI-compatible gateway (go.fastrouter.ai) serving Claude and other models under one key.
  Also gives us embeddings for RAG. Used when FASTROUTER_API_KEY is set.
- anthropic: the Anthropic API directly, through the official SDK. No embeddings (RAG falls back to keyword search).
- FakeLLM: canned answers, for tests and demos without a key.

Every call asks for JSON that matches a schema (structured outputs), so answers are always parseable.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from PIL import Image
from pydantic import BaseModel

from .models import Usage

FASTROUTER_BASE_URL = "https://go.fastrouter.ai/api/v1"
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EMBEDDING_MODEL = "openai/text-embedding-3-small"
MAX_IMAGE_EDGE = 2000  # larger photos are scaled down before sending: the model would shrink them anyway


class ModelError(RuntimeError):
    """The model gave no usable answer (refused, cut off, not JSON)."""


class BadJsonError(ModelError):
    """The answer was not valid JSON. Rare with structured outputs, but it happens (one in 60 eval calls through
    FastRouter), and asking again usually fixes it."""


@dataclass
class ImagePart:
    image: Image.Image


Part = str | ImagePart


class LLM(Protocol):
    model: str

    def json(self, system: str, parts: list[Part], schema: dict, name: str,
             max_tokens: int = 16000) -> tuple[dict, Usage]: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


# ---------------------------------------------------------------- helpers


def default_model() -> str:
    return os.environ.get("INVOICELENS_MODEL", DEFAULT_MODEL)


def to_fastrouter_id(model: str) -> str:
    """claude-opus-5-5 -> anthropic/claude-opus-5.5 (ids that already name a vendor are kept)."""
    if "/" in model:
        return model
    m = re.fullmatch(r"(claude-[a-z]+)-([\d-]+)", model)
    return f"anthropic/{m.group(1)}-{m.group(2).replace('-', '.')}" if m else model


def to_anthropic_id(model: str) -> str:
    """anthropic/claude-opus-5.5 -> claude-opus-5-5."""
    return model.removeprefix("anthropic/").replace(".", "-")


def strict_schema(model_cls: type[BaseModel]) -> dict:
    """The JSON Schema of a pydantic model in the strict form structured outputs need: references inlined, every
    property required (optional ones are nullable instead), no extra properties, no titles or defaults."""
    schema = model_cls.model_json_schema()
    defs = schema.pop("$defs", {})

    def fix(node: Any) -> Any:
        if isinstance(node, list):
            return [fix(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return fix(copy.deepcopy(defs[node["$ref"].rsplit("/", 1)[-1]]))
        out = {k: (fix(v) if k != "properties" else {p: fix(s) for p, s in v.items()})
               for k, v in node.items() if k not in ("title", "default")}
        options = out.get("anyOf")
        if options and len(options) == 2 and {"type": "null"} in options:  # Optional[X] -> {"type": [X, "null"]}
            other = next(o for o in options if o != {"type": "null"})
            if isinstance(other.get("type"), str):
                out.pop("anyOf")
                out = {**other, **out, "type": [other["type"], "null"]}
        if out.get("type") == "object" and "properties" in out:
            out["required"] = list(out["properties"])
            out["additionalProperties"] = False
        return out

    return fix(schema)


def _png_b64(image: Image.Image) -> str:
    if max(image.size) > MAX_IMAGE_EDGE:
        image = image.copy()
        image.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
    buf = io.BytesIO()
    image.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def _parse_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise BadJsonError(f"the model's answer is not JSON: {e}") from e
    if not isinstance(data, dict):
        raise ModelError("the model's answer is not a JSON object")
    return data


# ---------------------------------------------------------------- FastRouter (OpenAI-compatible)


class FastRouterLLM:
    def __init__(self, model: str | None = None, api_key: str | None = None, client: Any = None):
        from openai import OpenAI

        key = api_key or os.environ.get("FASTROUTER_API_KEY")
        if client is None and not key:
            raise ModelError("FASTROUTER_API_KEY is not set")
        self.model = to_fastrouter_id(model or default_model())
        self.embedding_model = os.environ.get("INVOICELENS_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
        self.client = client or OpenAI(api_key=key, timeout=300, max_retries=2,
                                       base_url=os.environ.get("FASTROUTER_BASE_URL", FASTROUTER_BASE_URL))

    def json(self, system: str, parts: list[Part], schema: dict, name: str,
             max_tokens: int = 16000) -> tuple[dict, Usage]:
        content = [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_png_b64(p.image)}"}}
            if isinstance(p, ImagePart) else {"type": "text", "text": p}
            for p in parts
        ]
        start = time.monotonic()
        response = self.client.chat.completions.create(
            model=self.model, max_tokens=max_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
            response_format={"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
        )
        choice = response.choices[0]
        if getattr(choice.message, "refusal", None):
            raise ModelError(f"the model declined: {choice.message.refusal}")
        if choice.finish_reason == "length":
            raise ModelError("the answer was cut off: raise max_tokens")
        u = response.usage
        usage = Usage(model=self.model, calls=1, input_tokens=getattr(u, "prompt_tokens", 0) or 0,
                      output_tokens=getattr(u, "completion_tokens", 0) or 0, cost_usd=getattr(u, "cost", None),
                      seconds=time.monotonic() - start)
        return _parse_json(choice.message.content or ""), usage

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), 64):
            response = self.client.embeddings.create(model=self.embedding_model, input=texts[i:i + 64])
            vectors += [d.embedding for d in sorted(response.data, key=lambda d: d.index)]
        return vectors


# ---------------------------------------------------------------- Anthropic API


class AnthropicLLM:
    def __init__(self, model: str | None = None, client: Any = None):
        import anthropic

        self.client = client or anthropic.Anthropic()  # reads ANTHROPIC_API_KEY or an `ant auth login` profile
        self.model = to_anthropic_id(model or default_model())

    def json(self, system: str, parts: list[Part], schema: dict, name: str,
             max_tokens: int = 16000) -> tuple[dict, Usage]:
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _png_b64(p.image)}}
            if isinstance(p, ImagePart) else {"type": "text", "text": p}
            for p in parts
        ]
        kwargs: dict[str, Any] = {}
        if not self.model.startswith("claude-haiku"):  # if a safety classifier declines, retry on another model
            kwargs = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        start = time.monotonic()
        response = self.client.beta.messages.create(
            model=self.model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": schema}}, **kwargs,
        )
        if response.stop_reason == "refusal":
            raise ModelError("the model declined to answer")
        if response.stop_reason == "max_tokens":
            raise ModelError("the answer was cut off: raise max_tokens")
        text = next((b.text for b in response.content if b.type == "text"), "")
        usage = Usage(model=self.model, calls=1, input_tokens=response.usage.input_tokens,
                      output_tokens=response.usage.output_tokens, seconds=time.monotonic() - start)
        return _parse_json(text), usage

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError("the Anthropic API has no embeddings; RAG uses keyword search only")


# ---------------------------------------------------------------- tests and demos


@dataclass
class FakeLLM:
    """Answers from `respond(name, parts)` or a queue of canned answers; embeddings from hashed words."""

    answers: list[dict] = field(default_factory=list)
    respond: Callable[[str, list[Part]], dict] | None = None
    model: str = "fake"
    calls: list[tuple[str, list[Part]]] = field(default_factory=list)

    def json(self, system: str, parts: list[Part], schema: dict, name: str,
             max_tokens: int = 16000) -> tuple[dict, Usage]:
        self.calls.append((name, parts))
        answer = self.respond(name, parts) if self.respond else self.answers.pop(0)
        return copy.deepcopy(answer), Usage(model=self.model, calls=1, cost_usd=0.0)

    def embed(self, texts: list[str]) -> list[list[float]]:
        def vector(text: str) -> list[float]:
            v = [0.0] * 64
            for token in re.findall(r"[a-z0-9]+", text.lower()):
                v[int(hashlib.md5(token.encode()).hexdigest(), 16) % 64] += 1.0
            return v

        return [vector(t) for t in texts]


def get_llm(model: str | None = None) -> LLM:
    """FastRouter when FASTROUTER_API_KEY is set, else the Anthropic API. INVOICELENS_PROVIDER overrides."""
    provider = os.environ.get("INVOICELENS_PROVIDER") or (
        "fastrouter" if os.environ.get("FASTROUTER_API_KEY") else "anthropic")
    if provider == "fastrouter":
        return FastRouterLLM(model)
    if provider == "anthropic":
        return AnthropicLLM(model)
    raise ValueError(f"unknown INVOICELENS_PROVIDER {provider!r}: use fastrouter or anthropic")
