"""Live Indian market data -> Docs.

Sources (all free, no key):
  * yfinance  - NSE prices (.NS), NIFTY 50 (^NSEI), fundamentals, company news
  * Google News RSS (en-IN) - headlines with publisher attribution

Numbers are computed here, in code, and written into Docs as plain sentences.
Agents may only quote these sentences, so every figure on screen is traceable
to a deterministic computation over exchange data.
"""
from __future__ import annotations

import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import numpy as np
import pandas as pd
import yfinance as yf

from .guard import trust_for
from .models import Doc

BENCHMARK = "^NSEI"
HORIZON_DAYS = 20  # ~4 trading weeks: the forecast horizon used everywhere

# ponytail: fixed 12-stock universe across 8 sectors. Small on purpose: keeps
# LLM cost bounded and gives the rate-shock something rate-sensitive to move.
UNIVERSE: dict[str, tuple[str, str]] = {
    "HDFCBANK": ("HDFC Bank", "Banks"),
    "ICICIBANK": ("ICICI Bank", "Banks"),
    "SBIN": ("State Bank of India", "Banks"),
    "BAJFINANCE": ("Bajaj Finance", "NBFC"),
    "TCS": ("Tata Consultancy Services", "IT"),
    "INFY": ("Infosys", "IT"),
    "HINDUNILVR": ("Hindustan Unilever", "FMCG"),
    "ITC": ("ITC", "FMCG"),
    "RELIANCE": ("Reliance Industries", "Energy"),
    "MARUTI": ("Maruti Suzuki", "Auto"),
    "SUNPHARMA": ("Sun Pharmaceutical", "Pharma"),
    "DLF": ("DLF", "Realty"),
}

UA = {"User-Agent": "Mozilla/5.0 (promptwaves-research-desk)"}


def name_of(ticker: str) -> str:
    return UNIVERSE.get(ticker, (ticker, ""))[0]


def sector_of(ticker: str) -> str:
    return UNIVERSE.get(ticker, ("", "Other"))[1]


def prices(tickers: list[str], period: str = "2y") -> pd.DataFrame:
    """Daily closes for the given NSE symbols plus the benchmark, one column each."""
    symbols = [f"{t}.NS" for t in tickers] + [BENCHMARK]
    raw = yf.download(symbols, period=period, auto_adjust=True, progress=False, threads=True)["Close"]
    raw = raw.rename(columns={f"{t}.NS": t for t in tickers} | {BENCHMARK: "NIFTY"})
    return raw.dropna(how="all").ffill()


def _pct(a: float, b: float) -> float:
    return (a / b - 1) * 100


def market_doc(ticker: str, px: pd.DataFrame) -> Doc:
    """Price-derived facts as citable sentences."""
    s, n = px[ticker].dropna(), px["NIFTY"].dropna()
    last, date = float(s.iloc[-1]), s.index[-1].strftime("%Y-%m-%d")
    r = np.log(s).diff().dropna()
    rn = np.log(n).diff().reindex(r.index).fillna(0)
    yr = r.iloc[-252:]
    vol = float(yr.std() * np.sqrt(252) * 100)
    beta = float(np.cov(yr, rn.iloc[-252:])[0, 1] / np.var(rn.iloc[-252:]))
    hi, lo = float(s.iloc[-252:].max()), float(s.iloc[-252:].min())
    lines = [
        f"{ticker} closed at Rs {last:,.2f} on {date}.",
        f"{ticker} 1-month return: {_pct(last, s.iloc[-21]):+.1f}% versus NIFTY 50 1-month return: {_pct(n.iloc[-1], n.iloc[-21]):+.1f}%.",
        f"{ticker} 3-month return: {_pct(last, s.iloc[-63]):+.1f}% versus NIFTY 50 3-month return: {_pct(n.iloc[-1], n.iloc[-63]):+.1f}%.",
        f"{ticker} 1-year return: {_pct(last, s.iloc[-252]):+.1f}% versus NIFTY 50 1-year return: {_pct(n.iloc[-1], n.iloc[-252]):+.1f}%.",
        f"{ticker} 52-week high is Rs {hi:,.2f} and 52-week low is Rs {lo:,.2f}; the price is {_pct(last, hi):+.1f}% from the 52-week high.",
        f"{ticker} price is {_pct(last, s.iloc[-50:].mean()):+.1f}% versus its 50-day average and {_pct(last, s.iloc[-200:].mean()):+.1f}% versus its 200-day average.",
        f"{ticker} annualised volatility over 1 year is {vol:.1f}% and beta to NIFTY 50 is {beta:.2f}.",
    ]
    return Doc(ticker=ticker, kind="market_data", title=f"{ticker} price statistics ({date})",
               text="\n".join(lines), source="NSE via Yahoo Finance", trust=1,
               url=f"https://finance.yahoo.com/quote/{ticker}.NS", published=date)


_FUND_FIELDS = [
    ("trailingPE", "trailing P/E ratio", "{:.1f}"),
    ("forwardPE", "forward P/E ratio", "{:.1f}"),
    ("priceToBook", "price-to-book ratio", "{:.2f}"),
    ("returnOnEquity", "return on equity", "{:.1%}"),
    ("profitMargins", "net profit margin", "{:.1%}"),
    ("revenueGrowth", "year-on-year revenue growth", "{:+.1%}"),
    ("earningsGrowth", "year-on-year earnings growth", "{:+.1%}"),
    ("debtToEquity", "debt-to-equity (%)", "{:.1f}"),
    ("dividendYield", "dividend yield (%)", "{:.2f}"),
]


