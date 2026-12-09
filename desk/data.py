"""Live Indian market data -> Docs.

Sources (all free, no key):
  * yfinance  - NSE prices (.NS), indices, fundamentals, company news
  * NSE announcements, RBI and SEBI RSS - official filings, policy, orders
  * The Economic Times, Mint and Google News RSS - established-media headlines

Numbers are computed here, in code, and written into Docs as plain sentences.
Agents may only quote these sentences, so every figure on screen is traceable
to a deterministic computation over exchange data.

All XML from the network is parsed with defusedxml (no entity expansion, no
external entities), so a compromised feed cannot attack the parser.
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import defusedxml.ElementTree as ET
import numpy as np
import pandas as pd
import yfinance as yf
from defusedxml import DefusedXmlException

from .guard import trust_for
from .models import Doc

log = logging.getLogger(__name__)

BENCHMARK = "^NSEI"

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


def prices(tickers: list[str], period: str = "5y") -> pd.DataFrame:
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
    return Doc(
        ticker=ticker,
        kind="market_data",
        title=f"{ticker} price statistics ({date})",
        text="\n".join(lines),
        source="NSE via Yahoo Finance",
        trust=1,
        url=f"https://finance.yahoo.com/quote/{ticker}.NS",
        published=date,
    )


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


def _ratio_lines(ticker: str, info: dict) -> list[str]:
    lines = [
        f"{ticker} {label} is {fmt.format(info[k])}." for k, label, fmt in _FUND_FIELDS if isinstance(info.get(k), (int, float))
    ]
    if mc := info.get("marketCap"):
        lines.append(f"{ticker} market capitalisation is Rs {mc / 1e7:,.0f} crore.")
    return lines


REVENUE_ROWS = ("Total Revenue", "Operating Revenue")  # Yahoo uses either, depending on the issuer


def _quarter_lines(ticker: str, stmt: pd.DataFrame) -> list[str]:
    """Last 4 reported quarters from the income statement: net income, plus revenue when Yahoo reports it."""
    crore = 1e7  # 1 crore = 10 million rupees
    revenue_row = next((r for r in REVENUE_ROWS if r in stmt.index), None)
    rows = stmt.reindex([revenue_row or "Total Revenue", "Net Income"]).apply(pd.to_numeric, errors="coerce")
    lines = []
    for col in list(rows.columns)[:4]:
        rev, ni = rows[col].to_numpy(dtype=float)
        if np.isnan(ni):
            continue
        revenue = "" if np.isnan(rev) else f"revenue Rs {rev / crore:,.0f} crore, "
        lines.append(f"{ticker} quarter ending {col:%Y-%m-%d}: {revenue}net income Rs {ni / crore:,.0f} crore.")
    return lines


def fundamentals_doc(ticker: str) -> Doc | None:
    """Valuation, profitability and the last 4 quarters as citable sentences, or None if Yahoo has nothing."""
    t = yf.Ticker(f"{ticker}.NS")
    try:
        lines = _ratio_lines(ticker, t.info or {})
    except Exception:  # yfinance raises on transient Yahoo errors; fundamentals are optional
        return None
    try:
        lines += _quarter_lines(ticker, t.quarterly_income_stmt)
    except Exception as exc:
        log.info("no quarterly income statement for %s: %s", ticker, exc)
    if not lines:
        return None
    return Doc(
        ticker=ticker,
        kind="fundamentals",
        title=f"{ticker} fundamentals",
        text="\n".join(lines),
        source="Company filings via Yahoo Finance",
        trust=1,
        url=f"https://finance.yahoo.com/quote/{ticker}.NS/financials",
        published=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def google_news(query: str, limit: int = 8) -> list[dict]:
    """Google News RSS search, India edition. Returns [{title, source, domain, url, published}]."""
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": f"{query} when:14d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
    )
    try:
        xml = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=8).read()
        items = ET.fromstring(xml).iter("item")  # defusedxml: no entity expansion / external entities
    except (OSError, ET.ParseError, DefusedXmlException) as exc:
        log.warning("Google News search failed for %r: %s", query, exc)
        return []
    out = []
    for item in items:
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
        out.append(
            {
                "title": title,
                "source": publisher,
                "domain": urllib.parse.urlparse(src.get("url", "") if src is not None else "").netloc,
                "url": item.findtext("link", ""),
                "published": published,
            }
        )
        if len(out) >= limit:
            break
    return out


def _yahoo_news_docs(ticker: str) -> list[Doc]:
    docs = []
    try:
        items = (yf.Ticker(f"{ticker}.NS").news or [])[:6]
    except Exception as exc:  # Yahoo's news endpoint is flaky; Google News still covers us
        log.warning("Yahoo news unavailable for %s: %s", ticker, exc)
        return []
    for n in items:
        c = n.get("content", n)
        title, summary = c.get("title", ""), c.get("summary") or c.get("description") or ""
        publisher = (c.get("provider") or {}).get("displayName", "Yahoo Finance")
        if title:  # the url is Yahoo-hosted, so trust is rated on the real publisher's name
            docs.append(
                Doc(
                    ticker=ticker,
                    kind="news",
                    title=title,
                    text=f"{title}. {summary}".strip(),
                    source=publisher,
                    url=(c.get("canonicalUrl") or {}).get("url", ""),
                    published=c.get("pubDate", ""),
                    trust=trust_for(publisher),
                )
            )
    return docs


def _google_news_docs(ticker: str) -> list[Doc]:
    return [
        Doc(
            ticker=ticker,
            kind="news",
            title=n["title"],
            text=n["title"] + ".",
            source=n["source"],
            url=n["url"],
            published=n["published"],
            trust=trust_for(n["source"], "https://" + n["domain"]),
        )
        for n in google_news(f'"{name_of(ticker)}" share')
    ]


def news_docs(ticker: str) -> list[Doc]:
    """Company headlines from Yahoo Finance and Google News, de-duplicated by content id."""
    docs = _yahoo_news_docs(ticker) + _google_news_docs(ticker)
    return list({d.id: d for d in docs}.values())


def macro_doc(px: pd.DataFrame) -> Doc:
    n = px["NIFTY"].dropna()
    date = n.index[-1].strftime("%Y-%m-%d")
    text = (
        f"NIFTY 50 closed at {n.iloc[-1]:,.2f} on {date}.\n"
        f"NIFTY 50 1-month return: {_pct(n.iloc[-1], n.iloc[-21]):+.1f}%; 3-month return: {_pct(n.iloc[-1], n.iloc[-63]):+.1f}%."
    )
    return Doc(
        ticker="MACRO",
        kind="macro",
        title=f"NIFTY 50 snapshot ({date})",
        text=text,
        source="NSE via Yahoo Finance",
        trust=1,
        url="https://finance.yahoo.com/quote/%5ENSEI",
        published=date,
    )


INDICES = {"NIFTY 50": "^NSEI", "NIFTY BANK": "^NSEBANK", "SENSEX": "^BSESN"}


def index_closes() -> pd.DataFrame:
    """Recent daily closes for the headline indices shown in the top bar."""
    raw = yf.download(list(INDICES.values()), period="10d", auto_adjust=True, progress=False)["Close"]
    return raw.rename(columns={v: k for k, v in INDICES.items()}).dropna(how="all").ffill()


def ohlc(ticker: str, period: str = "2y") -> pd.DataFrame:
    """Daily open/high/low/close/volume for one NSE stock (for the chart)."""
    return yf.Ticker(f"{ticker}.NS").history(period=period, auto_adjust=True)[["Open", "High", "Low", "Close", "Volume"]].dropna()


# ---------------- official & media RSS feeds (free, public, published for feed readers) ----------------

FEEDS: dict[str, list[str]] = {
    "NSE": ["https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"],
    "RBI": ["https://rbi.org.in/pressreleases_rss.xml"],
    "SEBI": ["https://www.sebi.gov.in/sebirss.xml"],
    "The Economic Times": [
        "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
        "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
    ],
    "Mint": ["https://www.livemint.com/rss/markets", "https://www.livemint.com/rss/companies"],
}
# Exact company names as NSE files them, so "ITC" never matches "ITC Hotels".
LEGAL = {
    "HDFCBANK": "HDFC Bank Limited",
    "ICICIBANK": "ICICI Bank Limited",
    "SBIN": "State Bank of India",
    "BAJFINANCE": "Bajaj Finance Limited",
    "TCS": "Tata Consultancy Services Limited",
    "INFY": "Infosys Limited",
    "HINDUNILVR": "Hindustan Unilever Limited",
    "ITC": "ITC Limited",
    "RELIANCE": "Reliance Industries Limited",
    "MARUTI": "Maruti Suzuki India Limited",
    "SUNPHARMA": "Sun Pharmaceutical Industries Limited",
    "DLF": "DLF Limited",
}
SOURCE_STATUS: dict[str, str] = {}  # feed name -> "ok" / "unavailable", shown in the UI for transparency
_feeds: dict[str, tuple[float, list[dict]]] = {}
FEED_TTL = 900


def parse_rss(xml: bytes, source: str) -> list[dict]:
    """RSS 2.0 -> [{title, text, link, published, source}]. HTML in descriptions is reduced to visible text."""
    from .guard import html_to_text

    out = []
    for it in ET.fromstring(xml).iter("item"):
        title = re.sub(r"\s+", " ", it.findtext("title") or "").strip()
        desc = html_to_text(it.findtext("description") or "")[0]
        link = (it.findtext("link") or "").strip()
        link = link[link.rfind("https://") :] if link.count("https://") > 1 else link  # SEBI doubles its host
        out.append(
            {"title": title, "text": desc, "link": link, "published": (it.findtext("pubDate") or "").strip(), "source": source}
        )
    return out


def feed(name: str) -> list[dict]:
    """All items from one named feed, cached for 15 minutes. Never raises: a dead feed yields []."""
    hit = _feeds.get(name)
    if hit and time.time() - hit[0] < FEED_TTL:
        return hit[1]
    items, ok = [], False
    for url in FEEDS[name]:
        try:
            items += parse_rss(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10).read(), name)
            ok = True
        except (OSError, ET.ParseError, DefusedXmlException) as exc:
            log.warning("feed %s unavailable (%s): %s", name, url, exc)
    SOURCE_STATUS[name] = "ok" if ok else "unavailable"
    _feeds[name] = (time.time(), items)
    return items


def _iso(published: str) -> str:
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d %b, %Y %z"):  # NSE, SEBI; everything else is RFC 822
        with contextlib.suppress(ValueError):
            return datetime.strptime(published, fmt).isoformat()
    try:
        return parsedate_to_datetime(published).isoformat()
    except (TypeError, ValueError):
        return published


def filing_docs(ticker: str, items: list[dict], limit: int = 6) -> list[Doc]:
    """The company's latest exchange filings from NSE's announcements feed."""
    legal = LEGAL.get(ticker, "").lower()
    mine = [i for i in items if i["title"].lower() == legal][:limit]
    return [
        Doc(
            ticker=ticker,
            kind="filing",
            title=f"NSE filing: {i['text'].split('|')[0][:140]}",
            text=f"{i['title']}: {i['text']}",
            source="NSE corporate announcements",
            url=i["link"],
            published=_iso(i["published"]),
            trust=1,
        )
        for i in mine
    ]


def mentions(ticker: str, text: str) -> bool:
    name = name_of(ticker)
    return bool(re.search(rf"\b({re.escape(name)}|{re.escape(ticker)})\b", text, re.I))


def media_docs(ticker: str) -> list[Doc]:
    """Headlines naming this company from SEBI and established media feeds."""
    docs = []
    for src in ("SEBI", "The Economic Times", "Mint"):
        for i in feed(src):
            if mentions(ticker, i["title"]):
                docs.append(
                    Doc(
                        ticker=ticker,
                        kind="news",
                        title=i["title"],
                        text=f"{i['title']}. {i['text']}"[:1500],
                        source=src,
                        url=i["link"],
                        published=_iso(i["published"]),
                        trust=trust_for(src, i["link"]),
                    )
                )
    return docs[:10]


MONETARY = re.compile(
    r"\b(repo|policy rate|monetary policy|mpc|inflation|cpi|liquidity|crr|slr|"
    r"interest rate|rate (hike|cut)|basis points|forex reserves|gdp|money supply)\b",
    re.I,
)


def rbi_docs(limit: int = 4) -> list[Doc]:
    """Latest RBI monetary-policy releases as market-wide (MACRO) evidence: real rate decisions arrive here first.
    Routine regulatory notices (co-operative bank directions, bond redemptions) are skipped as noise."""
    policy = [i for i in feed("RBI") if MONETARY.search(f"{i['title']} {i['text'][:600]}")][:limit]
    return [
        Doc(
            ticker="MACRO",
            kind="macro",
            title=f"RBI: {i['title']}",
            text=f"{i['title']}. {i['text']}"[:1500],
            source="RBI",
            url=i["link"],
            published=_iso(i["published"]),
            trust=1,
        )
        for i in policy
    ]


def search_feeds(query: str) -> list[dict]:
    """Search official + media feeds (plus Google News) for corroboration. Same shape as google_news()."""
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    hits = []
    for src in ("SEBI", "NSE", "The Economic Times", "Mint"):
        for i in feed(src):
            blob = f"{i['title']} {i['text']}".lower()
            if words and all(w[:5] in blob for w in words):
                hits.append(
                    {
                        "title": f"{i['title']} {i['text']}"[:300],
                        "source": src,
                        "domain": urllib.parse.urlparse(i["link"]).netloc,
                        "url": i["link"],
                        "published": i["published"],
                    }
                )
    return hits + google_news(query)


# ---------------- news sentiment (computed in code, citable) ----------------

POSITIVE = re.compile(
    r"\b(surge|soar|rall(y|ies)|jump|gain|rise|rises|climb|beat|beats|upgrade|record|strong|growth|"
    r"outperform|bullish|profit (up|rises|jumps)|expands?|wins?|approval|boost)\w*",
    re.I,
)
NEGATIVE = re.compile(
    r"\b(fall|falls|slump|drop|plunge|decline|slide|crash|miss|misses|downgrade|loss|weak|probe|"
    r"fraud|penalty|underperform|bearish|cut|cuts|concern|pressure|selloff|sell-off|tumble|resign|default)\w*",
    re.I,
)


def _tone(title: str) -> int:
    """+1 if a headline leans positive, -1 if negative, 0 if neutral or balanced."""
    pos, neg = len(POSITIVE.findall(title)), len(NEGATIVE.findall(title))
    return (pos > neg) - (neg > pos)


def sentiment_doc(ticker: str, docs: list[Doc]) -> Doc | None:
    """Tone of this stock's usable headlines: +1 per positive-leaning, -1 per negative-leaning, averaged."""
    heads = [d for d in docs if d.kind in ("news", "filing") and d.status == "ok" and d.ticker == ticker]
    if not heads:
        return None
    tones = [_tone(d.title) for d in heads]
    pos, neg = tones.count(1), tones.count(-1)
    net = sum(tones) / len(heads)
    label = "positive" if net > 0.15 else "negative" if net < -0.15 else "mixed"
    text = (
        f"{ticker} news tone across {len(heads)} recent headlines from {len({d.source for d in heads})} publishers: "
        f"{pos} positive, {neg} negative, {len(heads) - pos - neg} neutral.\n"
        f"{ticker} net news tone is {net:+.2f} on a scale from -1 to +1, which reads as {label}."
    )
    return Doc(
        ticker=ticker,
        kind="sentiment",
        title=f"{ticker} news sentiment",
        text=text,
        source="Kavach tone model (keyword-based)",
        trust=2,
        published=datetime.now(UTC).isoformat(timespec="seconds"),
    )
