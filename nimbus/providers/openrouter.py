import asyncio
import json
import os
import ssl
import time
from pathlib import Path

import httpx

from nimbus.observability import tracing
from nimbus.settings import LIMITS as L
from nimbus.settings import PROMPTS, digest, dumps

DEFAULT_BASE = "https://openrouter.ai/api/v1"


class Stop(Exception):
    """Public failure code, never include the HTTP body or exception text."""


def token():
    value = os.getenv("OPENROUTER_API_KEY")
    if not value and os.getenv("OPENROUTER_API_KEY_FILE"):
        value = Path(os.environ["OPENROUTER_API_KEY_FILE"]).expanduser().read_text()
    return (value or "").strip()


def ms(start):
    return round(1000 * (time.monotonic() - start), 2)


def connection():
    base = (os.getenv("OPENROUTER_BASE_URL") or DEFAULT_BASE).rstrip("/")
    url = httpx.URL(base)
    if (
        url.scheme != "https"
        or not url.host
        or url.userinfo
        or url.query
        or url.fragment
    ):
        raise ValueError("OPENROUTER_BASE_URL must be an HTTPS API root")
    scheme = os.getenv("OPENROUTER_AUTH_SCHEME") or "Bearer"
    if not scheme.isalpha() or not scheme.isascii():
        raise ValueError("Invalid authorization scheme")
    extra = json.loads(os.getenv("OPENROUTER_EXTRA_HEADERS") or "{}")
    if not isinstance(extra, dict) or any(
        name.lower()
        in {
            "authorization",
            "host",
            "content-length",
            "transfer-encoding",
            "proxy-authorization",
        }
        or not isinstance(value, str)
        for name, value in extra.items()
    ):
        raise ValueError("Invalid OPENROUTER_EXTRA_HEADERS")
    if url.host == "openrouter.ai" and scheme != "Bearer":
        raise ValueError("The public API requires Bearer authentication")
    return base + "/chat/completions", scheme, extra


class OpenRouter:
    def __init__(self, model, transport=None):
        self.model = model
        self.url, self.scheme, self.extra = connection()
        self.key = token() if transport is None else "fixture"
        self.client = httpx.AsyncClient(
            transport=transport,
            verify=ssl.create_default_context(),
            timeout=L["llm_timeout"],
        )

    async def stream(self, stage, context, trace, parent=None):
        if not self.key:
            raise Stop("missing_token")
        prompt = PROMPTS[stage]
        messages = [
            dict(role="system", content=prompt),
            dict(role="user", content=dumps(context)),
        ]
        params = dict(
            model=self.model,
            temperature=L["temperature"],
            reasoning={"enabled": L["reasoning"]},
            max_tokens=L[stage + "_tokens"],
        )
        payload = dict(
            **params,
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
        )
        if stage == "plan":
            payload["response_format"] = {"type": "json_object"}
        headers = {**self.extra, "Authorization": f"{self.scheme} {self.key}"}
        for attempt in range(L["attempts"]):
            size = len(dumps(messages).encode())
            if (
                len(trace["llm"]) >= L["calls"]
                or sum(x["bytes"] for x in trace["llm"]) + size > L["input_bytes"]
            ):
                raise Stop("limit_input_or_calls")
            span = dict(
                **params,
                stage=stage,
                prompt=digest(prompt.encode()),
                attempt=attempt,
                bytes=size,
                state="cancelled",
                ttft=None,
                usage=None,
                cost=None,
                cost_reason="usage unavailable",
            )
            trace["llm"].append(span)
            start = time.monotonic()
            operation = (
                tracing.start("llm." + stage, parent, model=self.model, attempt=attempt)
                if parent
                else None
            )
            output = ""
            retry = False
            delay = 0.25
            try:
                async with self.client.stream(
                    "POST", self.url, headers=headers, json=payload
                ) as r:
                    span["http"] = r.status_code
                    if r.status_code >= 400:
                        retry = r.status_code in (408, 429) or r.status_code >= 500
                        if r.headers.get("retry-after", "").isdigit():
                            delay = max(delay, int(r.headers["retry-after"]))
                        raise Stop("provider_http_" + str(r.status_code))
                    done = False
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            done = True
                            break
                        part = json.loads(data)
                        if part.get("model"):
                            span["served_model"] = part["model"]
                        if "error" in part:
                            raise Stop("provider_stream_error")
                        if part.get("usage"):
                            usage = part["usage"]
                            span["usage"] = {
                                k: usage[k]
                                for k in (
                                    "prompt_tokens",
                                    "completion_tokens",
                                    "total_tokens",
                                    "completion_tokens_details",
                                    "prompt_tokens_details",
                                    "cost",
                                    "cost_details",
                                )
                                if k in usage
                            }
                            span["cost"] = part["usage"].get("cost")
                            if span["cost"] is not None:
                                span.pop("cost_reason", None)
                        for choice in part.get("choices", []):
                            if choice.get("finish_reason"):
                                span["finish"] = choice["finish_reason"]
                            chunk = choice.get("delta", {}).get("content")
                            if chunk:
                                if chunk.strip() and span["ttft"] is None:
                                    span["ttft"] = ms(start)
                                output += chunk
                                yield chunk
                    if (
                        not done
                        or not output.strip()
                        or span.get("finish", "stop") != "stop"
                    ):
                        raise Stop("incomplete_generation")
                    span["state"] = "ok"
                    return
            except (httpx.TransportError, Stop, ValueError) as exc:
                if isinstance(exc, httpx.TransportError):
                    retry = True
                span["state"] = (
                    str(exc) if isinstance(exc, Stop) else type(exc).__name__
                )
                if output or not retry or attempt + 1 == L["attempts"]:
                    raise Stop(span["state"]) from None
            finally:
                span["ms"] = ms(start)
                if operation:
                    usage = span["usage"] or {}
                    tracing.finish(
                        operation,
                        span["state"],
                        prompt=span["prompt"],
                        max_tokens=params["max_tokens"],
                        temperature=params["temperature"],
                        http_status=span.get("http"),
                        ttft_ms=span["ttft"],
                        input_tokens=usage.get("prompt_tokens"),
                        output_tokens=usage.get("completion_tokens"),
                        cost=span["cost"],
                    )
            await asyncio.sleep(delay)
