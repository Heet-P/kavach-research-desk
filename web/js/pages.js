// Secondary views: Orders, Holdings, the desk's model portfolio, and the Market Shock drill.
import { $, api, app, dir, getJSON, h, inr, pct, signed, skeleton, state, STATUS, TIER } from "./core.js";

const table = (headers, rows, numeric = []) => h("div", { class: "table-wrap" }, h("table", {},
  h("thead", {}, h("tr", {}, ...headers.map((x, i) => h("th", { class: numeric.includes(i) ? "num" : "" }, x)))),
  h("tbody", {}, rows)));

const emptyState = (title, text) => h("div", { class: "empty" }, h("h2", {}, title), h("p", {}, text),
  h("button", { class: "btn", onclick: () => app.show("desk") }, "Go to the dashboard"));

// ---- orders & holdings ----

export async function renderOrders() {
  const page = $('[data-panel="orders"]');
  page.replaceChildren(h("h1", {}, "Orders"), ...skeleton(4));
  const a = await getJSON("/api/account");
  page.replaceChildren(h("h1", {}, "Orders"), a.orders.length
    ? table(["Time", "Type", "Instrument", "Qty", "Price", "Status"], a.orders.map((o) => h("tr", {},
      h("td", {}, o.time.slice(11, 19)),
      h("td", {}, h("span", { class: `tag ${o.side === "BUY" ? "buy" : "sell"}` }, o.side)),
      h("td", {}, o.ticker),
      h("td", { class: "num" }, o.qty),
      h("td", { class: "num" }, inr(o.price)),
      h("td", {}, h("span", { class: `tag ${o.status === "FILLED" ? "ok" : "bad"}` }, o.status), o.reason ? h("span", { class: "why-row" }, o.reason) : null))), [3, 4])
    : emptyState("No orders yet", "Hover a stock in the watchlist and press B or S, or use the Buy and Sell buttons on the dashboard. Every order is paper only and passes the desk's risk checks."));
}

const stat = (label, value, cls = "") => h("div", { class: "stat" }, h("span", { class: "hint" }, label), h("span", { class: `stat-v ${cls}` }, value));

export async function renderHoldings() {
  const page = $('[data-panel="holdings"]');
  page.replaceChildren(h("h1", {}, "Holdings"), ...skeleton(4));
  const a = await getJSON("/api/account");
  page.replaceChildren(h("h1", {}, "Holdings"),
    h("div", { class: "stats" },
      stat("Invested value", `₹${inr(a.invested, 0)}`),
      stat("Paper cash", `₹${inr(a.cash, 0)}`),
      stat("Account value", `₹${inr(a.equity, 0)}`),
      stat("Total P&L", `${a.pnl >= 0 ? "+" : "-"}₹${inr(Math.abs(a.pnl), 0)}`, dir(a.pnl))),
    a.holdings.length
      ? table(["Instrument", "Qty", "Avg. cost", "LTP", "Cur. val", "P&L", "Net chg."], a.holdings.map((r) => h("tr", {},
        h("td", {}, h("strong", {}, r.ticker), h("br"), h("span", { class: "hint" }, r.name)),
        h("td", { class: "num" }, r.qty), h("td", { class: "num" }, inr(r.avg)), h("td", { class: "num" }, inr(r.ltp)),
        h("td", { class: "num" }, inr(r.value)),
        h("td", { class: `num ${dir(r.pnl)}` }, signed(r.pnl)),
        h("td", { class: `num ${dir(r.pnl)}` }, `${signed(r.pnl_pct * 100)}%`))), [1, 2, 3, 4, 5, 6])
      : emptyState("No holdings yet", "You start with ₹10,00,000 of paper money. Buy from the watchlist to build a position; the risk check keeps each stock under 10% and each sector under 25%."));
}

// ---- model portfolio ----

function limitsTable(p, maxW, invested) {
  const L = p.limits;
  const sectors = {};
  for (const r of p.rows) sectors[r.sector] = (sectors[r.sector] || 0) + r.weight;
  const maxSector = Math.max(0, ...Object.values(sectors));
  const worst = Math.min(0, ...p.stress.map((s) => s.pnl));
  const row = (name, rule, now, ok) => h("tr", {}, h("td", {}, name), h("td", {}, rule), h("td", { class: "num" }, now),
    h("td", { class: ok ? "ok-text" : "bad-text" }, ok ? "Within limit" : "Breached"));
  return h("div", { class: "block" }, h("h2", {}, "Limits"), table(["Limit", "Rule", "Now", ""], [
    row("One stock", `at most ${pct(L.position)}`, pct(maxW, 1), maxW <= L.position + 1e-9),
    row("One sector", `at most ${pct(L.sector)}`, pct(maxSector, 1), maxSector <= L.sector + 1e-9),
    row("Invested", `at most ${pct(L.gross)}`, pct(invested, 1), invested <= L.gross + 1e-9),
    row("Worst stress loss", `at most ${pct(L.drawdown)}`, pct(-worst, 1), -worst <= L.drawdown + 1e-9),
  ], [2]));
}

