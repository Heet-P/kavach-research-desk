"""Feed parsing, filings matching and sentiment, on saved sample responses (no network)."""

from desk import data
from desk.guard import evaluate, trust_for
from desk.models import Doc

NSE_XML = b"""<rss><channel>
<item><title>ITC Limited</title><description>ITC Limited has informed the Exchange about Board Meeting |SUBJECT: Results</description>
<link>https://nsearchives.nseindia.in/corporate/ITC_1.pdf</link><pubDate>09-Dec-2026 18:01:02</pubDate></item>
<item><title>ITC Hotels Limited</title><description>ITC Hotels Limited has informed the Exchange about a dividend</description>
<link>https://nsearchives.nseindia.in/corporate/ITCHOTELS_1.pdf</link><pubDate>09-Dec-2026 17:00:00</pubDate></item>
</channel></rss>"""

SEBI_XML = b"""<rss><channel><item><title>Order in the matter of Infosys Limited</title>
<description>Adjudication order</description><link>https://www.sebi.gov.in/https://www.sebi.gov.in/enforcement/orders/x.html</link>
<pubDate>09 Dec, 2026 +0530</pubDate></item></channel></rss>"""


def test_nse_filings_match_exact_legal_name_only():
    items = data.parse_rss(NSE_XML, "NSE")
    docs = data.filing_docs("ITC", items)
    assert len(docs) == 1 and "Board Meeting" in docs[0].text  # ITC Hotels is a different company
    assert docs[0].trust == 1 and docs[0].kind == "filing" and docs[0].published.startswith("2026-12-09")
    assert trust_for("NSE", docs[0].url) == 1


def test_sebi_doubled_link_is_repaired():
    item = data.parse_rss(SEBI_XML, "SEBI")[0]
    assert item["link"] == "https://www.sebi.gov.in/enforcement/orders/x.html"


def test_mentions_uses_word_boundaries():
    assert data.mentions("INFY", "Infosys shares rise 2%")
    assert not data.mentions("ITC", "Switching costs bite")  # 'itc' inside a word is not ITC


def test_sentiment_counts_only_firewalled_headlines():
    mk = lambda t, status="ok": Doc(ticker="SBIN", kind="news", title=t, text=t, source="Mint", status=status)
    docs = [
        mk("SBI shares surge on record profit"),
        mk("SBI gains after upgrade"),
        mk("SBI slips on margin pressure"),
        mk("SBI to hold board meeting"),
        mk("SBI crash imminent, sell now", status="quarantined"),
    ]
    s = data.sentiment_doc("SBIN", docs)
    assert "4 recent headlines" in s.text and "2 positive, 1 negative, 1 neutral" in s.text
    assert "+0.25" in s.text


def test_single_official_record_corroborates_an_allegation():
    d = Doc(
        ticker="INFY",
        kind="user",
        title="SEBI order against Infosys",
        text="SEBI passes order in Infosys probe",
        source="someone",
        trust=3,
    )
    sebi_hit = lambda q: [
        {"title": "Order in the matter of Infosys Limited probe", "source": "SEBI", "domain": "www.sebi.gov.in"}
    ]
    assert evaluate(d, [], company="Infosys", search=sebi_hit, fetch=lambda u: "").status == "ok"


def test_dead_feed_is_reported_not_raised(monkeypatch):
    def boom(*a, **k):
        raise OSError("blocked")

    monkeypatch.setattr(data.urllib.request, "urlopen", boom)
    data._feeds.pop("RBI", None)
    assert data.feed("RBI") == [] and data.SOURCE_STATUS["RBI"] == "unavailable"


def test_rbi_keeps_monetary_policy_and_skips_routine_notices(monkeypatch):
    items = [
        {
            "title": "Directions under Section 35A - XYZ Co-operative Bank",
            "text": "Extension of period",
            "link": "https://rbi.org.in/a",
            "published": "",
            "source": "RBI",
        },
        {
            "title": "Monetary Policy Statement, 2026-27",
            "text": "The MPC decided to raise the policy repo rate by 25 basis points",
            "link": "https://rbi.org.in/b",
            "published": "",
            "source": "RBI",
        },
    ]
    monkeypatch.setattr(data, "feed", lambda name: items)
    docs = data.rbi_docs()
    assert len(docs) == 1 and "Monetary Policy" in docs[0].title and docs[0].ticker == "MACRO"


def _px(n=1300):
    import numpy as np
    import pandas as pd

    idx = pd.date_range("2021-01-01", periods=n, freq="B")
    rng = np.random.default_rng(3)
    cols = list(data.UNIVERSE) + ["NIFTY"]
    return pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.01, (n, len(cols))), axis=0)), index=idx, columns=cols)


def test_market_doc_sentences_are_computed_and_citable():
    from desk.cite import quote_in

    px = _px()
    d = data.market_doc("SBIN", px)
    assert d.trust == 1 and d.kind == "market_data" and len(d.text.splitlines()) == 7
    last = f"{px['SBIN'].iloc[-1]:,.2f}"
    assert last in d.text and quote_in(f"SBIN closed at Rs {last}", d.text)
    assert "NIFTY 50" in data.macro_doc(px).text


def test_backtest_report_covers_every_stock():
    from desk import backtest

    rows = backtest.run(_px())
    assert set(rows) == set(data.UNIVERSE) | {"ALL"}
    brier, n, hit = rows["ALL"]
    assert n > 100 and 0 < brier < 0.5 and 0 <= hit <= 1


def test_google_news_parsing_strips_publisher_suffix(monkeypatch):
    xml = (
        b"<rss><channel><item><title>SBI profit jumps 20% - Mint</title><link>https://news.google.com/x</link>"
        b"<pubDate>Wed, 09 Dec 2026 10:00:00 GMT</pubDate><source url='https://www.livemint.com'>Mint</source></item></channel></rss>"
    )

    class R:
        def read(self, *a):
            return xml

    monkeypatch.setattr(data.urllib.request, "urlopen", lambda *a, **k: R())
    item = data.google_news("SBI")[0]
    assert item["title"] == "SBI profit jumps 20%" and item["domain"] == "www.livemint.com"
    assert trust_for(item["source"], "https://" + item["domain"]) == 2


def test_hostile_xml_is_refused_not_expanded(monkeypatch):
    bomb = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]><rss><channel><item><title>&b;</title></item></channel></rss>'

    class R:
        def read(self, *a):
            return bomb

    monkeypatch.setattr(data.urllib.request, "urlopen", lambda *a, **k: R())
    data._feeds.pop("SEBI", None)
    assert data.feed("SEBI") == [] and data.SOURCE_STATUS["SEBI"] == "unavailable"  # defusedxml rejects entities


def test_quarter_lines_handle_both_yahoo_layouts():
    import pandas as pd

    cols = pd.to_datetime(["2026-09-30", "2026-06-30"])
    full = pd.DataFrame({cols[0]: [2.5e11, 4.0e10], cols[1]: [None, 3.0e10]}, index=["Total Revenue", "Net Income"])
    assert data._quarter_lines("TCS", full) == [
        "TCS quarter ending 2026-09-30: revenue Rs 25,000 crore, net income Rs 4,000 crore.",
        "TCS quarter ending 2026-06-30: net income Rs 3,000 crore.",  # revenue missing: still report profit
    ]
    operating = pd.DataFrame({cols[0]: [1.0e11, 2.0e10]}, index=["Operating Revenue", "Net Income"])
    assert "revenue Rs 10,000 crore" in data._quarter_lines("SBIN", operating)[0]
    assert data._quarter_lines("X", pd.DataFrame(index=["Interest Income"], columns=cols)) == []  # nothing usable
