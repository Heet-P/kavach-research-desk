// Entry point: loads data, wires navigation, and binds the late-bound app actions the views share.
import { $, api, app, getJSON, h, state } from "./core.js";
import { renderDesk, renderMeter } from "./desk.js";
import { initFeed, renderFeed } from "./feed.js";
import { renderDrill, renderHoldings, renderOrders, renderPortfolio } from "./pages.js";
import { drawChart, renderIndices, renderQuoteHead, renderRail } from "./terminal.js";
import { initTicket } from "./ticket.js";

const QUOTE_REFRESH_MS = 60_000; // the server caches market data for 15 minutes

/** Fetch session state (and quotes on first load), then render every dashboard panel. */
async function load() {
  const [st, q] = await Promise.all([
    getJSON(`/api/state?ticker=${state.ticker}`),
    state.quotes ? Promise.resolve(state.quotes) : getJSON("/api/quotes"),
  ]);
  state.data = st;
  state.quotes = q;
  $("#disclaimer").textContent = st.disclaimer;
  renderMeter(st.meter);
  renderIndices();
  renderRail();
  renderQuoteHead();
  if (state.charted !== state.ticker) drawChart();
  renderDesk();
  renderFeed();
}

const PAGES = { orders: renderOrders, holdings: renderHoldings, portfolio: renderPortfolio };

function show(view) {
  for (const b of document.querySelectorAll(".view")) b.setAttribute("aria-current", b.dataset.view === view ? "page" : "false");
  for (const p of document.querySelectorAll("[data-panel]")) p.hidden = p.dataset.panel !== view;
  const panel = $(`[data-panel="${view}"]`);
  if (PAGES[view]) PAGES[view]().catch((e) => panel.replaceChildren(h("p", { class: "bad-text" }, e.message)));
  if (view === "drill" && !panel.childElementCount) renderDrill(null);
}

async function refreshQuotes() {
  try {
    state.quotes = await (await api("/api/quotes")).json();
    renderIndices();
    renderRail();
    renderQuoteHead();
  } catch { /* keep showing the last quotes; the next refresh will retry */ }
}

app.load = load;
app.show = show;
initFeed();
initTicket();
for (const b of document.querySelectorAll(".view")) b.addEventListener("click", () => show(b.dataset.view));
$("#search").addEventListener("input", (e) => { state.filter = e.target.value; renderRail(); });
setInterval(refreshQuotes, QUOTE_REFRESH_MS);

// First paint: skeletons shaped like the real desk while live data loads
$("#desk").replaceChildren(h("div", { class: "sk big" }), h("section", { class: "forecast" }, h("div", { class: "sk big" }), h("div", { class: "sk bar" })),
  h("div", { class: "sk line" }), h("div", { class: "sk line" }), h("div", { class: "sk line short" }));
load().catch((e) => $("#desk").replaceChildren(h("p", { class: "bad-text", role: "alert" }, `Could not load market data: ${e.message}`)));
