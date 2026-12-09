"""Per-browser session state. Each judge's feed, analyses and paper account are isolated from everyone else's."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import Depends, Header

from api import market
from desk import quant
from desk.agents import Analysis
from desk.models import Doc

MAX_SESSIONS = 500  # least-recently-used sessions are evicted beyond this


@dataclass
class Session:
    user_docs: list[Doc] = field(default_factory=list)  # items this session added, already firewalled
    history: dict[str, list[Analysis]] = field(default_factory=dict)  # ticker -> analyses, newest last
    ledger: list[dict[str, Any]] = field(default_factory=list)  # forecast commitments, scored when they resolve
    cash: float = quant.CAPITAL
    holdings: dict[str, list[float]] = field(default_factory=dict)  # ticker -> [qty, average price]
    orders: list[dict[str, Any]] = field(default_factory=list)
    peak: float = quant.CAPITAL  # highest account value seen, for the drawdown halt

    def feed(self, ticker: str) -> list[Doc]:
        """Live evidence for a stock plus this session's own items for it and for the whole market."""
        return market.base_docs(ticker) + [d for d in self.user_docs if d.ticker in (ticker, "MACRO")]

    def latest(self, ticker: str) -> Analysis | None:
        runs = self.history.get(ticker)
        return runs[-1] if runs else None


SESSIONS: OrderedDict[str, Session] = OrderedDict()


def session(x_session: Annotated[str, Header(pattern=r"^[A-Za-z0-9-]{8,64}$")]) -> Session:
    """FastAPI dependency: the caller's session, created on first use and kept in LRU order."""
    s = SESSIONS.pop(x_session, None) or Session()
    SESSIONS[x_session] = s
    while len(SESSIONS) > MAX_SESSIONS:
        SESSIONS.popitem(last=False)
    return s


SessionDep = Annotated[Session, Depends(session)]
