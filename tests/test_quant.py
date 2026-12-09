import numpy as np
import pandas as pd

from desk import quant


def _rets(tickers, n=500, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.normal(0.0005, 0.02, (n, len(tickers))), columns=tickers)


def test_base_rate_bounded_and_shrunk():
    idx = pd.date_range("2024-01-01", periods=500, freq="B")
    bench = pd.Series(np.linspace(100, 120, 500), idx)
    always_wins = pd.Series(np.linspace(100, 300, 500), idx)
    p = quant.base_rate(always_wins, bench)
    assert 0.5 < p < 0.95  # strong but never certain


def test_final_probability_caps_llm_influence():
    assert quant.final_probability(0.5, 50) == quant.final_probability(0.5, quant.MAX_ADJ)
    assert quant.final_probability(0.5, quant.MAX_ADJ) < 0.70
    assert quant.P_FLOOR <= quant.final_probability(0.12, -0.8) <= quant.P_CAP


def test_portfolio_respects_every_limit():
    t = ["A", "B", "C", "D", "E", "F"]
    sectors = {"A": "Banks", "B": "Banks", "C": "Banks", "D": "IT", "E": "Realty", "F": "FMCG"}
    probs = {"A": 0.7, "B": 0.68, "C": 0.66, "D": 0.6, "E": 0.62, "F": 0.52}
    vols = dict.fromkeys(t, 0.2)
    betas = dict.fromkeys(t, 1.2)
    p = quant.build_portfolio(probs, vols, sectors, betas, _rets(t))
    assert "F" not in p.weights  # below edge threshold
    assert all(w <= quant.MAX_POSITION + 1e-9 for w in p.weights.values())
    assert sum(w for k, w in p.weights.items() if sectors[k] == "Banks") <= quant.MAX_SECTOR + 1e-9
    assert sum(p.weights.values()) <= quant.MAX_GROSS + 1e-9
    assert min(p.stress.values()) >= -quant.MAX_DRAWDOWN


def test_drawdown_limit_forces_scale_down():
    t = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]
    sectors = {k: f"S{i}" for i, k in enumerate(t)}
    rng = np.random.default_rng(1)
    crash = pd.DataFrame(rng.normal(-0.01, 0.03, (500, 10)), columns=t)  # brutal bear market
    p = quant.build_portfolio(dict.fromkeys(t, 0.7), dict.fromkeys(t, 0.3), sectors, dict.fromkeys(t, 1.5), crash)
    assert p.scale < 1
    assert min(p.stress.values()) >= -quant.MAX_DRAWDOWN


def test_all_cash_when_no_edge():
    p = quant.build_portfolio({"A": 0.5}, {"A": 0.2}, {"A": "IT"}, {"A": 1}, _rets(["A"]))
    assert p.weights == {} and p.cash == 1


def test_order_risk_checks():
    px = {"A": 100.0, "B": 100.0, "C": 50.0, "D": 100.0}
    sec = {"A": "Banks", "B": "Banks", "C": "IT", "D": "Banks"}
    cash = 100_000.0
    assert quant.check_order("BUY", "A", 100, px, {}, cash, sec) is None  # 10% exactly
    assert "exceed 10%" in quant.check_order("BUY", "A", 101, px, {}, cash, sec)
    # equity 100k with 20k already in Banks: a 6k bank buy passes the 10% name cap but breaks the 25% sector cap
    assert "sector" in quant.check_order("BUY", "D", 60, px, {"A": 100, "B": 100}, 80_000.0, sec)
    assert "only sell" in quant.check_order("SELL", "C", 5, px, {"C": 2}, cash, sec)
    assert quant.check_order("SELL", "C", 2, px, {"C": 2}, cash, sec) is None
    assert "at least 1" in quant.check_order("BUY", "C", 0, px, {}, cash, sec)
    assert "cash" in quant.check_order("BUY", "C", 10, px, {}, 100.0, sec)


def test_backtest_has_no_lookahead_and_scores_correctly():
    idx = pd.date_range("2020-01-01", periods=800, freq="B")
    bench = pd.Series(np.linspace(100, 110, 800), idx)
    stock = pd.Series(np.linspace(100, 300, 800), idx)  # always beats the benchmark
    pairs = quant.backtest(stock, bench)
    assert pairs and all(y == 1 for _, y in pairs)
    assert all(p > 0.5 for p, _ in pairs)  # learned from the past only, and the past says "outperforms"
    assert quant.brier(pairs) < 0.25  # better than a coin flip on a persistent pattern
    # changing prices AFTER the last decision date must not change any forecast (no look-ahead)
    tampered = stock.copy()
    tampered.iloc[-5:] = 1.0
    assert [p for p, _ in quant.backtest(tampered, bench)][:-1] == [p for p, _ in pairs][:-1]


def test_brier_reference_points():
    assert quant.brier([(0.5, 1), (0.5, 0)]) == 0.25
    assert quant.brier([(1.0, 1), (0.0, 0)]) == 0.0
