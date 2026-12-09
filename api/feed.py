"""Adding items to a session's live feed: parse uploads, then send every item through the firewall."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from api import runner
from api.schemas import FeedItem
from api.sessions import Session
from desk import data, guard
from desk.agents import semantic_check
from desk.models import Doc

MAX_UPLOAD = 5_000_000
MAX_TEXT = 20_000


def _pdf_text(raw: bytes) -> tuple[str, str]:
    """(page text, metadata). Metadata is never shown but can carry instructions, so it is scanned as hidden text."""
    from pypdf import PdfReader  # imported lazily: only PDF uploads need it

    try:
        reader = PdfReader(io.BytesIO(raw))
        text = "\n".join(p.extract_text() or "" for p in reader.pages)
        return text, " ".join(str(v) for v in (reader.metadata or {}).values())
    except Exception as exc:  # malformed or encrypted PDF: a clean 422 instead of a 500
        raise HTTPException(422, "Could not read this PDF.") from exc


def read_upload(filename: str, raw: bytes) -> tuple[str, str]:
    """(visible text, hidden text) of an uploaded .pdf, .html, .txt or .md file."""
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 5 MB.")
    name = filename.lower()
    if name.endswith(".pdf"):
        return _pdf_text(raw)
    if name.endswith((".html", ".htm")):
        return guard.html_to_text(raw.decode("utf-8", "ignore"))
    if name.endswith((".txt", ".md")):
        return raw.decode("utf-8", "ignore"), ""
    raise HTTPException(415, "Upload a .txt, .md, .html or .pdf file.")


def _semantic_check(text: str) -> Any:
    """LLM second opinion when available. It can only add flags, and the feed never blocks on it."""
    model = runner.llm()
    if model is None:
        return None
    try:
        return semantic_check(model, text)
    except Exception:  # the regex firewall still runs
        return None


def add(s: Session, item: FeedItem, hidden: str = "") -> dict[str, Any]:
    """Firewall a submitted item and add it to the session's feed. Returns the item with its verdict."""
    body = item.text.strip() or (guard.fetch_text(item.url)[:MAX_TEXT] if item.url else "")
    title = (item.title or body[:90]).strip()
    if not (title or body):
        raise HTTPException(422, "Add a headline, some text, a URL or a file.")
    doc = Doc(
        ticker=item.ticker,
        kind="user",
        title=title,
        text=body or title,
        source=item.source.strip() or "unattributed",
        url=item.url.strip(),
        published=datetime.now().isoformat(timespec="seconds"),
        trust=guard.trust_for(item.source, item.url),
    )
    company = "" if item.ticker == "MACRO" else data.name_of(item.ticker)
    doc = guard.evaluate(
        doc,
        s.user_docs,
        company=company,
        search=data.search_feeds,
        fetch=guard.fetch_text,
        check=_semantic_check(f"{doc.title}\n{doc.text}\n{hidden}"),
        hidden_text=hidden,
    )
    s.user_docs.append(doc)
    return doc.model_dump()
