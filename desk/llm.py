"""Thin Gemini client: structured JSON output, two model tiers, retry on rate limits, token metering.

Tiers:
  fast  - newest Gemini Flash: the 6 debate calls, explainer and firewall check (cheap, parallel)
  smart - the Judge. Newest Gemini Pro if this key can use it, else it falls back to the fast model
          (gemini-2.5-pro is retired for new keys); set GEMINI_JUDGE_MODEL to pick a stronger reasoner
A per-day call cap (MAX_LLM_CALLS_PER_DAY, default 300) stops a public link from draining credit.
Model ids are discovered from the API at startup (newest stable wins), so nothing breaks when
Google ships a new version. GEMINI_MODEL / GEMINI_JUDGE_MODEL override discovery.
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import date
from typing import Any, Literal, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)
Tier = Literal["fast", "smart"]

FALLBACK = {"fast": "gemini-2.5-flash", "smart": "gemini-2.5-pro"}
RETRYABLE = frozenset({429, 500, 502, 503, 504})  # rate limit and transient server errors
UNAVAILABLE = frozenset({403, 404})  # model retired or not enabled for this key
MAX_ATTEMPTS = 5


class BudgetExceeded(RuntimeError):
    """Raised instead of calling the API once the daily call cap is used up."""


def newest(names: list[str], family: str) -> str | None:
    """Pick the highest-versioned stable `gemini-X.Y-<family>` id, e.g. gemini-3.5-pro over gemini-2.5-pro."""
    pat = re.compile(rf"^gemini-(\d+(?:\.\d+)?)-{family}$")  # exact family: excludes -lite, -preview, -tts, -image
    found = [(float(m.group(1)), n) for n in names if (m := pat.match(n))]
    return max(found)[1] if found else None


class Gemini:
    """Gemini client used by the agents. Thread-safe: the three debaters call it in parallel."""

    def __init__(self, api_key: str):
        from google import genai  # lazy: tests and offline tools never import the SDK

        self.client = genai.Client(api_key=api_key)
        self.models = self._discover()
        self.calls = self.tokens_in = self.tokens_out = 0
        self._lock = threading.Lock()
        self.daily_cap = int(os.getenv("MAX_LLM_CALLS_PER_DAY", "300"))
        self._day, self._today = date.today(), 0

    def _discover(self) -> dict[str, str]:
        try:
            names = [
                (m.name or "").removeprefix("models/")
                for m in self.client.models.list()
                if "generateContent" in (m.supported_actions or [])
            ]
        except Exception:  # listing is a convenience; fall back to known-good ids
            names = []
        return {
            "fast": os.getenv("GEMINI_MODEL") or newest(names, "flash") or FALLBACK["fast"],
            "smart": os.getenv("GEMINI_JUDGE_MODEL") or newest(names, "pro") or FALLBACK["smart"],
        }

    def _reserve_call(self) -> None:
        """Count the call against today's cap before making it, so parallel agents cannot overshoot."""
        with self._lock:
            if self._day != date.today():
                self._day, self._today = date.today(), 0
            if self._today >= self.daily_cap:
                raise BudgetExceeded(f"Daily AI budget of {self.daily_cap} calls reached. It resets at midnight.")
            self._today += 1

    def _generate(self, prompt: str, cfg: Any, tier: Tier) -> Any:
        """Call the model, retrying transient errors with exponential back-off.

        A judge model that is retired or not enabled for this key is replaced by the fast model for
        good, so one unavailable model never fails every analysis at its final step.
        """
        from google.genai import errors

        model = self.models[tier]
        for attempt in range(MAX_ATTEMPTS):
            try:
                return self.client.models.generate_content(model=model, contents=prompt, config=cfg)
            except errors.APIError as e:
                if e.code in UNAVAILABLE and tier == "smart" and model != self.models["fast"]:
                    self.models["smart"] = model = self.models["fast"]
                    continue
                if e.code not in RETRYABLE or attempt == MAX_ATTEMPTS - 1:
                    raise
                if e.code == 429 and tier == "smart":
                    model = self.models["fast"]  # the stronger model is over quota: degrade instead of failing
                time.sleep(3 * 2**attempt)
        raise RuntimeError("unreachable: the retry loop always returns or raises")

    def _meter(self, response: Any) -> None:
        usage = response.usage_metadata
        with self._lock:
            self.calls += 1
            self.tokens_in += (usage.prompt_token_count or 0) if usage else 0
            self.tokens_out += (usage.candidates_token_count or 0) if usage else 0

    def json(self, system: str, prompt: str, schema: type[T], tier: Tier = "fast") -> T:
        """Structured call: the response is forced to match `schema` (Gemini response_schema) and validated."""
        from google.genai import types

        cfg = types.GenerateContentConfig(
            system_instruction=system, response_mime_type="application/json", response_schema=schema, temperature=0.2
        )
        self._reserve_call()
        response = self._generate(prompt, cfg, tier)
        self._meter(response)
        if isinstance(response.parsed, schema):
            return response.parsed
        return schema.model_validate_json(response.text or "{}")