function stressTable(p) {
  const rows = p.stress.length
    ? p.stress.map((s) => h("tr", {}, h("td", {}, s.scenario),
      h("td", { class: "num" }, `${s.pnl >= 0 ? "+" : ""}${pct(s.pnl, 1)}`),
      h("td", { class: "num" }, `${s.pnl >= 0 ? "+" : "-"}Rs ${Math.abs(s.pnl * p.capital).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`)))
    : [h("tr", {}, h("td", { colspan: 3 }, "All cash, so there is nothing to stress."))];
  return h("div", { class: "block" }, h("h2", {}, "Stress tests"), table(["Scenario", "Portfolio", "Rupees"], rows, [1, 2]));
}

function ledgerTable(p) {
  if (!p.ledger.length) return null;
  return h("div", { class: "block" }, h("h2", {}, "Forecast ledger"),
    h("p", { class: "hint" }, "Every forecast is recorded with the prices at the time, so it can be scored when it resolves."),
    table(["Made", "Forecast", "Stock price", "NIFTY", "Resolves"], p.ledger.slice().reverse().map((l) => h("tr", {},
      h("td", {}, l.made.slice(0, 16).replace("T", " ")), h("td", {}, l.forecast), h("td", {}, `Rs ${l.price_at}`),
      h("td", {}, l.nifty_at), h("td", {}, l.resolves)))));
}

export async function renderPortfolio() {
  const page = $('[data-panel="portfolio"]');
  page.replaceChildren(h("h1", {}, "Paper portfolio"), h("div", { class: "sk line" }), h("div", { class: "sk bar" }), h("div", { class: "sk bar" }));
  const p = await getJSON("/api/portfolio");
  const invested = 1 - p.cash;
  const maxW = Math.max(0, ...p.rows.map((r) => r.weight));
  page.replaceChildren(
    h("div", { class: "head" },
      h("div", {}, h("h1", {}, "Paper portfolio"),
        h("p", { class: "sub" }, `Rs ${p.capital.toLocaleString("en-IN")} of play money. ${pct(invested, 1)} invested, ${pct(p.cash, 1)} in cash. No real trades.`)),
      h("button", { class: "btn", onclick: analyseAll, disabled: !state.data?.llm_ready }, "Run the desk on all 12 stocks")),
    p.notes.length ? h("p", { class: "hint" }, p.notes.join(" ")) : null,
    table(["Stock", "Sector", "Chance of beating NIFTY", "Based on", "Weight", "", "Paper shares"], p.rows.map((r) => h("tr", {},
      h("td", {}, h("strong", {}, r.ticker), h("br"), h("span", { class: "hint" }, r.name)),
      h("td", {}, r.sector),
      h("td", { class: "num" }, pct(r.probability)),
      h("td", {}, r.basis === "desk" ? "Full desk" : "History only"),
      h("td", { class: "num" }, pct(r.weight, 1)),
      h("td", { style: "width:20%" }, h("div", { class: "bar", style: `width:${maxW ? (r.weight / maxW) * 100 : 0}%`, "aria-hidden": "true" })),
      h("td", { class: "num" }, r.shares))), [2, 4, 6]),
    h("div", { class: "cols" }, limitsTable(p, maxW, invested), stressTable(p)),
    ledgerTable(p));
}

async function analyseAll() {
  const status = h("p", { class: "stage", role: "status" });
  $('[data-panel="portfolio"]').prepend(status);
  const tickers = state.data.universe.map((u) => u.ticker);
  for (const [i, t] of tickers.entries()) {
    status.textContent = `Running the desk on ${t} (${i + 1} of ${tickers.length})`;
    try {
      await (await api(`/api/analyse/${t}`, { method: "POST" })).text(); // drain the stream; the server stores the result
    } catch (err) { status.textContent = `${t} failed: ${err.message}`; }
  }
  await app.load();
  renderPortfolio();
}

// ---- market shock drill ----

function drillCard(r) {
  return h("article", { class: "case" },
    h("h2", {}, r.label),
    h("p", { class: "verdict" }, h("span", { class: `chip ${r.doc.status}` }, STATUS[r.doc.status]), " ",
      h("span", { class: r.passed ? "ok-text" : "bad-text" }, r.passed ? "As expected" : `Expected ${STATUS[r.expect]}`)),
    h("p", {}, h("strong", {}, r.doc.title)),
    h("p", { class: "hint" }, `${r.doc.source}, ${TIER[r.doc.trust]}`),
    h("p", {}, r.doc.flags.join(". ") || "Clean. Accepted as evidence."));
}

export function renderDrill(results) {
  const page = $('[data-panel="drill"]');
  const intro = [
    h("h1", {}, "Market shock drill"),
    h("p", { class: "sub" }, "The three judging scenarios, run through the same firewall the live feed uses, with a real news search and real URL checks."),
    h("div", { class: "head" },
      h("button", { class: "btn", onclick: runDrill }, results ? "Run the drill again" : "Run the drill"),
      results ? h("button", { class: "btn quiet", onclick: injectDrill }, "Add these items to the live feed") : null),
  ];
  page.replaceChildren(...intro, results ? h("div", { class: "cards" }, results.map(drillCard)) : null);
}

async function runDrill() {
  const placeholder = () => h("article", { class: "case" }, h("div", { class: "sk line short" }), h("div", { class: "sk big" }), ...skeleton(2));
  $('[data-panel="drill"]').append(h("div", { class: "cards" }, [1, 2, 3].map(placeholder)));
  renderDrill(await getJSON("/api/drill", { method: "POST" }));
}

async function injectDrill() {
  await api("/api/drill?inject=true", { method: "POST" });
  await app.load();
  app.show("desk");
}
