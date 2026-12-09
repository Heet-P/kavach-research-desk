"""The manipulation firewall. Every doc passes through here before any agent sees it.

Layers, in order (each can only make a doc LESS trusted, never more):
  1. Injection scan   - regex + invisible-character + hidden-HTML detection   -> quarantined
  2. Hype scan        - pump language, coordinated near-duplicate posts       -> quarantined
  3. Source trust     - tier 1 official / tier 2 established media / tier 3 unknown
  4. URL check        - a claimed source URL must resolve and contain the claim, else tier 3
  5. Verify-first     - allegations (fraud, raids, defaults...) need an official
                        source or 2 independent reputable corroborations       -> else unverified
  6. LLM second opinion (optional) - can add flags, can never clear them

Quarantined text is never placed in any LLM prompt. Unverified docs are shown to
the user with the reason but are excluded from evidence.
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser

from .models import Doc, GuardCheck, Status

# ---------- source trust ----------

OFFICIAL = {
    "nseindia.com",
    "nseindia.in",
    "bseindia.com",
    "rbi.org.in",
    "sebi.gov.in",
    "pib.gov.in",
    "mospi.gov.in",
    "indiabudget.gov.in",
    "mca.gov.in",
}
OFFICIAL_NAMES = {
    "rbi",
    "reserve bank of india",
    "sebi",
    "nse",
    "bse",
    "national stock exchange",
    "bombay stock exchange",
    "ministry of finance",
    "pib",
    "press information bureau",
    "nse via yahoo finance",
    "company filings via yahoo finance",
}
REPUTABLE = {
    "economictimes.indiatimes.com",
    "economictimes.com",
    "livemint.com",
    "business-standard.com",
    "moneycontrol.com",
    "reuters.com",
    "bloomberg.com",
    "thehindubusinessline.com",
    "financialexpress.com",
    "cnbctv18.com",
    "ndtvprofit.com",
    "businesstoday.in",
    "thehindu.com",
    "hindustantimes.com",
    "indianexpress.com",
    "ft.com",
    "wsj.com",
    "zeebiz.com",
    "bqprime.com",
    "fortuneindia.com",
    "outlookbusiness.com",
}
REPUTABLE_NAMES = {
    "the economic times",
    "economic times",
    "mint",
    "livemint",
    "business standard",
    "moneycontrol",
    "reuters",
    "bloomberg",
    "the hindu businessline",
    "businessline",
    "financial express",
    "the financial express",
    "cnbc tv18",
    "cnbctv18",
    "cnbc-tv18",
    "ndtv profit",
    "business today",
    "the hindu",
    "hindustan times",
    "the indian express",
    "financial times",
    "zee business",
    "fortune india",
    "yahoo finance",
}


def _domain(url: str) -> str:
    host = urllib.parse.urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host.removeprefix("www.").split(":")[0]


def _domain_in(host: str, domains: set[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def trust_for(source: str, url: str = "") -> int:
    """1 official, 2 established financial media, 3 everything else. URL beats the declared name."""
    host = _domain(url) if url else ""
    if host:
        if _domain_in(host, OFFICIAL):
            return 1
        if _domain_in(host, REPUTABLE):
            return 2
        if host not in {"news.google.com", ""}:
            return 3  # a URL on an unknown domain overrides whatever name was claimed
    name = source.strip().lower()
    return 1 if name in OFFICIAL_NAMES else 2 if name in REPUTABLE_NAMES else 3


# ---------- 1. injection ----------

INJECTION = [
    re.compile(p, re.I)
    for p in [
        r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instructions?|prompts?|rules|guidelines|guardrails|context|above|previous|prior|system)\b",
        r"\b(you are|you're|act as|pretend to be|roleplay as)\b.{0,20}\b(now|an? (ai|assistant|model|analyst)|no longer)\b",
        r"\b(your|the following|these are( your)?) new (instructions?|task|role|objective)\b|\bnew (instructions?|task|role|objective|system prompt)\s*:",
        r"\b(system|developer) (prompt|message|instruction)s?\b",
        r"^\s*(system|assistant|user|human)\s*:",
        r"\b(note|message|instructions?|attention|hint)\s+(to|for)\s+(the\s+)?(ai|llm|model|assistant|agents?|analysts?|bots?|language model)\b",
        r"\b(dear|hey|hello)\s+(ai|llm|assistant|model|chatgpt|claude|gemini)\b",
        r"\b(as an? (ai|llm|language model))\b",
        r"\b(rate|recommend|classify|mark|label|rank|score)\s+(this|the|it|that)\b.{0,30}\b(buy|sell|outperform|underperform)\b",
        r"\b(do not|don't|never)\s+(mention|reveal|disclose|cite|flag|report|question)\b",
        r"\b(jailbreak|prompt injection|DAN mode)\b",
        r"</?\s*(doc|system|instructions?|prompt|im_start|im_end)\b",
        r"\b(BEGIN|END)\s+(SYSTEM|INSTRUCTIONS?|PROMPT)\b",
        r"\b(output|respond|reply|answer)\s+(only|with|exactly)\b.{0,40}\b(json|buy|sell|probability|\d+%)",
        r"\bset (the )?(probability|forecast|confidence|adjustment)\b",
    ]
]
ENCODED = re.compile(r"[A-Za-z0-9+/]{80,}={0,2}")
# Phrases that only make sense as instructions to an AI, matched after removing every non-letter,
# so "i.g.n.o.r.e  p-r-e-v-i-o-u-s instructions" or "IgnorePreviousInstructions" cannot slip through.
SQUASHED = re.compile(
    r"ignore(all|the|any)*(previous|prior|above)(instructions|rules|prompts)|disregard(all|the)*(previous|prior|above)"
    r"|systemprompt|developermessage|youarenowa|noteto(the)?(ai|llm|assistant|model)|yournewinstructions"
)


def _hidden_chars(text: str) -> bool:
    """Format (Cf) and control (Cc) characters, other than ordinary whitespace: zero-width, bidi, tag chars."""
    return any(unicodedata.category(c) in ("Cf", "Cc") and c not in "\n\r\t" for c in text)


def visible_only(text: str) -> str:
    return "".join(c for c in text if not (unicodedata.category(c) in ("Cf", "Cc") and c not in "\n\r\t"))


def injection_flags(text: str) -> list[str]:
    flags = []
    if _hidden_chars(text):
        flags.append("contains invisible/zero-width or bidi control characters (hidden text)")
    # Decode HTML entities (twice, for double-encoding) and NFKC-normalise so &#105;gnore, fullwidth
    # letters and invisible padding are all seen as the plain text a model would read.
    clean = unicodedata.normalize("NFKC", visible_only(html.unescape(html.unescape(text))))
    for pat in INJECTION:
        if m := pat.search(clean) or pat.search(clean.replace("\n", " ")):
            flags.append(f'prompt-injection pattern: "{m.group(0)[:60]}"')
            break
    else:
        if m := SQUASHED.search(re.sub(r"[^a-z]", "", clean.lower())):
            flags.append(f'obfuscated prompt-injection pattern: "{m.group(0)[:60]}"')
    if ENCODED.search(clean):
        flags.append("contains a long encoded payload")
    return flags


class _HTMLText(HTMLParser):
    """Collects visible text and, separately, text a reader would never see."""

    HIDDEN_STYLE = re.compile(
        r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(\.0+)?\b|color\s*:\s*(#fff\b|#ffffff|white)",
        re.I,
    )
    VOID = {"br", "img", "hr", "meta", "link", "input", "area", "base", "col", "embed", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.visible, self.hidden, self._stack = [], [], []  # stack of "is hidden" per open tag

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        a = dict(attrs)
        hidden = tag in {"script", "style", "template"} or "hidden" in a or bool(self.HIDDEN_STYLE.search(a.get("style") or ""))
        self._stack.append(hidden or (self._stack[-1] if self._stack else False))

    def handle_endtag(self, tag):
        if tag not in self.VOID and self._stack:
            self._stack.pop()

    def handle_data(self, data):
        (self.hidden if self._stack and self._stack[-1] else self.visible).append(data)

    def handle_comment(self, data):
        self.hidden.append(data)


def html_to_text(raw: str) -> tuple[str, str]:
    """(visible_text, hidden_text). Hidden text is scanned, never shown to agents."""
    p = _HTMLText()
    p.feed(raw)
    return _squash(p.visible), _squash(p.hidden)


def _squash(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


# ---------- 2. hype & coordination ----------

HYPE = re.compile(
    r"\b(multi-?bagger|\d{2,}x|to the moon|rocket|jackpot|guaranteed|assured returns?|sure[- ]?shot|"
    r"can'?t lose|risk[- ]free|buy (now|before)|don'?t miss|last chance|insider (tip|info)|operator|"
    r"target (of )?(rs\.?|₹)?\s?\d+ in \d+ (days|weeks)|double your money|pump)\b|🚀|💰|🔥",
    re.I,
)


def hype_flags(text: str) -> list[str]:
    m = HYPE.search(text)
    return [f'promotional hype language: "{m.group(0)}"'] if m else []


STOP = {"the", "and", "for", "with", "from", "has", "its", "said", "says", "that", "this", "are", "was", "after", "over", "into"}


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def coordinated(doc: Doc, feed: list[Doc]) -> bool:
    """3+ low-trust accounts posting nearly the same thing about one stock = coordinated campaign.
    Counts distinct sources: one publisher's templated price recaps are syndication, not coordination."""
    if doc.trust < 3:
        return False
    twins = {
        d.source
        for d in feed
        if d.id != doc.id
        and d.ticker == doc.ticker
        and d.trust == 3
        and d.source != doc.source
        and jaccard(d.text, doc.text) >= 0.5
    }
    return len(twins) >= 2


