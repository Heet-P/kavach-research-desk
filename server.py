"""Kavach HTTP API and static frontend (one process, one container).

  GET  /api/state?ticker=     universe, feed, latest analysis, backtest, cost meter
  POST /api/feed              add a text or URL item to the live feed (it goes through the firewall)
  POST /api/feed/file         the same, for an uploaded .txt, .md, .html or .pdf
  POST /api/analyse/{ticker}  run the desk; Server-Sent Events stream the debate as it happens
  GET  /api/quotes            indices and watchlist prices
  GET  /api/chart/{ticker}    candles and moving averages
  POST /api/orders            risk-checked paper order
  GET  /api/account           paper holdings, P&L and orders
  GET  /api/portfolio         the desk's risk-managed model portfolio
  POST /api/drill             the three Market Shock scenarios through the live firewall

State is per browser session (X-Session header), so concurrent judges never see each other's feed.
Routes stay thin: the work happens in the `api` modules and the `desk` package.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from api import drill, feed, market, runner, trading
from api.ratelimit import rate_limit
from api.schemas import ChartRange, FeedItem, Order, Target, Ticker
from api.sessions import SessionDep
from desk import data
from desk.agents import DISCLAIMER

load_dotenv()  # local development reads GEMINI_API_KEY from .env (gitignored); real environment variables win

WEB = Path(__file__).parent / "web"
MAX_BODY = 6_000_000  # 5 MB upload limit plus multipart overhead

# The chart library injects one fixed <style> block (allowed by its exact hash, nothing else can be) and positions
# its canvases with inline style attributes. Scripts are 'self'-only: no inline or third-party script can run.
CSP = (
    "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
    "style-src 'self' https://fonts.googleapis.com 'sha256-3pRED1tOXas1FXFoPb9TGCjmYe9XQsmO9OV23khV2nY='; "
    "style-src-attr 'unsafe-inline'; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}

app = FastAPI(title="Kavach Research Desk", docs_url="/api/docs")


@app.middleware("http")
async def security(request: Request, call_next: Any) -> Response:
    """Refuse oversized bodies before reading them, and add protective headers to every response."""
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        return JSONResponse({"detail": "Request body too large."}, status_code=413)
    response: Response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"  # per-session data must never be cached by a proxy
    return response


@app.get("/api/state")
def state(s: SessionDep, ticker: Ticker = "HDFCBANK") -> dict[str, Any]:
    st = market.stats()
    latest, runs = s.latest(ticker), s.history.get(ticker, [])
    pooled_brier, pooled_n, _ = st["backtest"]["ALL"]
    return {
        "disclaimer": DISCLAIMER,
        "llm_ready": runner.llm() is not None,
        "sources": data.SOURCE_STATUS,
        "backtest": {"brier": pooled_brier, "n": pooled_n, "coin": 0.25, "stock": st["backtest"].get(ticker, (None,))[0]},
        "meter": runner.meter(),
        "universe": [
            {
                "ticker": t,
                "name": data.name_of(t),
                "sector": data.sector_of(t),
                "base_rate": st["p0"][t],
                "probability": a.probability if (a := s.latest(t)) else None,
            }
            for t in market.TICKERS
        ],
        "feed": [d.model_dump() for d in s.feed(ticker)],
        "analysis": runner.analysis_json(latest, runs[-2] if len(runs) > 1 else None) if latest else None,
    }


@app.post("/api/feed", dependencies=[rate_limit("feed")])
def add_item(item: FeedItem, s: SessionDep) -> dict[str, Any]:
    return feed.add(s, item)


@app.post("/api/feed/file", dependencies=[rate_limit("feed")])
def add_file(
    ticker: Annotated[Target, Form()],
    file: Annotated[UploadFile, File()],
    s: SessionDep,
    source: Annotated[str, Form(max_length=120)] = "",
    url: Annotated[str, Form(max_length=500)] = "",
) -> dict[str, Any]:
    text, hidden = feed.read_upload(file.filename or "", file.file.read(feed.MAX_UPLOAD + 1))
    title = Path(file.filename or "document").stem[:300]
    item = FeedItem(ticker=ticker, title=title, text=text[: feed.MAX_TEXT], source=source, url=url)
    return feed.add(s, item, hidden)


@app.post("/api/analyse/{ticker}", dependencies=[rate_limit("analyse")])
def analyse_stream(ticker: Ticker, s: SessionDep) -> StreamingResponse:
    model = runner.llm()
    if model is None:
        raise HTTPException(503, "No GEMINI_API_KEY configured on the server.")
    return StreamingResponse(
        runner.stream(s, ticker, model), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@app.get("/api/quotes")
def quotes() -> dict[str, Any]:
    return market.quotes()


@app.get("/api/chart/{ticker}")
def chart(ticker: Ticker, range: ChartRange = "6M") -> dict[str, Any]:  # noqa: A002 - public query parameter name
    return market.chart(ticker, range)


@app.post("/api/orders", dependencies=[rate_limit("orders")])
def place_order(o: Order, s: SessionDep) -> dict[str, Any]:
    return trading.place(s, o)


@app.get("/api/account")
def account(s: SessionDep) -> dict[str, Any]:
    return trading.account(s)


@app.get("/api/portfolio")
def portfolio(s: SessionDep) -> dict[str, Any]:
    return trading.model_portfolio(s)


@app.post("/api/drill", dependencies=[rate_limit("drill")])
def run_drill(s: SessionDep, inject: bool = False) -> list[dict[str, Any]]:
    return drill.run(s, inject)


app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html")
