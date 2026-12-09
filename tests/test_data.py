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
