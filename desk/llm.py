"""Thin Gemini client: structured JSON output, retry on rate limits, token metering."""
from __future__ import annotations

import os
import threading
import time
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "gemini-3.5-flash"


class Gemini:
    def __init__(self, api_key: str, model: str | None = None):
        from google import genai  # imported lazily so tests and offline tools never need the SDK

        self._genai = genai
        self.client = genai.Client(api_key=api_key)
        self.model = model or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
        self.calls = self.tokens_in = self.tokens_out = 0
        self._lock = threading.Lock()  # agents run in parallel threads

    def json(self, system: str, prompt: str, schema: type[T]) -> T:
        from google.genai import errors, types

        cfg = types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                          response_schema=schema, temperature=0.2)
        for attempt in range(5):
            try:
                r = self.client.models.generate_content(model=self.model, contents=prompt, config=cfg)
                break
            except errors.APIError as e:
                # 429 = free-tier rate limit, 5xx = transient. Back off and retry; anything else is a real error.
                if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                    time.sleep(4 * 2 ** attempt)
                    continue
                raise
        with self._lock:
            u = r.usage_metadata
            self.calls += 1
            self.tokens_in += (u.prompt_token_count or 0) if u else 0
            self.tokens_out += (u.candidates_token_count or 0) if u else 0
        return r.parsed if isinstance(r.parsed, schema) else schema.model_validate_json(r.text)
