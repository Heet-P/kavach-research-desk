"""Paper trading for a session: risk-checked orders, the account view, and the desk's model portfolio."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from api import market
from api.schemas import Order
from api.sessions import Session
from desk import data, quant

SECTORS = {t: data.sector_of(t) for t in market.TICKERS}


def _drawdown(s: Session, prices: dict[str, float]) -> float:
    """Fall of the account from its highest value; also advances the high-water mark."""
    equity = s.cash + sum(q * prices[t] for t, (q, _) in s.holdings.items())
    s.peak = max(s.peak, equity)
    return 1 - equity / s.peak


def _rejection(s: Session, o: Order, prices: dict[str, float]) -> str | None:
    held = {t: int(h[0]) for t, h in s.holdings.items()}
    reason = quant.check_order(o.side, o.ticker, o.qty, prices, held, s.cash, SECTORS)
    drawdown = _drawdown(s, prices)
    if not reason and o.side == "BUY" and drawdown >= quant.MAX_DRAWDOWN:
        # circuit breaker: after a 15% fall from the peak, only risk-reducing sells are allowed
        reason = f"Trading halted: the account is {drawdown:.0%} below its peak (limit {quant.MAX_DRAWDOWN:.0%}). Only sells are allowed."
    return reason


def _fill(s: Session, o: Order, price: float) -> None:
    qty, avg = s.holdings.get(o.ticker, [0, 0.0])
    if o.side == "BUY":
        s.holdings[o.ticker] = [qty + o.qty, (qty * avg + o.qty * price) / (qty + o.qty)]
        s.cash -= o.qty * price
        return
    s.cash += o.qty * price
    if qty > o.qty:
        s.holdings[o.ticker] = [qty - o.qty, avg]
    else:
        s.holdings.pop(o.ticker)


def place(s: Session, o: Order) -> dict[str, Any]:
    """Fill a paper order at the last traded price, unless a risk limit rejects it. Every order is recorded."""
    prices = market.ltp()
    reason = _rejection(s, o, prices)
    if not reason:
        _fill(s, o, prices[o.ticker])
    record = {
        "id": len(s.orders) + 1,
        "time": datetime.now().isoformat(timespec="seconds"),
        "ticker": o.ticker,
        "side": o.side,
        "qty": o.qty,
        "price": prices[o.ticker],
        "status": "REJECTED" if reason else "FILLED",
        "reason": reason,
    }
    s.orders.append(record)
    return record


def account(s: Session) -> dict[str, Any]:
    """Cash, holdings with P&L, drawdown and halt state, and the order history (newest first)."""
    prices = market.ltp()
    rows = [
        {
            "ticker": t,
            "name": data.name_of(t),
            "qty": q,
            "avg": a,
            "ltp": prices[t],
            "value": q * prices[t],
            "pnl": q * (prices[t] - a),
            "pnl_pct": prices[t] / a - 1,
        }
        for t, (q, a) in s.holdings.items()
    ]
    equity = s.cash + sum(q * prices[t] for t, (q, _) in s.holdings.items())
    drawdown = 1 - equity / max(s.peak, equity)
    return {
        "cash": s.cash,
        "invested": equity - s.cash,
        "equity": equity,
        "pnl": equity - quant.CAPITAL,
        "drawdown": drawdown,
        "halted": drawdown >= quant.MAX_DRAWDOWN,
        "holdings": rows,
        "orders": s.orders[::-1],
    }


def model_portfolio(s: Session) -> dict[str, Any]:
    """The desk's risk-managed portfolio from this session's forecasts (base rates where not yet analysed)."""
    st = market.stats()
    probs, basis = {}, {}
    for t in market.TICKERS:
        latest = s.latest(t)
        probs[t], basis[t] = (latest.probability, "desk") if latest else (st["p0"][t], "base rate")
    p = quant.build_portfolio(probs, st["vol"], SECTORS, st["beta"], st["rets"])
    last = market.ltp()
    return {
        "capital": quant.CAPITAL,
        "limits": {
            "position": quant.MAX_POSITION,
            "sector": quant.MAX_SECTOR,
            "gross": quant.MAX_GROSS,
            "drawdown": quant.MAX_DRAWDOWN,
            "entry": quant.MIN_EDGE_P,
        },
        "rows": [
            {
                "ticker": t,
                "name": data.name_of(t),
                "sector": SECTORS[t],
                "probability": probs[t],
                "basis": basis[t],
                "weight": p.weights.get(t, 0.0),
                "shares": int(p.weights.get(t, 0.0) * quant.CAPITAL // last[t]),
                "price": last[t],
                "vol": st["vol"][t],
                "beta": st["beta"][t],
            }
            for t in market.TICKERS
        ],
        "cash": p.cash,
        "scale": p.scale,
        "notes": p.notes,
        "stress": [{"scenario": k, "pnl": v} for k, v in p.stress.items()],
        "ledger": s.ledger,
    }