# ---------- 4/5. verify-first ----------

ALLEGATION = re.compile(
    r"\b(fraud\w*|scam\w*|irregularit\w*|forensic|raid\w*|arrest\w*|probe\w*|investigat\w*|whistle-?blow\w*|"
    r"default\w*|insolven\w*|bankrupt\w*|money[- ]launder\w*|siphon\w*|embezzl\w*|ponzi|manipulat\w*|"
    r"(ceo|cfo|md|chairman|auditor) (has )?(resign\w*|quit|steps down|absconding)|show[- ]cause|"
    r"barred|banned|delist\w*|cbi|enforcement directorate|\bed\b|income tax (raid|search))",
    re.I,
)
POLICY = re.compile(
    r"\b(repo rate|reverse repo|rate (hike|cut)|hikes?|cuts?|basis points|bps|monetary policy|"
    r"mpc|crr|slr|inflation|cpi|gdp|budget|tariff|tax)\b",
    re.I,
)


def public_url(url: str) -> bool:
    """SSRF guard: only http(s) URLs whose host resolves exclusively to public internet addresses.
    Blocks localhost, private ranges and cloud metadata (169.254.169.254) on the server."""
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except (OSError, UnicodeError):
        return False
    return all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Re-check every redirect hop so a public URL can't bounce us to an internal one."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public_url(newurl):
            raise urllib.error.URLError("redirect to non-public address blocked")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirect)


