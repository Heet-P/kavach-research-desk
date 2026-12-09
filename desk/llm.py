"""Thin Gemini client: structured JSON output, two model tiers, retry on rate limits, token metering.

Tiers:
  fast  - newest Gemini Flash: the 6 debate calls, explainer and firewall check (cheap, parallel)
  smart - newest Gemini Pro:   the Judge, the one call where reasoning quality decides the forecast
Model ids are discovered from the API at startup (newest stable wins), so nothing breaks when
Google ships a new version. GEMINI_MODEL / GEMINI_JUDGE_MODEL override discovery.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Literal, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)
Tier = Literal["fast", "smart"]

FALLBACK = {"fast": "gemini-2.5-flash", "smart": "gemini-2.5-pro"}


def newest(names: list[str], family: str) -> str | None:
    """Pick the highest-versioned stable `gemini-X.Y-<family>` id, e.g. gemini-3.5-pro over gemini-2.5-pro."""
    pat = re.compile(rf"^gemini-(\d+(?:\.\d+)?)-{family}$")  # exact family: excludes -lite, -preview, -tts, -image
    found = [(float(m.group(1)), n) for n in names if (m := pat.match(n))]
    return max(found)[1] if found else None


class Gemini:
    def __init__(self, api_key: str):
        from google import genai  # lazy: tests and offline tools never import the SDK

        self.client = genai.Client(api_key=api_key)
        self.models = self._discover()
        self.calls = self.tokens_in = self.tokens_out = 0
        self._lock = threading.Lock()  # agents call from parallel threads

    def _discover(self) -> dict[str, str]:
        try:
            names = [m.name.removeprefix("models/") for m in self.client.models.list()
                     if "generateContent" in (m.supported_actions or [])]
        except Exception:  # listing is a convenience; fall back to known-good ids
            names = []
        return {"fast": os.getenv("GEMINI_MODEL") or newest(names, "flash") or FALLBACK["fast"],
                "smart": os.getenv("GEMINI_JUDGE_MODEL") or newest(names, "pro") or FALLBACK["smart"]}

    def json(self, system: str, prompt: str, schema: type[T], tier: Tier = "fast") -> T:
        from google.genai import errors, types

        cfg = types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                          response_schema=schema, temperature=0.2)
        model = self.models[tier]
        for attempt in range(5):
            try:
                r = self.client.models.generate_content(model=model, contents=prompt, config=cfg)
                break
            except errors.APIError as e:
                # 429 = rate limit, 5xx = transient: back off. Pro over quota -> degrade to Flash, don't fail.
                if e.code == 429 and tier == "smart" and attempt >= 1:
                    model = self.models["fast"]
                if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                    time.sleep(3 * 2 ** attempt)
                    continue
                raise
        with self._lock:
            u = r.usage_metadata
            self.calls += 1
            self.tokens_in += (u.prompt_token_count or 0) if u else 0
            self.tokens_out += (u.candidates_token_count or 0) if u else 0
        return r.parsed if isinstance(r.parsed, schema) else schema.model_validate_json(r.text)
