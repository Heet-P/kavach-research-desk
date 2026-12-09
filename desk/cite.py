"""Citation verifier: deterministic, no LLM. A claim survives only if

  1. it cites at least one doc that exists and passed the guard (status "ok"),
  2. each quote really appears in that doc (whitespace/case/punctuation tolerant,
     or >=90% of the quote matches one contiguous span), and
  3. every material number in the statement appears in one of its quotes.

Anything else is treated as a hallucination: dropped, counted, and shown to the user.
"""

from __future__ import annotations

import contextlib
import re
from difflib import SequenceMatcher

from .models import Claim, Doc

NUM = re.compile(r"(?<![A-Za-z])[-+]?\d[\d,]*(?:\.\d+)?")


def _norm(s: str) -> str:
    s = s.lower().replace("₹", "rs ").replace("rs.", "rs")
    s = re.sub(r"[‘’“”\"'`]", "", s)
    s = re.sub(r"[–—]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def quote_in(quote: str, text: str) -> bool:
    q, t = _norm(quote), _norm(text)
    if len(q) < 12:  # too short to be a meaningful passage ("Banks", "1.2%")
        return False
    if q in t:
        return True
    m = SequenceMatcher(None, t, q, autojunk=False).find_longest_match(0, len(t), 0, len(q))
    return m.size >= 0.9 * len(q)


def _numbers(s: str) -> list[float]:
    out = []
    for raw in NUM.findall(s):
        with contextlib.suppress(ValueError):  # e.g. a lone "-" or ","
            out.append(float(raw.replace(",", "")))
    return out


def _material_numbers(statement: str) -> list[float]:
    """Numbers that assert a fact. Small bare integers are usually counts/periods ("3 analysts",
    "4 weeks", "Q2") and years are dates - but any percentage or rupee amount always counts."""
    out = []
    for m in NUM.finditer(statement):
        x = float(m.group(0).replace(",", "") or 0)
        after, before = statement[m.end() : m.end() + 2], statement[max(0, m.start() - 4) : m.start()].lower()
        money_or_pct = "%" in after or "rs" in before or "₹" in before
        if money_or_pct or not (x.is_integer() and (abs(x) <= 12 or 1990 <= x <= 2100)):
            out.append(x)
    return out


def numbers_supported(statement: str, quotes: list[str]) -> list[float]:
    """Return statement numbers NOT found in any quote (empty list = all supported)."""
    have = [abs(y) for q in quotes for y in _numbers(q)]
    missing = []
    for x in _material_numbers(statement):
        # allow the rounding an analyst would do: 18.9 vs 18.90, 1,234.5 vs 1234
        if not any(abs(abs(x) - y) <= max(0.051, 0.01 * y) for y in have):
            missing.append(x)
    return missing


def verify(claim: Claim, docs: dict[str, Doc]) -> str | None:
    """None if the claim is fully supported, else the reason it was rejected."""
    if not claim.citations:
        return "no citation"
    quotes = []
    for c in claim.citations:
        d = docs.get(c.doc_id)
        if d is None:
            return f"cites unknown document {c.doc_id}"
        if d.status != "ok":
            return f"cites {d.status} document {c.doc_id}"
        if not quote_in(c.quote, d.title + "\n" + d.text):
            return f'quote not found in {c.doc_id}: "{c.quote[:60]}"'
        quotes.append(c.quote)
    if missing := numbers_supported(claim.statement, quotes):
        return f"number(s) {', '.join(f'{m:g}' for m in missing)} not in cited passages"
    return None


def split(claims: list[Claim], docs: dict[str, Doc]) -> tuple[list[Claim], list[tuple[Claim, str]]]:
    """(verified, rejected-with-reason)."""
    ok, bad = [], []
    for c in claims:
        reason = verify(c, docs)
        (bad.append((c, reason)) if reason else ok.append(c))
    return ok, bad
