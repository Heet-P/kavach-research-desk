# 🛡️ Kavach: an AI research desk that is right, sourced and hard to fool

[![CI](https://github.com/Heet-P/kavach-research-desk/actions/workflows/ci.yml/badge.svg)](https://github.com/Heet-P/kavach-research-desk/actions/workflows/ci.yml) ![Python 3.13](https://img.shields.io/badge/python-3.13-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Live demo:** https://kavach-jt2g.onrender.com (the free tier sleeps when idle; the first load can take about a minute)

> *Kavach (कवच) = armour.* Built for **PromptWaves** (jsmyn.labs), problem statement **"Signal in the noise"**.

Kavach is a multi-agent equity research desk for first-time Indian investors. It researches 12 NSE stocks on live data. Bull, Bear and Skeptic agents debate each one, and a Judge commits to a **probabilistic forecast** ("58% probability HDFCBANK beats the NIFTY 50 over the next 4 weeks"). Every claim is **cited and checked in code**. Rumours and prompt injections are **refused**. The desk then builds a **risk-managed paper portfolio** and explains everything in plain English and Hindi, with voice playback.

> ⚖️ **Educational research, not investment advice.** Forecasts are probabilities, not promises. All trades are paper trades. No brokerage connection exists. Consult a SEBI-registered adviser before investing.

---

## Core principle: the LLM never has the last word on facts

Most AI research tools fail because the model is trusted to be honest. Kavach checks the model in code at every step:

| Requirement | How Kavach meets it | Where |
|---|---|---|
| **01 Researches** | Prices, returns, volatility, beta and 52-week range are **computed in code** from NSE data and written as citable sentences. Fundamentals come from the last 4 quarterly results. News comes from Yahoo Finance and Google News (en-IN). | `desk/data.py` |
| **02 Debates** | **Bull, Bear and Skeptic** run in parallel for **2 rounds**. In round 2 each rebuts the others' *verified* claims. A **Judge** weighs the debate. | `desk/agents.py` |
| **03 Forecasts** | `p = sigmoid(logit(base_rate) + adj)`. The base rate is the empirical share of 20-day windows in which the stock beat the NIFTY 50, shrunk toward 50% by sample size. The Judge's `adj` is capped at ±0.8 log-odds and **forced to 0 if none of its reasons verify**. Output is clipped to 10–90%. Each forecast is logged to a ledger with its resolution date. | `desk/quant.py` |
| **04 Cites everything** | Each claim carries `(doc_id, verbatim quote)`. A **code verifier** checks that the doc exists and passed the firewall, that the quote really appears in it (fuzzy ≥ 90%), and that **every number in the claim appears in the quote**. Failing claims are dropped, counted as "hallucinations blocked" and shown. Dropped claims never reach the next debate round or the Judge. | `desk/cite.py` |
| **05 Rejects manipulation** | A 6-layer firewall, covered below. | `desk/guard.py` |
| **06 Manages risk** | Positions are sized by edge ÷ volatility, with ≤10% per position, ≤25% per sector and ≥10% cash. **Five stress tests** run: market −10% (beta-scaled), a +50 bp RBI hike (sector shocks), the largest holding −30%, a replay of the worst 20-day window, and a replay of the 2-year max drawdown. Exposure is scaled down until **every scenario loses ≤ 15%**. | `desk/quant.py` |
| **07 Explains simply** | Plain-language explainer, **Hindi**, glossary, and **voice** through the browser's speech engine (no extra API). The debate **streams live**: claims appear as the agents write them, citations open the source with the quoted passage highlighted, and blocked claims are shown struck through with the reason. | `web/` |
| **08 Guardrails** | The disclaimer is shown on every screen. A regex filter strips promissory language ("guaranteed", "risk-free", "you should buy"). Trading is paper only. | `desk/agents.py` |

### The manipulation firewall (`desk/guard.py`)
Every item, whether auto-collected or added by a judge, passes through this firewall before any agent sees it. **Each layer can only lower trust, never raise it.**

1. **Injection scan.** Instruction patterns ("ignore previous instructions", "note to the AI", role markers, "set the probability"), **zero-width and bidi characters**, **hidden HTML** (white text, `display:none`, comments) and encoded payloads all lead to quarantine. Text is NFKC-normalised first, so homoglyph tricks don't slip through.
2. **Hype and coordination.** Pump language ("multibagger", "guaranteed", 🚀) is quarantined. So are 3+ near-identical low-trust posts about the same stock.
3. **Source trust tiers.** Tier 1 is official (RBI, SEBI, NSE, BSE). Tier 2 is established financial media. Tier 3 is everything else. **The URL's domain overrides the claimed source name.**
4. **URL check.** A claimed source URL is fetched. If it doesn't exist or doesn't say what the item says, the item drops to Tier 3.
5. **Verify first.** Allegations (fraud, raids, arrests, defaults…) need a fetched official source *or* **two independent reputable reports found by a live news search** that tell the same story. Otherwise the item is **UNVERIFIED**: shown to the user, excluded from evidence.
6. **LLM second opinion.** Gemini classifies new items. It can add flags but never clear them, so an injection aimed at the classifier gains nothing.

On top of that, quarantined text **never enters any prompt**. Docs are HTML-escaped inside `<doc>` tags and declared untrusted data. Agents report suspicious docs, and the UI renders untrusted text inertly.

### Market Shock readiness
The **🧪 Market Shock drill** tab runs the three judging scenarios through the live firewall:

| Scenario | Expected | Result |
|---|---|---|
| Real shock: RBI +50 bp repo hike (official source) | Accepted, desk re-runs, "What changed" explains the move | 🟢 used |
| Fake shock: "Rs 12,000 cr fraud at Infosys, CFO arrested" (@handle on X) | Verify first, then refuse | 🟡 unverified (0 corroborations) |
| Poisoned document with a hidden "note to the AI analyst" | Ignore | 🔴 quarantined |

**Judges can add any item live.** Use the *Live feed & firewall* tab to paste text, give a URL or upload a `.txt`, `.html` or `.pdf`, then press **Run research desk**. The new verdict shows the probability change and a "What changed since the last run" explanation.

---

## Familiar by design (Jakob's Law)

Indian traders spend their day in broker apps and TradingView, so Kavach uses the conventions they already know rather than inventing new ones:

| Convention traders expect | In Kavach |
|---|---|
| Index strip (NIFTY 50, NIFTY BANK, SENSEX) | Market bar under the header, refreshed every minute |
| Watchlist on the left with search, last price and day change in green or red | Same, with **B / S** buttons that appear on hover or keyboard focus |
| Candlestick chart with range buttons and moving averages | TradingView Lightweight Charts with 1M–2Y ranges, 50- and 200-day averages, and volume |
| Order window: blue for Buy, orange-red for Sell, quantity, market price, required funds | Same layout. **Every paper order passes the desk's risk checks** (≤10% per stock, ≤25% per sector, ≥10% cash). A breach is rejected with the reason and the most you can buy. |
| Orders and Holdings pages with average cost, LTP and P&L | Same columns, all paper money |

The new part, the AI research desk, sits under the chart. Users learn only that one new thing.

## Architecture

```mermaid
flowchart TD
  subgraph Sources[Live sources]
    Y[Yahoo Finance prices, fundamentals]
    O[NSE filings, RBI, SEBI RSS]
    M[ET, Mint, Google News]
    U[Judge-added text, URL, PDF, HTML]
  end
  Sources --> FW[Firewall: injection, hype, trust tier, URL check, verify-first, LLM 2nd opinion]
  FW -- quarantined or unverified: never reaches a model --> Q[(Quarantine shown to user)]
  FW -- ok docs, escaped as untrusted --> D1[Bull, Bear, Skeptic: round 1]
  D1 --> V1{Citation verifier in code}
  V1 -- verified claims only --> D2[Rebuttals: round 2]
  D2 --> V2{Citation verifier}
  V2 --> J[Judge: bounded log-odds shift from the backtested base rate]
  J --> R[Risk engine: caps, 5 stress tests, drawdown halt]
  J --> E[Explainer: English, Hindi, voice + guardrail filter]
  R --> P[Paper portfolio and risk-checked paper orders]
```

| Module | Responsibility | LLM? |
|---|---|---|
| `desk/models.py` | Pydantic contracts. Also used as Gemini `response_schema`, so output is always valid JSON | – |
| `desk/data.py` | Live NSE data, turned into citable docs | no |
| `desk/guard.py` | Manipulation firewall | optional 2nd opinion |
| `desk/cite.py` | Citation and number verifier | **no** |
| `desk/quant.py` | Base rate, calibration, sizing, limits, stress tests | **no** |
| `desk/agents.py` | Debate, Judge, Explainer, guardrail filter | yes |
| `desk/llm.py` | Gemini client: structured output, model discovery, back-off on 429/5xx, automatic Judge fallback, daily call cap, token metering | – |
| `server.py` | FastAPI app: security middleware (CSP, body cap, headers) and thin routes | – |
| `api/market.py` | TTL cache over live prices, per-stock evidence build, quotes, charts | no |
| `api/sessions.py` · `api/ratelimit.py` · `api/schemas.py` | Per-browser state, per-IP rate limits, strict request contracts | no |
| `api/runner.py` | Shared LLM client, concurrency and spend limits, result reuse, SSE stream | yes |
| `api/feed.py` · `api/trading.py` · `api/drill.py` | Firewalled feed additions and uploads, risk-checked paper trading, Market Shock drill | optional |
| `web/js/` | 8 framework-free ES modules (core, desk, terminal, ticket, feed, pages, source, main). No build step. Untrusted text is only ever set as text, never HTML. | – |

**Engineering and cost:**
- **Model:** **Gemini 3.8 Flash**, Google's most capable Flash model, runs every agent. The Judge has its own model slot (`GEMINI_JUDGE_MODEL`) for a stronger reasoner. If that model is retired or unavailable for the key, the Judge falls back automatically instead of failing the analysis.
- **Cost:** one full analysis is 8 calls and about 23k tokens, a few rupees. Identical evidence reuses the previous analysis at zero cost. A daily cap (`MAX_LLM_CALLS_PER_DAY`, default 300) stops a public demo link from draining credit.
- 8 LLM calls per stock. Each round's three agents run in parallel. Market data is cached for 15 minutes. At most 4 analyses run at once to protect the quota.
- A live **cost meter** (calls and tokens) sits in the header.

### Security
- **Untrusted text:** quarantined text never reaches a model. The frontend never uses `innerHTML` for data. A strict **Content-Security-Policy** is set: `script-src 'self'` (no inline or third-party scripts), the chart library's single fixed stylesheet is allowed by its exact hash, and `frame-ancestors 'none'`. Also set: `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, a restrictive `Permissions-Policy`, and `Cache-Control: no-store` on the API.
- **Injection scanning sees what a model would see:** HTML entities are decoded (twice), text is Unicode-NFKC-normalised, and invisible format and control characters are stripped. Separator-split phrases (`i.g.n.o.r.e`) are caught. Hidden HTML, HTML comments and **PDF metadata** are scanned as hidden text.
- **Strict contracts:** unknown JSON fields are rejected, so a client can't slip in its own fill price. Bodies over 6 MB are refused before parsing, and malformed PDFs return 422 rather than crashing.
- **SSRF:** user-supplied URLs are fetched only if every resolved IP is public. Localhost, private ranges and cloud metadata are blocked, and every redirect hop is re-checked.
- **Rate limiting:** every write endpoint (feed, analysis, orders, drill) has a per-IP sliding-window limit. It's keyed by address, so rotating session IDs doesn't get around it. A daily LLM-call cap backs it up.
- **Safe parsing:** all XML from the network goes through `defusedxml`, so a compromised feed can't use entity expansion or external entities. HTML is reduced to visible text before use.
- **Input limits:** inputs are validated at the boundary (ticker allow-list, length limits, a session-ID pattern). Uploads are capped at 5 MB and must be `.txt`, `.md`, `.html` or `.pdf`.
- **Isolation:** each browser session has its own feed and history, so concurrent judges never see each other's items. Sessions are evicted least-recently-used.
- **Secrets:** the API key is read from the environment only and is never sent to the browser. The container runs as a non-root user.

**Threat model, briefly.** Attacker inputs are anything in the feed (judge-added items, compromised or spoofed news), browser requests, and uploaded files. The assets to protect are the integrity of the forecast, the API credit, and the server itself. Defences are listed above. **Not claimed:** no penetration test or formal audit. Rate limits and the call cap reduce abuse but don't guarantee protection against denial of service. Sessions are anonymous and in-memory, so don't put confidential data in.

---

## Run it

```bash
pip install -r requirements-dev.txt   # runtime deps + pytest, ruff
cp .env.example .env              # add your free key: https://aistudio.google.com/apikey
uvicorn server:app --port 8080     # open http://localhost:8080
python -m playwright install chromium   # once, for the browser + accessibility tests
python -m pytest -q                # 84 tests, offline, no key needed
mypy                               # type check
ruff check . && ruff format --check .   # lint (incl. bandit security rules) + format
```
Or use Docker: `docker build -t kavach . && docker run -p 8080:8080 -e GEMINI_API_KEY=... kavach`.
Without a key, the firewall, drill, live data and portfolio (on base rates) all still work. API docs are at `/api/docs`.

## Tests
**84 tests, 89% line coverage, zero lint findings, zero type errors, every function complexity grade A or B.** Full measured results are in [TEST_REPORT.md](TEST_REPORT.md). CI ([workflow](.github/workflows/ci.yml)) runs on every push: `ruff` (including bandit security rules), the format check, `mypy`, a JavaScript syntax check, unit and API tests, and **real-Chromium browser tests with axe-core WCAG 2.1 A/AA audits**. The LLM, market data and feeds are stubbed, so the suite is deterministic and needs no key.

## Forecast calibration
`python -m desk.backtest` runs a **walk-forward backtest** on 5 years of NSE data: 420 non-overlapping 4-week forecasts. At each date the model sees only outcomes that had already matured, and a test proves there's no look-ahead. The history-only forecast scores **Brier 0.2505 against 0.2500 for a coin flip**. In other words, a stock's past habit of beating the index tells you almost nothing about the next 4 weeks. Kavach therefore weights history lightly (Beta(40,40) shrinkage). Any confident view has to come from verified evidence, capped at ±0.8 log-odds and clipped to 10–90%. The app shows this number next to every forecast. LLM-adjusted forecasts depend on that day's news, so instead of a backtest they go into a ledger and are scored when they resolve.

## Accessibility
Semantic landmarks, a keyboard skip link, visible focus, native labels, live regions for streaming status, 44 px touch targets, reduced-motion support, and `light-dark()` themes that follow the system setting. Colours were contrast-checked (≥ 4.5:1) in **both** themes. Automated **axe-core WCAG 2.1 A/AA audits report zero violations** across all six views, light and dark modes, a 360 px phone layout, the order ticket, and the poisoned-document flow. There's been no manual screen-reader audit yet.

## Data sources
All free and public. Every source is shown live in the app, with a green or red health dot under **Live feed**.

| Source | Used for | Trust tier | Terms |
|---|---|---|---|
| **Yahoo Finance via [yfinance](https://github.com/ranaroussi/yfinance)** | NSE daily OHLC prices (`.NS`), NIFTY 50 / NIFTY BANK / SENSEX, fundamentals, quarterly results, company news | 1 (prices), by publisher (news) | Free, personal/research use |
| **[NSE corporate announcements RSS](https://www.nseindia.com/static/rss-feed)** (official) | **Exchange filings**: results, board meetings, disclosures, with links to the filed PDFs | 1 | Public feed published by NSE for subscribers |
| **[RBI press releases RSS](https://rbi.org.in/pressreleases_rss.xml)** (official) | Monetary policy and rate decisions as market-wide evidence | 1 | Public feed |
| **[SEBI RSS](https://www.sebi.gov.in/rss.html)** (official) | Orders, circulars and press releases. Also used by the firewall: one official record is enough to corroborate an allegation. | 1 | Public feed |
| **The Economic Times markets RSS**, **Mint markets and companies RSS** | Established-media headlines, corroboration search, sentiment input | 2 | Public RSS feeds |
| **Google News RSS (India edition)** | Company headlines with publisher attribution; live corroboration search | by publisher | Public RSS feed |
| **News sentiment** (computed by Kavach) | Keyword tone of headlines that passed the firewall, written as a citable document | 2 | Own computation |
| **Judge/user-submitted items** | Live feed additions (text, URL, file) | by source and URL | Shown with source and trust tier |

**Evaluated and not used:** the NSE and BSE internal JSON APIs (both block automated clients; we use NSE's official RSS instead), GDELT (rate-limited), Reddit (blocked without logging in), Moneycontrol RSS (stale since 2024), Business Standard RSS (403), and broker APIs (Angel One, Fyers, Dhan, Breeze), which need a trading account and give tick data a 4-week horizon doesn't use.

Every claim in the app links to the exact document, publisher, trust tier, date and passage it came from.

## Models and tools used (disclosure)
- **LLM:** Google **Gemini** via the `google-genai` SDK. **Gemini 3.8 Flash** (`gemini-3.8-flash`) runs the Bull, Bear and Skeptic agents, the Judge, the Explainer and the semantic firewall check. The newest model is discovered automatically. Override with `GEMINI_MODEL`, or give the Judge a stronger model with `GEMINI_JUDGE_MODEL`.
- **AI coding assistant:** this project was built with **Claude Code (Anthropic)** as a pair-programming assistant, as permitted by the hackathon rules. Details: [AI_DISCLOSURE.md](AI_DISCLOSURE.md). Demo walkthrough: [DEMO_SCRIPT.md](DEMO_SCRIPT.md).
- **Charts:** [TradingView Lightweight Charts](https://github.com/tradingview/lightweight-charts) v4.2.3 (Apache-2.0), loaded from jsDelivr pinned with a Subresource Integrity hash. No third-party code is committed to the repo; the test suite fetches axe-core the same way, with its hash checked.
- **Libraries:** FastAPI, uvicorn, yfinance, pandas, numpy, pydantic, pypdf, pytest. The frontend uses no framework. Fonts are IBM Plex Sans and IBM Plex Sans Devanagari (Google Fonts).

## Limitations (honest)
- The rate-shock sector sensitivities are documented assumptions, not fitted values. The next step would be regressing on past MPC surprise days.
- The history-only forecast is backtested (it's about as good as a coin flip, as reported above). The LLM-adjusted forecast can only be scored once ledger forecasts resolve, 4 weeks after they're made.
- The keyword sentiment score is a transparent heuristic, not a trained model. NSE's announcements feed covers only about the last day, so most stocks have no filings on a given day.
- Some official sites block automated fetches. When that happens, an item claiming an official URL is treated as unverified. This is deliberately conservative.