def fundamentals_doc(ticker: str) -> Doc | None:
    t = yf.Ticker(f"{ticker}.NS")
    try:
        info = t.info or {}
    except Exception:  # yfinance raises on transient Yahoo errors; fundamentals are optional
        return None
    lines = [f"{ticker} {label} is {fmt.format(info[k])}." for k, label, fmt in _FUND_FIELDS
             if isinstance(info.get(k), (int, float))]
    if mc := info.get("marketCap"):
        lines.append(f"{ticker} market capitalisation is Rs {mc / 1e7:,.0f} crore.")
    try:  # last 4 reported quarters, straight from the income statement
        q = t.quarterly_income_stmt
        for col in list(q.columns)[:4]:
            rev, ni = q.at["Total Revenue", col], q.at["Net Income", col]
            if pd.notna(rev) and pd.notna(ni):
                lines.append(f"{ticker} quarter ending {col:%Y-%m-%d}: revenue Rs {rev / 1e7:,.0f} crore, net income Rs {ni / 1e7:,.0f} crore.")
    except Exception:  # missing rows for some issuers (e.g. banks report differently)
        pass
    if not lines:
        return None
    return Doc(ticker=ticker, kind="fundamentals", title=f"{ticker} fundamentals", text="\n".join(lines),
               source="Company filings via Yahoo Finance", trust=1, url=f"https://finance.yahoo.com/quote/{ticker}.NS/financials",
               published=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def google_news(query: str, limit: int = 8) -> list[dict]:
    """Google News RSS search, India edition. Returns [{title, source, domain, url, published}]."""
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": f"{query} when:14d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    try:
        xml = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=8).read()
    except OSError:
        return []
    out = []
    for item in ET.fromstring(xml).iter("item"):
        src = item.find("source")
        title = item.findtext("title", "")
        publisher = src.text if src is not None else ""
        # Google appends " - Publisher" to titles; strip it so the claim text is clean
        if publisher and title.endswith(" - " + publisher):
            title = title[: -len(publisher) - 3]
        try:
            published = parsedate_to_datetime(item.findtext("pubDate", "")).isoformat()
        except (TypeError, ValueError):
            published = ""
        out.append({"title": title, "source": publisher,
                    "domain": urllib.parse.urlparse(src.get("url", "") if src is not None else "").netloc,
                    "url": item.findtext("link", ""), "published": published})
        if len(out) >= limit:
            break
    return out


def news_docs(ticker: str) -> list[Doc]:
    docs: list[Doc] = []
    try:
        for n in (yf.Ticker(f"{ticker}.NS").news or [])[:6]:
            c = n.get("content", n)
            title, summary = c.get("title", ""), c.get("summary") or c.get("description") or ""
            publisher = (c.get("provider") or {}).get("displayName", "Yahoo Finance")
            url = (c.get("canonicalUrl") or {}).get("url", "")
            if title:
                docs.append(Doc(ticker=ticker, kind="news", title=title, text=f"{title}. {summary}".strip(),
                                source=publisher, url=url, published=c.get("pubDate", ""),
                                trust=trust_for(publisher)))  # url is Yahoo-hosted; rate the real publisher
    except Exception:  # Yahoo news endpoint is flaky; Google News below still covers us
        pass
    for n in google_news(f'"{name_of(ticker)}" share'):
        docs.append(Doc(ticker=ticker, kind="news", title=n["title"], text=n["title"] + ".",
                        source=n["source"], url=n["url"], published=n["published"],
                        trust=trust_for(n["source"], "https://" + n["domain"])))
    return list({d.id: d for d in docs}.values())  # dedupe by content id


def macro_doc(px: pd.DataFrame) -> Doc:
    n = px["NIFTY"].dropna()
    date = n.index[-1].strftime("%Y-%m-%d")
    text = (f"NIFTY 50 closed at {n.iloc[-1]:,.2f} on {date}.\n"
            f"NIFTY 50 1-month return: {_pct(n.iloc[-1], n.iloc[-21]):+.1f}%; 3-month return: {_pct(n.iloc[-1], n.iloc[-63]):+.1f}%.")
    return Doc(ticker="MACRO", kind="macro", title=f"NIFTY 50 snapshot ({date})", text=text,
               source="NSE via Yahoo Finance", trust=1, url="https://finance.yahoo.com/quote/%5ENSEI", published=date)


INDICES = {"NIFTY 50": "^NSEI", "NIFTY BANK": "^NSEBANK", "SENSEX": "^BSESN"}


def index_closes() -> pd.DataFrame:
    """Recent daily closes for the headline indices shown in the top bar."""
    raw = yf.download(list(INDICES.values()), period="10d", auto_adjust=True, progress=False)["Close"]
    return raw.rename(columns={v: k for k, v in INDICES.items()}).dropna(how="all").ffill()


def ohlc(ticker: str, period: str = "2y") -> pd.DataFrame:
    """Daily open/high/low/close/volume for one NSE stock (for the chart)."""
    return yf.Ticker(f"{ticker}.NS").history(period=period, auto_adjust=True)[["Open", "High", "Low", "Close", "Volume"]].dropna()
