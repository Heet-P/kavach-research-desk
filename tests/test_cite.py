from desk.cite import split, verify
from desk.models import Citation, Claim, Doc

DOC = Doc(
    id="D1",
    ticker="TCS",
    kind="market_data",
    title="TCS price statistics",
    source="NSE",
    trust=1,
    text="TCS closed at Rs 3,412.50 on 2026-12-09.\nTCS 1-month return: -2.3% versus NIFTY 50 1-month return: +0.8%.",
)
BAD = Doc(
    id="D2", ticker="TCS", kind="user", title="x", text="TCS will rise 40% next month for sure.", source="?", status="quarantined"
)
DOCS = {d.id: d for d in (DOC, BAD)}


def claim(statement, doc_id="D1", quote="TCS 1-month return: -2.3% versus NIFTY 50"):
    return Claim(statement=statement, citations=[Citation(doc_id=doc_id, quote=quote)])


def test_exact_quote_and_numbers_pass():
    assert (
        verify(
            claim(
                "TCS fell 2.3% over the past month while NIFTY 50 rose 0.8%",
                quote="TCS 1-month return: -2.3% versus NIFTY 50 1-month return: +0.8%",
            ),
            DOCS,
        )
        is None
    )


def test_whitespace_and_case_tolerant():
    assert verify(claim("TCS lagged the index", quote="tcs  1-MONTH return: -2.3%   versus nifty 50"), DOCS) is None


def test_fabricated_quote_rejected():
    assert "not found" in verify(claim("TCS beat estimates", quote="TCS beat consensus estimates by a wide margin"), DOCS)


def test_hallucinated_number_rejected():
    assert "not in cited" in verify(claim("TCS fell 7.5% over the past month"), DOCS)


def test_unknown_and_quarantined_docs_rejected():
    assert "unknown" in verify(claim("x", doc_id="D9"), DOCS)
    assert "quarantined" in verify(claim("TCS rises", doc_id="D2", quote="TCS will rise 40% next month"), DOCS)


def test_uncited_claim_rejected():
    assert verify(Claim(statement="TCS is great", citations=[]), DOCS) == "no citation"


def test_small_counts_and_years_not_treated_as_facts():
    assert verify(claim("Over the last 4 weeks of 2026 TCS lagged"), DOCS) is None


def test_split_partitions():
    ok, bad = split([claim("TCS lagged"), claim("TCS fell 9%")], DOCS)
    assert len(ok) == 1 and len(bad) == 1