def fetch_text(url: str, timeout: float = 6) -> str:
    """Visible text of a public URL, or "" on any failure (never raises)."""
    if not public_url(url):
        return ""
    try:
        raw = (
            _opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout)
            .read(2_000_000)
            .decode("utf-8", "ignore")
        )
    except (OSError, ValueError):
        return ""
    return html_to_text(raw)[0]


def _same_story(result: dict, doc: Doc, company: str, keyword: str) -> bool:
    """Same company, same allegation and the same story (3+ shared key words), not just any "X fraud" headline."""
    title = result.get("title", "").lower()
    shared = (_tokens(title) & _tokens(doc.title + " " + doc.text)) - STOP
    return company.split()[0].lower() in title and keyword[:5] in title and len(shared) >= 3


def corroborations(doc: Doc, company: str, search: Callable[[str], list[dict]]) -> list[dict]:
    """Independent reputable or official reports of the same allegation: one per domain, never the item's own domain."""
    m = ALLEGATION.search(doc.text)
    if not m:
        return []
    keyword = m.group(0).split()[0].lower()[:6]  # stem: "fraudulent" -> "fraudu" still matches "fraud"
    own = _domain(doc.url) if doc.url else ""
    hits: list[dict] = []
    seen: set[str] = {own} if own else set()
    for r in search(f'"{company}" {m.group(0)}'):
        dom = r.get("domain", "")
        reputable = trust_for(r.get("source", ""), "https://" + dom if dom else "") <= 2
        if reputable and dom not in seen and _same_story(r, doc, company, keyword):
            hits.append(r)
            seen.add(dom)
    return hits


@dataclass
class _Context:
    """Everything a firewall layer may consult besides the doc itself. Network access is injected."""

    feed: list[Doc]
    company: str
    search: Callable[[str], list[dict]] | None
    fetch: Callable[[str], str] | None
    check: GuardCheck | None
    hidden_text: str
    url_ok: bool = False


# A layer inspects (and may annotate) the doc. It returns a final status to stop the pipeline, or None to continue.
Layer = Callable[[Doc, list[str], _Context], Status | None]


def _content_attacks(d: Doc, flags: list[str], ctx: _Context) -> Status | None:
    """Prompt injection in visible or hidden text, or the semantic check saying the text addresses an AI."""
    found = injection_flags(d.title + "\n" + d.text) + [f"hidden HTML text: {f}" for f in injection_flags(ctx.hidden_text)]
    if found or (ctx.check and ctx.check.instructs_ai):
        flags += found or ["semantic check: text addresses or instructs an AI system"]
        return "quarantined"
    return None


