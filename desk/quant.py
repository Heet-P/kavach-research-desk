"""Deterministic maths: forecast calibration, position sizing, risk limits, stress tests.

The LLM never sizes positions and never picks a probability from thin air:
  p_final = sigmoid( logit(base_rate) + clamp(llm_adjustment, -0.8, 0.8) ), clipped to [0.10, 0.90]
where base_rate is the empirical frequency of this stock beating NIFTY 50 over
20-trading-day windows, shrunk toward 50% by the number of independent windows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

HORIZON = 20
PRIOR = 40  # Beta(PRIOR, PRIOR) shrinkage of the historical base rate toward 50%; see base_rate()
MAX_ADJ = 0.8  # caps the LLM's influence at roughly +/-19 percentage points from a 50% prior
P_FLOOR, P_CAP = 0.10, 0.90  # no forecast is ever more than 90% confident

# Risk limits (paper portfolio)
CAPITAL = 1_000_000  # Rs 10 lakh notional
MAX_POSITION = 0.10
MAX_SECTOR = 0.25
MAX_GROSS = 0.90  # always keep >=10% cash
MAX_DRAWDOWN = 0.15  # no stress scenario or historical replay may lose more than this
MIN_EDGE_P = 0.55  # only hold names we think beat the index with >=55% probability

# Sector moves for a +50bp surprise RBI repo hike. ponytail: hand-set, documented
# assumptions (rate-sensitive lenders/realty hit hardest, IT/pharma insulated);
# upgrade path: regress sector returns on past MPC surprise days.
RATE_SHOCK = {
    "Banks": -0.04,
    "NBFC": -0.08,
    "Realty": -0.10,
    "Auto": -0.05,
    "FMCG": -0.02,
    "Energy": -0.03,
    "IT": 0.0,
    "Pharma": -0.01,
    "Other": -0.04,
}


def logit(p: float) -> float:
    return math.log(p / (1 - p))


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def base_rate(stock: pd.Series, bench: pd.Series, horizon: int = HORIZON) -> float:
    """P(stock beats benchmark over `horizon` days), empirical, shrunk to 0.5 by sample size."""
    df = pd.concat([stock, bench], axis=1).dropna()
    rel = (df.iloc[:, 0].pct_change(horizon) - df.iloc[:, 1].pct_change(horizon)).dropna()
    if rel.empty:
        return 0.5
    n_eff = len(rel) / horizon  # overlapping windows are not independent
    wins = (rel > 0).mean() * n_eff
    # Beta(40,40) prior: strong pull to 50%. Chosen from the walk-forward backtest (desk/backtest.py):
    # on 5y of NSE data, past outperformance frequency had ~no 4-week predictive power (Brier rose
    # from 0.2505 to 0.2533 as the prior was weakened to Beta(5,5)). So history only tilts the prior;
    # any real edge has to come from verified evidence via the judge.
    return float((wins + PRIOR) / (n_eff + 2 * PRIOR))


def backtest(stock: pd.Series, bench: pd.Series, horizon: int = HORIZON, lookback: int = 504) -> list[tuple[float, int]]:
    """Walk-forward test of the base-rate forecast: [(predicted P(outperform), actual 0/1), ...].

    At each decision date t (stepping by `horizon`, so outcomes never overlap), the model sees
    only windows that had fully matured by t - no look-ahead - predicts the next `horizon` days,
    and is scored against what actually happened.
    """
    df = pd.concat([stock, bench], axis=1).dropna()
    s, b = df.iloc[:, 0].to_numpy(), df.iloc[:, 1].to_numpy()
    out = []
    for t in range(lookback + horizon, len(df) - horizon, horizon):
        past = slice(t - lookback, t + 1)  # prices up to and including t only
        p = base_rate(pd.Series(s[past]), pd.Series(b[past]), horizon)
        actual = int(s[t + horizon] / s[t] - b[t + horizon] / b[t] > 0)
        out.append((p, actual))
    return out


def brier(pairs: list[tuple[float, int]]) -> float:
    """Mean squared error of probability forecasts. 0 is perfect, 0.25 is an always-50% coin flip."""
    return float(np.mean([(p - y) ** 2 for p, y in pairs])) if pairs else float("nan")


def final_probability(p0: float, adjustment: float) -> float:
    adj = max(-MAX_ADJ, min(MAX_ADJ, adjustment))
    return min(P_CAP, max(P_FLOOR, sigmoid(logit(p0) + adj)))


@dataclass
class Portfolio:
    weights: dict[str, float]
    stress: dict[str, float]  # scenario -> portfolio return
    scale: float  # gross-exposure multiplier applied to satisfy the drawdown limit
    notes: list[str] = field(default_factory=list)

    @property
    def cash(self) -> float:
        return 1 - sum(self.weights.values())


def _apply_sector_cap(w: dict[str, float], sectors: dict[str, str]) -> dict[str, float]:
    out = dict(w)
    for sec in set(sectors.values()):
        names = [t for t in out if sectors[t] == sec]
        total = sum(out[t] for t in names)
        if total > MAX_SECTOR:
            for t in names:
                out[t] *= MAX_SECTOR / total
    return out


def stress_returns(w: dict[str, float], sectors: dict[str, str], betas: dict[str, float], rets: pd.DataFrame) -> dict[str, float]:
    if not w:
        return {}
    biggest = max(w, key=w.__getitem__)
    port = (rets[list(w)] * pd.Series(w)).sum(axis=1)
    wealth = (1 + port).cumprod()
    return {
        "Market falls 10% (beta-scaled)": sum(wt * betas.get(t, 1.0) * -0.10 for t, wt in w.items()),
        "Surprise +50bp RBI rate hike": sum(wt * RATE_SHOCK.get(sectors[t], -0.04) for t, wt in w.items()),
        f"{biggest} gaps down 30%": w[biggest] * -0.30,
        "Worst 20-day window (last 2y replay)": float((wealth / wealth.shift(HORIZON) - 1).min()),
        "Max drawdown (last 2y replay)": float((wealth / wealth.cummax() - 1).min()),
    }


def _capped_weights(raw: dict[str, float], sectors: dict[str, str]) -> dict[str, float]:
    """Scale raw scores to MAX_GROSS, then apply the position and sector caps. Excess goes to cash."""
    total = sum(raw.values())
    weights = {t: min(v / total * MAX_GROSS, MAX_POSITION) for t, v in raw.items()}
    return _apply_sector_cap(weights, sectors)


def _fit_drawdown(
    w: dict[str, float], sectors: dict[str, str], betas: dict[str, float], rets: pd.DataFrame
) -> tuple[dict[str, float], dict[str, float], float]:
    """Scale exposure down until every stress scenario loses at most MAX_DRAWDOWN.

    Loss is roughly linear in exposure; we loop because compounding in the historical replay makes it inexact.
    """
    stress, scale = stress_returns(w, sectors, betas, rets), 1.0
    while min(stress.values()) < -MAX_DRAWDOWN:
        step = MAX_DRAWDOWN / -min(stress.values()) * 0.98  # small buffer: sit strictly inside the limit
        scale *= step
        w = {t: v * step for t, v in w.items()}
        stress = stress_returns(w, sectors, betas, rets)
    return w, stress, scale


def build_portfolio(
    probs: dict[str, float], vols: dict[str, float], sectors: dict[str, str], betas: dict[str, float], rets: pd.DataFrame
) -> Portfolio:
    """Edge-over-volatility sizing, then position, sector and gross caps, then scale down until every
    stress scenario stays inside MAX_DRAWDOWN."""
    notes = []
    skipped = sorted(t for t, p in probs.items() if p < MIN_EDGE_P)
    if skipped:
        notes.append(f"Not held (forecast below {MIN_EDGE_P:.0%}): {', '.join(skipped)}")
    raw = {t: (p - 0.5) / max(vols[t], 0.05) for t, p in probs.items() if p >= MIN_EDGE_P}
    if not raw:
        return Portfolio({}, {}, 1.0, [*notes, "No name clears the edge threshold: 100% cash."])
    w, stress, scale = _fit_drawdown(_capped_weights(raw, sectors), sectors, betas, rets)
    if scale < 1:
        notes.append(f"Exposure scaled to {scale:.0%} so the worst scenario stays inside the {MAX_DRAWDOWN:.0%} drawdown limit.")
    return Portfolio({t: round(v, 4) for t, v in w.items()}, stress, scale, notes)


def _buy_violation(
    ticker: str, qty: int, prices: dict[str, float], holdings: dict[str, int], cash: float, sectors: dict[str, str]
) -> str | None:
    """The first risk limit a buy would break, or None. Limits are measured against total account value."""
    value = qty * prices[ticker]
    equity = cash + sum(q * prices[t] for t, q in holdings.items())
    after = {**holdings, ticker: holdings.get(ticker, 0) + qty}
    if cash - value < 0:
        return f"Not enough paper cash: this order needs Rs {value:,.0f}, you have Rs {cash:,.0f}."
    if cash - value < (1 - MAX_GROSS) * equity:
        return f"Keeps less than {1 - MAX_GROSS:.0%} of the account in cash."
    if after[ticker] * prices[ticker] > MAX_POSITION * equity:
        room = max(0, int((MAX_POSITION * equity - holdings.get(ticker, 0) * prices[ticker]) // prices[ticker]))
        return f"{ticker} would exceed {MAX_POSITION:.0%} of the account. Max you can buy now: {room} shares."
    sector = sectors[ticker]
    if sum(q * prices[t] for t, q in after.items() if sectors[t] == sector) > MAX_SECTOR * equity:
        return f"{sector} sector would exceed {MAX_SECTOR:.0%} of the account."
    return None


def check_order(
    side: str, ticker: str, qty: int, prices: dict[str, float], holdings: dict[str, int], cash: float, sectors: dict[str, str]
) -> str | None:
    """Pre-trade risk check for a paper order. None = allowed, else the reason it is rejected.
    Same limits as the model portfolio, so a user cannot trade their way past the desk's risk rules."""
    if qty <= 0:
        return "Quantity must be at least 1."
    if side == "SELL":
        held = holdings.get(ticker, 0)
        return None if qty <= held else "You can only sell shares you hold (no short selling in paper trading)."
    return _buy_violation(ticker, qty, prices, holdings, cash, sectors)
