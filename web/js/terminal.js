// The trading-terminal frame: index bar, watchlist, quote header and candlestick chart.
import { $, api, app, dir, h, inr, pct, quoteOf, signed, state } from "./core.js";
import { openTicket } from "./ticket.js";

function select(ticker) {
  if (state.live || ticker === state.ticker) return;
  state.ticker = ticker;
  app.load();
}

export function renderIndices() {
  $("#indices").replaceChildren(...state.quotes.indices.map((i) => h("li", {},
    h("span", { class: "ix-name" }, i.name), h("span", { class: "ix-val" }, inr(i.ltp)),
    h("span", { class: `ix-chg ${dir(i.pct)}` }, `${signed(i.chg)} (${signed(i.pct * 100)}%)`))));
}

function watchRow(u) {
  const q = quoteOf(u.ticker);
  const on = u.ticker === state.ticker;
  return h("li", { class: `wl ${on ? "on" : ""}` },
    h("button", { class: "wl-main", "aria-current": on ? "true" : "false", onclick: () => select(u.ticker) },
      h("span", { class: "sym" }, u.ticker,
        u.probability != null ? h("span", { class: "ai", title: "Research desk forecast: chance of beating the NIFTY 50 in 4 weeks" }, `AI ${pct(u.probability)}`) : null),
      q ? h("span", { class: `pct ${dir(q.pct)}` }, `${signed(q.pct * 100)}%`) : null,
      h("span", { class: "nm" }, u.name),
      q ? h("span", { class: `ltp ${dir(q.pct)}` }, inr(q.ltp)) : null),
    h("span", { class: "wl-actions" },
      h("button", { class: "mini buy", "aria-label": `Buy ${u.ticker}`, onclick: () => openTicket(u.ticker, "BUY") }, "B"),
      h("button", { class: "mini sell", "aria-label": `Sell ${u.ticker}`, onclick: () => openTicket(u.ticker, "SELL") }, "S")));
}

/** Watchlist laid out the way Indian broker apps do it: symbol left, price and day change right, B/S on hover. */
export function renderRail() {
  const f = state.filter.trim().toLowerCase();
  const rows = state.data.universe.filter((u) => !f || `${u.ticker} ${u.name} ${u.sector}`.toLowerCase().includes(f));
  $("#watch-meta").textContent = `${rows.length} / ${state.data.universe.length} stocks · NSE`;
  $("#rail").replaceChildren(...rows.map(watchRow));
  if (!rows.length) $("#rail").append(h("li", { class: "hint wl-empty" }, "No stock matches. Try a ticker like SBIN or a sector like IT."));
  const sel = $("#add-ticker");
  if (!sel.options.length) {
    sel.append(h("option", { value: "MACRO" }, "Whole market"));
    for (const u of state.data.universe) sel.append(h("option", { value: u.ticker }, `${u.ticker} (${u.name})`));
  }
  sel.value = state.ticker;
}

export function renderQuoteHead() {
  const u = state.data.universe.find((x) => x.ticker === state.ticker);
  const q = quoteOf(state.ticker);
  $("#quotehead").replaceChildren(h("div", { class: "quote" },
    h("div", {}, h("h1", {}, u.name), h("p", { class: "sub" }, `${u.ticker} · NSE · ${u.sector}`)),
    q ? h("div", { class: "quote-px" },
      h("span", { class: "ltp-big" }, `₹${inr(q.ltp)}`),
      h("span", { class: `chg ${dir(q.pct)}` }, `${signed(q.chg)} (${signed(q.pct * 100)}%)`),
      h("span", { class: "hint" }, `as of ${state.quotes.as_of}`)) : null,
    h("div", { class: "quote-act" },
      h("button", { class: "btn buy", onclick: () => openTicket(state.ticker, "BUY") }, "Buy"),
      h("button", { class: "btn sell", onclick: () => openTicket(state.ticker, "SELL") }, "Sell"))));
}

/** Resolve a CSS colour token (which may use light-dark()) to a concrete colour the chart canvas understands. */
function token(name) {
  const probe = h("span", { style: `color: var(${name})` });
  document.body.append(probe);
  const c = getComputedStyle(probe).color;
  probe.remove();
  return c;
}

function renderRanges() {
  $("#ranges").replaceChildren(...["1M", "3M", "6M", "1Y", "2Y"].map((r) => h("button", {
    class: "range", "aria-pressed": r === state.range ? "true" : "false",
    onclick: () => { state.range = r; drawChart(); },
  }, r)));
}

let chart = null;

function paintChart(box, d) {
  if (chart) chart.remove();
  box.replaceChildren();
  const [muted, line, up, down, ma1, ma2, volc] = ["--muted", "--line", "--up", "--down", "--ma50", "--ma200", "--vol"].map(token);
  chart = window.LightweightCharts.createChart(box, {
    autoSize: true,
    layout: { background: { color: "transparent" }, textColor: muted, fontFamily: "IBM Plex Sans, sans-serif" },
    grid: { vertLines: { color: line }, horzLines: { color: line } },
    rightPriceScale: { borderColor: line }, timeScale: { borderColor: line },
    crosshair: { mode: 0 },
  });
  chart.addCandlestickSeries({ upColor: up, downColor: down, borderVisible: false, wickUpColor: up, wickDownColor: down }).setData(d.candles);
  const vol = chart.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false, color: volc });
  chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  vol.setData(d.candles.map((c) => ({ time: c.time, value: c.volume })));
  for (const [series, color] of [[d.ma50, ma1], [d.ma200, ma2]]) {
    chart.addLineSeries({ color, lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }).setData(series);
  }
  chart.timeScale().fitContent();
  $("#chart-legend").replaceChildren(h("span", { class: "lg ma50" }, "50-day average"), h("span", { class: "lg ma200" }, "200-day average"));
}

export async function drawChart() {
  state.charted = state.ticker;
  renderRanges();
  const box = $("#chart");
  if (!window.LightweightCharts) { box.replaceChildren(h("p", { class: "hint" }, "Chart library failed to load.")); return; }
  box.classList.add("sk");
  try {
    const d = await (await api(`/api/chart/${state.ticker}?range=${state.range}`)).json();
    paintChart(box, d);
  } catch (e) {
    box.replaceChildren(h("p", { class: "bad-text" }, `Chart unavailable: ${e.message}`));
  } finally {
    box.classList.remove("sk");
  }
}
