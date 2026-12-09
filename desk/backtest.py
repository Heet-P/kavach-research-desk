"""Walk-forward backtest of the base-rate forecast on live NSE data.

    python -m desk.backtest

Prints, per stock and pooled, the Brier score of the 4-week "beats NIFTY 50" forecast against a
coin flip (always 50%, Brier 0.25). Only the quantitative base rate is backtested: the LLM judge's
adjustment depends on news of the day and cannot be replayed honestly.
"""

from __future__ import annotations

from . import data, quant


def run(px) -> dict:
    """{ticker: (brier, n, hit_rate)} plus a pooled "ALL" row. Brier/hit are None when there is
    not enough history for a single walk-forward forecast (e.g. a recent listing)."""

    def score(pairs):
        if not pairs:
            return (None, 0, None)
        hits = sum((p >= 0.5) == bool(y) for p, y in pairs)
        return (quant.brier(pairs), len(pairs), hits / len(pairs))

    rows, pooled = {}, []
    for t in data.UNIVERSE:
        pairs = quant.backtest(px[t], px["NIFTY"])
        pooled += pairs
        rows[t] = score(pairs)
    rows["ALL"] = score(pooled)
    return rows


if __name__ == "__main__":
    result = run(data.prices(list(data.UNIVERSE)))
    print(f"{'stock':<11}{'Brier':>8}{'coin flip':>11}{'forecasts':>11}{'direction hit rate':>20}")
    for t, (b, n, hit) in result.items():
        print(f"{t:<11}{b:>8.4f}{0.25:>11.4f}{n:>11}{hit:>20.1%}" if n else f"{t:<11}  not enough history")
