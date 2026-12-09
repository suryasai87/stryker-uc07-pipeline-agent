"""Chat completions on Databricks Model Serving (OpenAI-compatible ``/serving-endpoints/<name>/invocations``).

Client timeout 90 s, one retry on 429 / 5xx / timeout. Tools are OpenAI function tools; Claude endpoints return
``tool_calls`` with ``content`` possibly null.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from backend.core.config import get_settings, workspace_client
from backend.core.errors import UpstreamUnavailable

log = logging.getLogger("uc07.llm")


def chat(messages: list[dict], tools: list[dict] | None = None, max_tokens: int = 2400, endpoint: str | None = None,
         temperature: float | None = None, tool_choice: Any = None) -> dict:
    """``temperature`` is only sent when given: Claude 5 endpoints reject it."""
    ep = endpoint or get_settings().llm_endpoint
    body: dict[str, Any] = {"messages": messages, "max_tokens": max_tokens}
    if temperature is not None:
        body["temperature"] = temperature
    if tools:
        body["tools"] = tools
        if tool_choice:
            body["tool_choice"] = tool_choice
    last: Exception | None = None
    for attempt in range(2):
        t0 = time.perf_counter()
        try:
            res = workspace_client().api_client.do("POST", f"/serving-endpoints/{ep}/invocations", body=body,
                                                   headers={"Content-Type": "application/json"})
            if not isinstance(res, dict) or not res.get("choices"):
                raise UpstreamUnavailable(f"model {ep} returned no choices")
            msg = dict(res["choices"][0].get("message") or {})
            content = msg.get("content")
            if isinstance(content, list):          # content blocks -> text (reasoning blocks are dropped)
                msg["content"] = "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") in (None, "text"))
            return {"message": msg, "finish_reason": res["choices"][0].get("finish_reason"), "usage": res.get("usage") or {},
                    "latency_ms": int((time.perf_counter() - t0) * 1000), "model": res.get("model", ep)}
        except UpstreamUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            last = exc
            text = str(exc)
            retryable = any(k in text for k in ("429", "500", "502", "503", "504", "timed out", "Timeout", "RESOURCE_EXHAUSTED", "TEMPORARILY"))
            log.warning("llm call failed (attempt %s): %s", attempt + 1, text[:200])
            if not retryable or attempt:
                break
            time.sleep(2.0)
    raise UpstreamUnavailable(f"model endpoint {ep} unavailable: {type(last).__name__}: {str(last)[:200]}")


def parse_args(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {"_value": v}
    except json.JSONDecodeError:
        return {"_unparseable": raw[:500]}
