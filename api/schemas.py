"""Validated request bodies. Unknown fields are rejected: they are either a client bug or a probe."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Spelled out so the type checker and the OpenAPI docs both see the exact allowed values.
# tests/test_server.py asserts this list always matches desk.data.UNIVERSE.
Ticker = Literal[
    "HDFCBANK", "ICICIBANK", "SBIN", "BAJFINANCE", "TCS", "INFY", "HINDUNILVR", "ITC", "RELIANCE", "MARUTI", "SUNPHARMA", "DLF"
]
Target = Ticker | Literal["MACRO"]  # a feed item is about one stock, or about the whole market
ChartRange = Literal["1M", "3M", "6M", "1Y", "2Y"]


class FeedItem(BaseModel):
    """A news item, rumour or document added to the live feed."""

    model_config = ConfigDict(extra="forbid")

    ticker: Target
    title: str = Field("", max_length=300)
    text: str = Field("", max_length=20_000)
    source: str = Field("", max_length=120)
    url: str = Field("", max_length=500)


class Order(BaseModel):
    """A paper order. The price is always the last traded price, never client-supplied."""

    model_config = ConfigDict(extra="forbid")

    ticker: Ticker
    side: Literal["BUY", "SELL"]
    qty: int = Field(gt=0, le=100_000)
