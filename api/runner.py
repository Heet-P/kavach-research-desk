"""Runs the research desk for the API: the shared LLM client, concurrency and spend limits, result reuse,
and the Server-Sent Events stream that shows the debate as it happens."""

from __future__ import annotations

import json
import os
import queue
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

from api import market
from api.sessions import Session
from desk import data
from desk.agents import Analysis, analyse
from desk.llm import BudgetExceeded, Gemini

MAX_CONCURRENT_RUNS = 4  # protects the API quota when several judges press "Run" at once
MAX_REUSED = 200
SLOT_WAIT_S = 120

_llm: Gemini | None = None
_llm_lock = threading.Lock()
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)
REUSE: dict[tuple[str, frozenset[str]], Analysis] = {}  # (ticker, usable doc ids) -> analysis, oldest first
_reuse_lock = threading.Lock()


def llm() -> Gemini | None:
    """The shared Gemini client, created on first use; None when no GEMINI_API_KEY is configured."""
    global _llm
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        return None
    with _llm_lock:
        if _llm is None:
            _llm = Gemini(key)
    return _llm


def meter() -> dict[str, Any] | None:
    """Calls and tokens spent by this server, for the cost meter in the header."""
    m = llm()
    return {"calls": m.calls, "tokens": m.tokens_in + m.tokens_out, "models": m.models} if m else None


def analysis_json(a: Analysis, prev: Analysis | None) -> dict[str, Any]:
    return {
        "ticker": a.ticker,
        "created": a.created,
        "base_rate": a.base_rate,
        "probability": a.probability,
        "headline": a.headline,
        "previous_probability": prev.probability if prev else None,
        "verdict": a.verdict.model_dump(),
        "explainer": a.explainer.model_dump(),
        "debate": {r: [x.model_dump() for x in args] for r, args in a.debate.items()},
        "rejected": [{"agent": who, "statement": c.statement, "reason": why} for who, c, why in a.rejected],
        "suspicious": sorted(a.suspicious),
        "guardrail_hits": a.guardrail_hits,
        "docs": {d.id: d.model_dump() for d in a.used + a.excluded},
    }


def _ledger_entry(a: Analysis, ticker: str, p0: float) -> dict[str, Any]:
    """A forecast commitment with the prices at the time, so it can be scored when it resolves in 4 weeks."""
    px = market.prices()
    return {
        "made": a.created,
        "ticker": ticker,
        "forecast": a.headline,
        "p_outperform": round(a.probability, 3),
        "base_rate": round(p0, 3),
        "price_at": round(float(px[ticker].iloc[-1]), 2),
        "nifty_at": round(float(px["NIFTY"].iloc[-1]), 2),
        "resolves": (datetime.now() + timedelta(days=28)).strftime("%Y-%m-%d"),
    }


def _analyse_or_reuse(s: Session, ticker: str, model: Gemini, emit: Any) -> tuple[Analysis, float]:
    """Same stock and same usable evidence give the same answer: reuse it instead of paying for 8 new LLM calls."""
    p0 = market.stats()["p0"][ticker]
    docs = s.feed(ticker)
    key = (ticker, frozenset(d.id for d in docs if d.status == "ok"))
    with _reuse_lock:
        cached = REUSE.get(key)
    if cached is not None:
        emit({"type": "reused"})
        return cached, p0
    a = analyse(ticker, data.name_of(ticker), docs, p0, model, previous=s.latest(ticker), emit=emit)
    with _reuse_lock:
        REUSE[key] = a
        while len(REUSE) > MAX_REUSED:
            REUSE.pop(next(iter(REUSE)))
    return a, p0


def _work(s: Session, ticker: str, model: Gemini, events: queue.Queue[dict[str, Any] | None]) -> None:
    """Background worker: run the desk, store the result in the session, and always close the stream."""
    if not _slots.acquire(timeout=SLOT_WAIT_S):
        events.put({"type": "error", "message": "The desk is busy with other analyses. Try again in a minute."})
        events.put(None)
        return
    try:
        prev = s.latest(ticker)
        a, p0 = _analyse_or_reuse(s, ticker, model, events.put)
        s.history.setdefault(ticker, []).append(a)
        s.ledger.append(_ledger_entry(a, ticker, p0))
        events.put({"type": "done", "analysis": analysis_json(a, prev), "meter": meter()})
    except BudgetExceeded as exc:
        events.put({"type": "error", "message": f"{exc} The feed, firewall, drill and portfolio still work."})
    except Exception as exc:  # surface a readable error to the UI instead of a dead stream
        events.put({"type": "error", "message": f"Analysis failed: {type(exc).__name__}: {str(exc)[:200]}"})
    finally:
        _slots.release()
        events.put(None)


def stream(s: Session, ticker: str, model: Gemini) -> Iterator[str]:
    """Start the desk in the background and yield its progress as Server-Sent Events."""
    events: queue.Queue[dict[str, Any] | None] = queue.Queue()
    threading.Thread(target=_work, args=(s, ticker, model, events), daemon=True).start()
    while (event := events.get()) is not None:
        yield f"data: {json.dumps(event)}\n\n"