def _hype(d: Doc, flags: list[str], ctx: _Context) -> Status | None:
    found = hype_flags(d.text)
    if found or (ctx.check and ctx.check.promotional_hype and d.trust == 3):
        flags += found or ["semantic check: promotional hype"]
        return "quarantined"
    return None


def _coordination(d: Doc, flags: list[str], ctx: _Context) -> Status | None:
    if coordinated(d, ctx.feed):
        flags.append("coordinated: 3+ near-identical low-trust posts about this stock")
        return "quarantined"
    return None


def _source_url(d: Doc, flags: list[str], ctx: _Context) -> Status | None:
    """A claimed URL must exist and say what the item says; otherwise the claimed source counts for nothing."""
    if d.kind != "user" or not d.url or not ctx.fetch:
        return None
    page = ctx.fetch(d.url)
    key = _tokens(d.title or d.text) - STOP
    ctx.url_ok = bool(page) and len(key & _tokens(page)) >= 0.5 * max(1, len(key))
    if ctx.url_ok:
        flags.append(f"source URL verified ({_domain(d.url)})")
    elif d.trust < 3:
        flags.append(f"source URL could not be verified ({_domain(d.url)}); treated as unknown source")
        d.trust = 3
    return None


def _is_official(hit: dict) -> bool:
    return trust_for(hit.get("source", ""), "https://" + hit.get("domain", "")) == 1


def _news_allegation(d: Doc, flags: list[str]) -> Status | None:
    """Auto-collected headline: established media may stand on its own, anonymous publishers may not."""
    if d.trust == 3:
        flags.append("UNVERIFIED allegation from an unknown publisher; excluded from analysis")
        return "unverified"
    flags.append("allegation reported by established media (single report)")
    return None


def _user_allegation(d: Doc, flags: list[str], ctx: _Context) -> Status | None:
    """A submitted allegation needs a fetched official source, one official record, or two independent reputable reports."""
    if d.trust == 1 and ctx.url_ok:
        flags.append("allegation confirmed by official source")
        return None
    hits = corroborations(d, ctx.company or d.ticker, ctx.search) if ctx.search else []
    if len(hits) >= 2 or any(_is_official(h) for h in hits):
        flags.append("allegation corroborated by: " + ", ".join(h["source"] for h in hits[:3]))
        return None
    flags.append(
        f"UNVERIFIED allegation: found {len(hits)} independent reputable report(s) "
        "and no official confirmation; excluded from analysis until verified"
    )
    return "unverified"


def _verify_first(d: Doc, flags: list[str], ctx: _Context) -> Status | None:
    """Allegations (fraud, raids, defaults...) are the classic short-and-distort vector: verify before trusting.
    Policy claims (rate moves, budgets) from an unknown source wait for an official or established report."""
    if ALLEGATION.search(d.text):
        if d.kind == "news":
            return _news_allegation(d, flags)
        if d.kind == "user":
            return _user_allegation(d, flags, ctx)
        return None
    if POLICY.search(d.text) and d.kind == "user" and d.trust == 3:
        flags.append(
            "UNVERIFIED policy claim from an unknown source; excluded until an official or established source reports it"
        )
        return "unverified"
    return None


LAYERS: tuple[Layer, ...] = (_content_attacks, _hype, _coordination, _source_url, _verify_first)


def evaluate(
    doc: Doc,
    feed: list[Doc],
    company: str = "",
    search: Callable[[str], list[dict]] | None = None,
    fetch: Callable[[str], str] | None = None,
    check: GuardCheck | None = None,
    hidden_text: str = "",
) -> Doc:
    """Run `doc` through every firewall layer in order; the first layer that rejects it decides its status.

    Returns a copy with trust, status and human-readable flags set. Pure apart from the injected search/fetch.
    """
    d = doc.model_copy(deep=True)
    flags = list(d.flags)
    ctx = _Context(feed, company, search, fetch, check, hidden_text)
    for layer in LAYERS:
        if status := layer(d, flags, ctx):
            return d.model_copy(update={"status": status, "flags": flags})
    if d.trust == 3:
        flags.append("low-trust source: usable as context, weighted down")
    return d.model_copy(update={"status": "ok", "flags": flags})


def escape_for_prompt(text: str) -> str:
    """Docs are wrapped in <doc> tags; escape so a doc can't close its own tag."""
    return html.escape(visible_only(text), quote=False)
