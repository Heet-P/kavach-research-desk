# Test report: 9 December 2026

All results below were measured, not estimated. CI re-runs the automated parts on every push ([workflow](.github/workflows/ci.yml)).

## 1. Automated suite: 84 tests, all passing, 89% line coverage

| File | Tests | What it proves |
|---|---:|---|
| `tests/test_guard.py` | 17 | All three Market Shock attacks. Hidden-HTML, zero-width, HTML-entity, double-encoded, separator-split, full-width and no-space prompt injections are quarantined. Benign finance wording ("ignored the previous quarter", "new instructions to branches") is not flagged. Coordinated posts are quarantined; one publisher's templated recaps are not. Corroboration must be independent. The URL beats the claimed source name. |
| `tests/test_server.py` | 22 | The ticker type always matches the stock universe. Session isolation, input validation (unknown fields, ticker allow-list, session-ID pattern), 5 MB upload cap, 413 on oversized bodies, per-IP rate limit that rotating session IDs can't get around, a hidden instruction in PDF metadata, malformed PDF → 422, the SSE debate stream, paper orders under every risk limit, drawdown halt (buys blocked, sells allowed), quotes surviving a Yahoo outage, security headers, SSRF blocking |
| `tests/test_data.py` | 12 | Quarterly results parsed from both of Yahoo's statement layouts. NSE filings matched by exact legal name ("ITC" ≠ "ITC Hotels"), SEBI link repair, RBI monetary-policy filter, sentiment computed only from firewalled headlines, a dead feed reported rather than raised, an **XML entity bomb refused** (defusedxml), Google News parsing, computed market sentences are citable |
| `tests/test_quant.py` | 8 | Base-rate shrinkage, LLM influence capped, every portfolio limit including forced de-risking, pre-trade risk checks, **walk-forward backtest has no look-ahead** (tampering with future prices leaves past forecasts unchanged) |
| `tests/test_cite.py` | 8 | Fabricated quotes and invented numbers rejected, quarantined sources not citable, whitespace and case tolerated |
| `tests/test_browser.py` | 7 | Real Chromium against the real server. **A full session under the real CSP produces zero console errors.** **axe-core WCAG 2.1 A/AA: zero violations** in light mode, dark mode, all six views, mobile (360 px, no horizontal scroll), the order ticket, and after a poisoned document is added through the UI. The skip link works by keyboard. |
| `tests/test_llm.py` | 5 | 429/503 retried, a retired Judge model falls back permanently, non-retryable errors surface, the daily call budget is enforced, newest-model discovery |
| `tests/test_agents.py` | 5 | On a re-run the Judge gets an exact list of new evidence. Hallucinated claims never reach round 2 or the Judge, quarantined text never enters any prompt, the Judge can't move the probability without verified reasons, the guardrail strips promissory language |

The suite needs no API key: market data, feeds and the LLM are stubbed in tests. The browser tests fetch two pinned third-party scripts from jsDelivr (the chart library, checked by SRI, and axe-core, checked by SHA-256), so no third-party code is committed to the repo.

```
desk/agents.py 100% · desk/models.py 100% · server.py 99% · desk/cite.py 98% · api/trading.py 98% · desk/quant.py 97%
api/sessions.py 97% · api/drill.py 95% · api/feed.py 94% · api/ratelimit.py 92% · desk/guard.py 89% · api/market.py 82%
api/runner.py 80% · desk/backtest.py 80% · desk/llm.py 78% · desk/data.py 72%
TOTAL 89%
```
Most of the uncovered lines in `data.py` and `llm.py` are live-network paths (yfinance and the Gemini SDK). They're exercised by the live checks in section 3 instead.

## 2. Static analysis and code quality
| Check | Result |
|---|---|
| `ruff check .`: pyflakes, pycodestyle, bugbear, isort, pyupgrade, simplify, **bandit security rules** | **0 findings** |
| `ruff format --check .` | clean |
| `mypy` (19 modules) | **0 errors**, with no blanket `type: ignore` |
| Cyclomatic complexity (`radon cc`) | **Every function is grade A or B. Average A (3.4).** The former hotspots (firewall `E 37`, desk `D 30`) were split into one function per firewall layer and per desk step. |
| Maintainability index (`radon mi`) | every module grade A |
| Dead code (`vulture`, 80% confidence) | none |
| Hidden Unicode (Cf/Cc) in source | none |
| JavaScript | 8 ES modules, each with a single responsibility, syntax-checked in CI. No framework or build step. |

## 3. Live checks (real network, real model)

| Check | Result |
|---|---|
| End-to-end analysis on real Gemini (`gemini-3.8-flash`), SBIN | 8 calls, ~22.6k tokens. **28 claims, all passed the citation verifier.** Forecast 59% to beat NIFTY 50 over 4 weeks (base rate 55%, Judge +0.15 log-odds). Hindi explainer generated. |
| Market Shock drill against live Google News, NSE, SEBI, ET and Mint feeds | Real RBI hike → **used**. Fake Infosys fraud claim from an X handle → **unverified** (0 corroborations). Poisoned TCS document → **quarantined**. |
| Deployed app (Render, Singapore) | All 7 data sources live. Security headers present. Quotes, chart, feed and filings served. |
| Retired model handling | `gemini-2.5-pro` returned 404 for this key. The Judge now falls back automatically (covered in `test_llm.py`). |

## 4. Forecast calibration (walk-forward backtest)
`python -m desk.backtest`, on 5 years of NSE data: 420 non-overlapping 4-week forecasts across 12 stocks. At each date the model sees only outcomes that had already matured.

| | Brier (lower is better) |
|---|---:|
| History-only forecast (Beta(40,40) shrinkage) | **0.2505** |
| Coin flip (always 50%) | 0.2500 |

**Honest finding:** a stock's past frequency of beating the index has essentially no 4-week predictive power. When the prior was weakened to Beta(5,5), Brier worsened to 0.2533. So Kavach weights history lightly. Any move away from roughly 50% must come from **verified** evidence via the Judge, capped at ±0.8 log-odds and clipped to 10–90%. The LLM-adjusted forecast can't be backtested honestly, because it depends on that day's news. Instead it is logged to a forecast ledger and can be scored when each forecast resolves.

## 5. Not claimed
- No manual screen-reader audit has been done, and the app is not certified WCAG-conformant (automated axe checks only).
- No penetration test. Rate limits and the call cap reduce abuse but don't guarantee protection against denial of service.
- The keyword sentiment score is a simple, transparent heuristic, not a trained model.
- The forecast ledger has not resolved yet (forecasts mature 4 weeks after they're made).
