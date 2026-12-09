"""Market data access for the API: a small TTL cache over live prices, per-stock evidence, quotes and charts."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from desk import backtest, data, guard, quant
from desk.models import Doc

log = logging.getLogger("kavach.market")

TICKERS = list(data.UNIVERSE)
TTL = 900  # live data refreshes every 15 minutes
RANGES = {"1M": 21, "3M": 63, "6M": 126, "1Y": 252, "2Y": 504}  # chart range -> trading days

_cache: dict[Any, tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def cached[V](key: Any, ttl: float, fn: Callable[[], V]) -> V:
    """Return a fresh cached value or compute it. Concurrent misses may compute twice; harmless for idempotent reads."""
    with _cache_lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (time.time(), value)
    return value


def prices() -> pd.DataFrame:
    """Daily closes for the universe plus NIFTY 50."""
    return cached("prices", TTL, lambda: data.prices(TICKERS))


def stats() -> dict[str, Any]:
    """Per-stock base rates, volatility, beta, daily returns and the walk-forward backtest."""

    def compute() -> dict[str, Any]:
        px = prices()
        rets = px.pct_change().dropna(how="all").fillna(0)
        yr = rets.iloc[-252:]
        return {
            "p0": {t: quant.base_rate(px[t], px["NIFTY"]) for t in TICKERS},
            "vol": {t: float(yr[t].std() * np.sqrt(252)) for t in TICKERS},
            "beta": {t: float(np.cov(yr[t], yr["NIFTY"])[0, 1] / yr["NIFTY"].var()) for t in TICKERS},
            "rets": rets[TICKERS],
            "backtest": backtest.run(px),
        }

    return cached("stats", TTL, compute)


def base_docs(ticker: str) -> list[Doc]:
    """All live evidence for one stock. Every external item passes the firewall, official ones included."""

    def build() -> list[Doc]:
        px = prices()
        docs = [data.market_doc(ticker, px), data.macro_doc(px)]
        if f := data.fundamentals_doc(ticker):
            docs.append(f)
        external = data.filing_docs(ticker, data.feed("NSE")) + data.rbi_docs() + data.media_docs(ticker) + data.news_docs(ticker)
        external = list({d.id: d for d in external}.values())  # the same story from two feeds is one doc
        docs += [guard.evaluate(d, external, company=data.name_of(ticker)) for d in external]
        if s := data.sentiment_doc(ticker, docs):  # tone is computed only over items the firewall let through
            docs.append(s)
        return docs

    return cached(("docs", ticker), TTL, build)


def ltp() -> dict[str, float]:
    """Last traded (closing) price per stock: the fill price for paper orders."""
    last = prices().iloc[-1]
    return {t: float(last[t]) for t in TICKERS}


def quote(series: pd.Series) -> dict[str, float] | None:
    """Last price and day change, or None when there are not two valid closes yet."""
    s = series.dropna()
    if len(s) < 2:
        return None
    last, prev = float(s.iloc[-1]), float(s.iloc[-2])
    return {"ltp": last, "chg": last - prev, "pct": last / prev - 1}


def indices() -> list[dict[str, Any]]:
    """Headline indices for the market bar. Optional: a Yahoo hiccup must never break the page."""
    try:
        idx = cached("indices", TTL, data.index_closes)
    except Exception as exc:
        log.warning("index quotes unavailable: %s", exc)
        return []
    return [{"name": n, **q} for n in data.INDICES if n in idx and (q := quote(idx[n]))]


def quotes() -> dict[str, Any]:
    """Indices and the watchlist: last price and day change for every stock."""
    px = prices()
    return {
        "as_of": px.index[-1].strftime("%Y-%m-%d"),
        "indices": indices(),
        "stocks": [
            {"ticker": t, "name": data.name_of(t), "sector": data.sector_of(t), **q} for t in TICKERS if (q := quote(px[t]))
        ],
    }


def _days(index: pd.Index) -> list[str]:
    """ISO dates for a DatetimeIndex, the time format the chart library expects."""
    return list(pd.DatetimeIndex(index).strftime("%Y-%m-%d"))


def chart(ticker: str, period: str) -> dict[str, list[dict[str, Any]]]:
    """Candles plus 50/200-day averages. Averages use the full history first, so the start of a range is correct."""
    df = cached(("ohlc", ticker), TTL, lambda: data.ohlc(ticker))
    ma50, ma200 = df["Close"].rolling(50).mean(), df["Close"].rolling(200).mean()
    view = df.iloc[-RANGES[period] :]

    def line(series: pd.Series) -> list[dict[str, Any]]:
        points = series.loc[view.index].dropna()
        return [{"time": day, "value": float(v)} for day, v in zip(_days(points.index), points, strict=True)]

    return {
        "candles": [
            {"time": day, "open": r.Open, "high": r.High, "low": r.Low, "close": r.Close, "volume": r.Volume}
            for day, r in zip(_days(view.index), view.itertuples(), strict=True)
        ],
        "ma50": line(ma50),
        "ma200": line(ma200),
    }
