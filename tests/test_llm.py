"""Gemini client behaviour with a fake SDK client: retries, Judge fallback, budget cap, model discovery."""

import threading
from datetime import date
from types import SimpleNamespace

import pytest
from google.genai import errors

from desk import llm as llm_mod
from desk.llm import BudgetExceeded, Gemini, newest
from desk.models import GuardCheck

OK = GuardCheck(instructs_ai=False, promotional_hype=False, material_claim="")


class FakeModels:
    def __init__(self, script):
        self.script, self.seen = list(script), []

    def generate_content(self, model, contents, config):
        self.seen.append(model)
        step = self.script.pop(0)
        if isinstance(step, int):
            raise errors.APIError(step, {"error": {"code": step, "message": "fake", "status": "X"}})
        return SimpleNamespace(
            parsed=OK, text=OK.model_dump_json(), usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5)
        )


def client_with(script, cap=100):
    g = Gemini.__new__(Gemini)  # skip network discovery
    g.client = SimpleNamespace(models=FakeModels(script))
    g.models = {"fast": "flash-x", "smart": "pro-x"}
    g.calls = g.tokens_in = g.tokens_out = 0
    g._lock, g.daily_cap, g._day, g._today = threading.Lock(), cap, date.today(), 0
    return g


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)


def test_rate_limit_is_retried_then_succeeds_and_meters_tokens():
    g = client_with([429, 503, "ok"])
    assert g.json("s", "p", GuardCheck) == OK
    assert g.calls == 1 and g.tokens_in == 10 and g.tokens_out == 5


def test_retired_judge_model_falls_back_to_fast_model_permanently():
    g = client_with([404, "ok", "ok"])
    assert g.json("s", "p", GuardCheck, tier="smart") == OK
    assert g.client.models.seen == ["pro-x", "flash-x"] and g.models["smart"] == "flash-x"
    g.json("s", "p", GuardCheck, tier="smart")
    assert g.client.models.seen[-1] == "flash-x"  # no wasted call on the dead model next time


def test_non_retryable_error_surfaces():
    with pytest.raises(errors.APIError):
        client_with([400]).json("s", "p", GuardCheck)


def test_daily_budget_counts_every_call():
    g = client_with(["ok", "ok"], cap=2)
    g.json("s", "p", GuardCheck)
    g.json("s", "p", GuardCheck)
    with pytest.raises(BudgetExceeded):
        g.json("s", "p", GuardCheck)


def test_newest_model_discovery():
    names = ["gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-3.5-flash-image", "gemini-2.5-pro"]
    assert newest(names, "flash") == "gemini-3.8-flash"
    assert newest(names, "pro") == "gemini-2.5-pro"
    assert newest(["gemma-4"], "pro") is None
