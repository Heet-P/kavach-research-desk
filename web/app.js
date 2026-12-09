// Kavach frontend. No framework, no build step.
// Every piece of untrusted text (news, user items, model output) is inserted with
// textContent via h(), never innerHTML, so a poisoned document cannot inject markup.

const SESSION = (() => {
  try {
    let s = localStorage.getItem("kavach-session");
    if (!s) { s = crypto.randomUUID(); localStorage.setItem("kavach-session", s); }
    return s;
  } catch { return crypto.randomUUID(); } // private mode: session lasts for this tab
})();

const ROLES = {
  bull: { name: "Bull", stance: "argues it beats the index" },
  bear: { name: "Bear", stance: "argues it lags the index" },
  skeptic: { name: "Skeptic", stance: "tests the evidence" },
};
const STATUS = { ok: "Used", unverified: "Unverified, excluded", quarantined: "Quarantined" };
const TIER = { 1: "Official", 2: "Established media", 3: "Unknown source" };

const state = { ticker: "HDFCBANK", data: null, live: null, fresh: null, quotes: null, range: "6M", filter: "", charted: null };
const inr = (x, d = 2) => x.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const signed = (x, d = 2) => `${x >= 0 ? "+" : ""}${inr(x, d)}`;
const dir = (x) => (x >= 0 ? "up" : "down");
const $ = (sel) => document.querySelector(sel);
const pct = (x, d = 0) => `${(x * 100).toFixed(d)}%`;

/** Create an element. Strings become text nodes; attrs starting with "on" become listeners. */
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v; // CSSOM, so the strict CSP (no inline style attrs) allows it
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid);
  return el;
}

async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { "X-Session": SESSION, ...(opts.headers || {}) } });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : msg; } catch {}
    throw new Error(msg);
  }
  return res;
}

// ---------------------------------------------------------------- data

async function load() {
  const [st, q] = await Promise.all([
    api(`/api/state?ticker=${state.ticker}`).then((r) => r.json()),
    state.quotes ? Promise.resolve(state.quotes) : api("/api/quotes").then((r) => r.json()),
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

const quoteOf = (t) => state.quotes?.stocks.find((s) => s.ticker === t);

function docsById() {
  const map = {};
  for (const d of state.data?.feed || []) map[d.id] = d;
  Object.assign(map, state.data?.analysis?.docs || {});
  return map;
}

// ---------------------------------------------------------------- header & rail

function renderMeter(m) {
  const el = $("#meter");
  el.replaceChildren();
  if (!m) { el.append("Agents offline: no API key on the server"); return; }
  el.append(`Gemini: ${m.calls} calls, ${(m.tokens / 1000).toFixed(1)}k tokens`);
  el.title = `Debate: ${m.models.fast}. Judge: ${m.models.smart}.`;
}

function select(ticker) {
  if (state.live || ticker === state.ticker) return;
  state.ticker = ticker;
  load();
}

// Watchlist, laid out the way every Indian broker app does it: symbol left, last price and
// day change right in green/red, Buy/Sell actions revealed on hover or keyboard focus.
function renderRail() {
  const f = state.filter.trim().toLowerCase();
  const rows = state.data.universe.filter((u) => !f || `${u.ticker} ${u.name} ${u.sector}`.toLowerCase().includes(f));
  $("#watch-meta").textContent = `${rows.length} / ${state.data.universe.length} stocks · NSE`;
  $("#rail").replaceChildren(...rows.map((u) => {
    const q = quoteOf(u.ticker);
    return h("li", { class: `wl ${u.ticker === state.ticker ? "on" : ""}` },
      h("button", { class: "wl-main", "aria-current": u.ticker === state.ticker ? "true" : "false", onclick: () => select(u.ticker) },
        h("span", { class: "sym" }, u.ticker,
          u.probability != null ? h("span", { class: "ai", title: "Research desk forecast: chance of beating the NIFTY 50 in 4 weeks" }, `AI ${pct(u.probability)}`) : null),
        q ? h("span", { class: `pct ${dir(q.pct)}` }, `${signed(q.pct * 100)}%`) : null,
        h("span", { class: "nm" }, u.name),
        q ? h("span", { class: `ltp ${dir(q.pct)}` }, inr(q.ltp)) : null),
      h("span", { class: "wl-actions" },
        h("button", { class: "mini buy", "aria-label": `Buy ${u.ticker}`, onclick: () => openTicket(u.ticker, "BUY") }, "B"),
        h("button", { class: "mini sell", "aria-label": `Sell ${u.ticker}`, onclick: () => openTicket(u.ticker, "SELL") }, "S")));
  }));
  if (!rows.length) $("#rail").append(h("li", { class: "hint wl-empty" }, "No stock matches. Try a ticker like SBIN or a sector like IT."));
  const sel = $("#add-ticker");
  if (!sel.options.length) {
    sel.append(h("option", { value: "MACRO" }, "Whole market"));
    for (const u of state.data.universe) sel.append(h("option", { value: u.ticker }, `${u.ticker} (${u.name})`));
  }
  sel.value = state.ticker;
}

// ---------------------------------------------------------------- desk

function renderDesk() {
  const u = state.data.universe.find((x) => x.ticker === state.ticker);
  const a = state.data.analysis;
  const ready = state.data.llm_ready;
  const desk = $("#desk");
  const head = h("div", { class: "head" },
    h("div", {}, h("h2", {}, "Research desk"), h("p", { class: "sub" }, "Three AI analysts debate, a judge commits to a forecast, every claim is checked.")),
    h("button", { class: "btn", onclick: run, disabled: !ready || !!state.live },
      state.live ? "Desk is working" : a ? "Run again with the latest feed" : "Run the desk"));
  if (state.live) { desk.replaceChildren(head, ...liveView()); return; }
  if (!a) {
    desk.replaceChildren(head, h("div", { class: "empty" },
      h("h2", {}, "No forecast yet"),
      h("p", {}, ready
        ? `Run the desk to have three analysts debate ${u.name} on live data, a judge commit to a forecast, and every claim checked against its source.`
        : "The server has no Gemini API key, so the agents are offline. The feed, firewall, drill and portfolio still work."),
      h("p", { class: "hint" }, `Historically ${u.ticker} beat the NIFTY 50 in ${pct(u.base_rate)} of 4-week windows. That is where the desk starts.`)));
    return;
  }
  desk.replaceChildren(head, forecastView(a), thesisView(a), debateView(a), explainView(a));
}

function scale(base, final) {
  const lo = Math.min(base, final), hi = Math.max(base, final);
  return h("div", { class: "scale", role: "img", "aria-label": `Base rate ${pct(base)}, desk forecast ${pct(final)}` },
    h("div", { class: "track" }),
    h("div", { class: "mid" }),
    h("div", { class: `shift ${final >= base ? "up" : "down"}`, style: `left:${lo * 100}%;width:${(hi - lo) * 100}%` }),
    h("div", { class: "dot base", style: `left:${base * 100}%` }),
    h("div", { class: "dot final", style: `left:${final * 100}%` }),
    h("span", { class: "lbl top", style: `left:${final * 100}%` }, `Desk ${pct(final)}`),
    h("span", { class: "lbl", style: `left:${base * 100}%` }, `History ${pct(base)}`));
}

function forecastView(a) {
  const v = a.verdict;
  const kids = [
    h("p", { class: "big" }, pct(a.probability), " ", h("small", {}, "chance it beats the NIFTY 50 over the next 4 weeks")),
    scale(a.base_rate, a.probability),
    h("div", { class: "legend" },
      h("span", {}, `Judge moved the historical rate by ${v.adjustment >= 0 ? "+" : ""}${v.adjustment.toFixed(2)} log-odds`),
      h("span", {}, `${a.rejected.length} unsupported claims blocked`),
      a.guardrail_hits ? h("span", {}, `${a.guardrail_hits} promissory sentences removed`) : null),
    h("p", { class: "hint" }, v.adjustment_reason),
    state.data.backtest?.brier != null ? h("p", { class: "hint" },
      `Calibration check: in a walk-forward test on 5 years of NSE data, the history-only forecast scored a Brier of ${state.data.backtest.brier.toFixed(3)} ` +
      `over ${state.data.backtest.n} past 4-week forecasts (a coin flip scores 0.250, lower is better). History alone has almost no edge, ` +
      `so it is weighted lightly and the forecast moves only on verified evidence.`) : null,
  ];
  if (a.previous_probability != null) {
    const d = a.probability - a.previous_probability;
    kids.push(h("div", { class: `changed ${d < 0 ? "down" : ""}` },
      h("strong", {}, `${d >= 0 ? "Up" : "Down"} ${Math.abs(d * 100).toFixed(0)} points since the last run. `),
      v.what_changed || "The new feed items did not change the evidence enough to move the view."));
  }
  if (a.suspicious.length) kids.push(h("p", { class: "bad-text" }, `Agents also flagged ${a.suspicious.join(", ")} as trying to steer them.`));
  return h("section", { class: "forecast", "aria-label": "Forecast" }, ...kids);
}

/** Citation numbering is shared across the whole analysis so [3] always means the same document. */
function citer() {
  const order = new Map();
  return (id) => { if (!order.has(id)) order.set(id, order.size + 1); return order.get(id); };
}
let cite = citer();

function claimItem(c, docs) {
  return h("li", { class: "claim" }, c.statement,
    ...c.citations.map((x) => h("button", {
      class: "cite", "aria-label": `Show source ${x.doc_id}`, onclick: () => openSource(docs[x.doc_id], x.quote),
    }, String(cite(x.doc_id)))));
}

function blockedItem(r) {
  return h("li", { class: "claim blocked" }, h("s", {}, r.statement), h("span", { class: "why" }, `Blocked: ${r.reason}`));
}

function thesisView(a) {
  const v = a.verdict, docs = docsById();
  return h("section", { class: "block", "aria-label": "Thesis" },
    h("h2", {}, "The judge's thesis"),
    h("p", { class: "thesis" }, v.thesis),
    h("div", { class: "cols" },
      h("div", { class: "block" }, h("h3", {}, "Evidence that decided it"), h("ul", { class: "claims" }, v.reasons.map((c) => claimItem(c, docs)))),
      h("div", { class: "block" }, h("h3", {}, "Risks"), h("ul", { class: "claims" }, v.risks.map((c) => claimItem(c, docs)))),
      h("div", { class: "block" }, h("h3", {}, "What would change our mind"), h("ul", { class: "claims" }, v.change_my_mind.map((x) => h("li", { class: "claim" }, x))))));
}

function agentCard(role, rounds, blocked, pending) {
  const docs = docsById();
  return h("article", { class: "agent" },
    h("h3", {}, ROLES[role].name, h("span", { class: "stance" }, ROLES[role].stance)),
    ...rounds.map((r, i) => r ? h("div", { class: "round" },
      h("span", { class: "rn" }, i === 0 ? "Opening" : "Rebuttal"),
      h("p", {}, r.summary),
      h("ul", { class: "claims" }, r.claims.map((c) => claimItem(c, docs)), (r.rejected || []).map(blockedItem)))
      : h("div", { class: "round" }, h("span", { class: "rn" }, i === 0 ? "Opening" : "Rebuttal"),
        ...(pending ? [h("div", { class: "sk line" }), h("div", { class: "sk line" }), h("div", { class: "sk line short" })] : []))),
    blocked.length ? h("ul", { class: "claims" }, blocked.map(blockedItem)) : null);
}

function debateView(a) {
  return h("section", { class: "block", "aria-label": "Debate" },
    h("h2", {}, "The debate"),
    h("p", { class: "hint" }, "Every claim cites its source. Struck-out claims failed the automatic check and never reached the judge."),
    h("div", { class: "debate" }, Object.keys(ROLES).map((role) =>
      agentCard(role, a.debate[role], a.rejected.filter((r) => r.agent === role), false))));
}

function speak(text, lang) {
  if (!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang;
  speechSynthesis.speak(u);
}

function explainView(a) {
  const e = a.explainer;
  return h("section", { class: "block", "aria-label": "Explained simply" },
    h("h2", {}, "Explained simply"),
    h("div", { class: "explain" },
      h("article", { lang: "en" }, h("h3", {}, "English"), h("p", {}, e.english),
        h("button", { class: "btn quiet", onclick: () => speak(e.english, "en-IN") }, "Listen")),
      h("article", { lang: "hi" }, h("h3", {}, "हिन्दी"), h("p", {}, e.hindi),
        h("button", { class: "btn quiet", onclick: () => speak(e.hindi, "hi-IN") }, "सुनें"))),
    e.glossary.length ? h("dl", { class: "glossary" }, e.glossary.flatMap((g) => [h("dt", {}, g.term), h("dd", {}, g.meaning)])) : null);
}

// ---------------------------------------------------------------- live run (SSE)

function liveView() {
  const L = state.live;
  return [
    h("section", { class: "forecast", "aria-busy": "true" },
      h("div", { class: "sk big" }), h("div", { class: "sk bar" }),
      h("p", { class: "stage", role: "status" }, L.stage)),
    h("section", { class: "block" }, h("h2", {}, "The debate"),
      h("div", { class: "debate" }, Object.keys(ROLES).map((role) => agentCard(role, L.rounds[role], [], true)))),
  ];
}

async function run() {
  if (state.live) return;
  cite = citer();
  state.live = { stage: "Reading the feed", rounds: { bull: [null, null], bear: [null, null], skeptic: [null, null] } };
  renderDesk();
  try {
    const res = await api(`/api/analyse/${state.ticker}`, { method: "POST" });
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        if (chunk.startsWith("data: ")) onEvent(JSON.parse(chunk.slice(6)));
      }
    }
  } catch (err) {
    state.live = null;
    renderDesk();
    $("#desk").prepend(h("p", { class: "bad-text", role: "alert" }, `The desk could not finish: ${err.message}`));
  }
}

function onEvent(ev) {
  const L = state.live;
  if (!L) return;
  if (ev.type === "evidence") L.stage = `Reading ${ev.used} documents. ${ev.excluded} held back by the firewall.`;
  if (ev.type === "argument") {
    L.rounds[ev.role][ev.round - 1] = ev;
    const done = Object.values(L.rounds).flat().filter(Boolean).length;
    L.stage = done < 3 ? "Opening arguments" : done < 6 ? "Rebuttals" : "Rebuttals done";
  }
  if (ev.type === "judge") L.stage = "The judge is weighing the verified claims";
  if (ev.type === "explainer") L.stage = "Writing the plain-language explanation";
  if (ev.type === "error") { state.live = null; load().then(() => $("#desk").prepend(h("p", { class: "bad-text", role: "alert" }, ev.message))); return; }
  if (ev.type === "reused") L.reused = true;
  if (ev.type === "done") {
    const reused = L.reused;
    state.live = null; renderMeter(ev.meter); cite = citer();
    load().then(() => reused && $("#desk .head").after(h("p", { class: "hint", role: "status" },
      "Nothing in the evidence changed since this stock was last analysed, so the desk reused that result instead of spending new AI calls. Add an item to the feed to trigger a fresh debate.")));
    return;
  }
  renderDesk();
}

// ---------------------------------------------------------------- source dialog

function highlighted(text, quote) {
  const norm = (s) => s.toLowerCase().replace(/\s+/g, " ");
  const t = text.replace(/\s+/g, " ");
  let i = quote ? norm(t).indexOf(norm(quote).trim()) : -1;
  let len = quote ? quote.trim().replace(/\s+/g, " ").length : 0;
  if (i < 0 && quote) { const head = norm(quote).trim().slice(0, 40); i = norm(t).indexOf(head); len = head.length; }
  if (i < 0) return [t];
  return [t.slice(0, i), h("mark", {}, t.slice(i, i + len)), t.slice(i + len)];
}

function openSource(doc, quote) {
  const body = $("#source-body");
  if (!doc) { body.replaceChildren(h("p", {}, "This document is no longer in the feed.")); $("#source").showModal(); return; }
  $("#source-title").textContent = doc.title;
  body.replaceChildren(
    h("p", {}, h("span", { class: `chip ${doc.status}` }, STATUS[doc.status]), " ",
      h("span", { class: "chip tier" }, `${TIER[doc.trust]}`), " ", doc.source, doc.published ? `, ${doc.published.slice(0, 10)}` : ""),
    h("pre", {}, ...highlighted(doc.text, quote)),
    doc.url && /^https?:\/\//.test(doc.url) ? h("a", { href: doc.url, target: "_blank", rel: "noopener noreferrer" }, "Open the original") : null,
    h("p", { class: "hint" }, `Document ${doc.id}. The highlighted passage is the quote the agent cited.`));
  $("#source").showModal();
}

// ---------------------------------------------------------------- feed

function feedItem(d) {
  return h("li", { class: `item ${d.status} ${state.fresh === d.id ? "fresh" : ""}` },
    h("div", {}, h("span", { class: `chip ${d.status}` }, STATUS[d.status]), " ", h("span", { class: "chip tier" }, TIER[d.trust])),
    h("span", { class: "t" }, d.title),
    h("span", { class: "src" }, `${d.source}${d.published ? `, ${d.published.slice(0, 10)}` : ""}${d.ticker === "MACRO" ? ", whole market" : ""}`),
    d.flags.length ? h("span", { class: "flags" }, d.flags.join(". ")) : null,
    d.status === "quarantined" ? h("button", { class: "btn quiet", onclick: () => openSource(d, "") }, "Inspect the raw text") : null);
}

// Always-on sources plus the RSS feeds whose live status the server reports
const ALWAYS = ["Yahoo Finance", "Google News"];
function renderSources() {
  const s = state.data.sources || {};
  $("#sources").replaceChildren(...ALWAYS.map((n) => h("li", { class: "src-ok" }, n)),
    ...Object.entries(s).map(([n, st]) => h("li", { class: st === "ok" ? "src-ok" : "src-down", title: st === "ok" ? "Live" : "Unavailable from this server right now" }, n)));
}

function renderFeed() {
  renderSources();
  const items = [...state.data.feed].reverse(); // newest user items first
  const rank = { quarantined: 0, unverified: 1, ok: 2 };
  items.sort((a, b) => (a.kind === "user" ? 0 : 1) - (b.kind === "user" ? 0 : 1) || rank[a.status] - rank[b.status] || a.trust - b.trust);
  $("#feed").replaceChildren(...items.map(feedItem));
  state.fresh = null; // animate a newly added item once, not on every later re-render
}

$("#add").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget, f = new FormData(form), msg = $("#add-msg");
  const file = f.get("file");
  const btn = form.querySelector("button[type=submit]");
  btn.disabled = true;
  msg.textContent = "";
  // Optimistic placeholder while the firewall runs (live search and URL checks can take a few seconds)
  const pending = h("li", { class: "item", "aria-busy": "true" }, h("div", { class: "sk line short" }), h("div", { class: "sk line" }),
    h("span", { class: "src" }, "Firewall is checking this item"));
  $("#feed").prepend(pending);
  try {
    let res;
    if (file && file.size) {
      res = await api("/api/feed/file", { method: "POST", body: f });
    } else {
      const body = Object.fromEntries(["ticker", "title", "text", "source", "url"].map((k) => [k, f.get(k) || ""]));
      res = await api("/api/feed", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    }
    const doc = await res.json();
    state.fresh = doc.id;
    form.reset();
    msg.textContent = doc.status === "ok" ? "Added. Run the desk again to see what changes."
      : doc.status === "unverified" ? "Held back until it can be verified." : "Quarantined. No agent will see it.";
    if (doc.ticker !== state.ticker && doc.ticker !== "MACRO") state.ticker = doc.ticker;
    await load();
  } catch (err) {
    pending.remove();
    msg.textContent = `Could not add the item: ${err.message}`;
  } finally {
    btn.disabled = false;
  }
});

// ---------------------------------------------------------------- portfolio

async function renderPortfolio() {
  const page = $('[data-panel="portfolio"]');
  page.replaceChildren(h("h1", {}, "Paper portfolio"), h("div", { class: "sk line" }), h("div", { class: "sk bar" }), h("div", { class: "sk bar" }));
  const p = await (await api("/api/portfolio")).json();
  const L = p.limits;
  const invested = 1 - p.cash;
  const maxW = Math.max(...p.rows.map((r) => r.weight), 0.0001);
  const sectors = {};
  for (const r of p.rows) sectors[r.sector] = (sectors[r.sector] || 0) + r.weight;
  const worst = Math.min(0, ...p.stress.map((s) => s.pnl));
  const limitRow = (name, rule, now, ok) => h("tr", {}, h("td", {}, name), h("td", {}, rule), h("td", { class: "num" }, now),
    h("td", { class: ok ? "ok-text" : "bad-text" }, ok ? "Within limit" : "Breached"));
  page.replaceChildren(
    h("div", { class: "head" },
      h("div", {}, h("h1", {}, "Paper portfolio"),
        h("p", { class: "sub" }, `Rs ${p.capital.toLocaleString("en-IN")} of play money. ${pct(invested, 1)} invested, ${pct(p.cash, 1)} in cash. No real trades.`)),
      h("button", { class: "btn", onclick: analyseAll, disabled: !state.data?.llm_ready }, "Run the desk on all 12 stocks")),
    p.notes.length ? h("p", { class: "hint" }, p.notes.join(" ")) : null,
    h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ...["Stock", "Sector", "Chance of beating NIFTY", "Based on", "Weight", "", "Paper shares"].map((x, i) => h("th", { class: i === 2 || i === 4 || i === 6 ? "num" : "" }, x)))),
      h("tbody", {}, p.rows.map((r) => h("tr", {},
        h("td", {}, h("strong", {}, r.ticker), h("br"), h("span", { class: "hint" }, r.name)),
        h("td", {}, r.sector),
        h("td", { class: "num" }, pct(r.probability)),
        h("td", {}, r.basis === "desk" ? "Full desk" : "History only"),
        h("td", { class: "num" }, pct(r.weight, 1)),
        h("td", { style: "width:20%" }, h("div", { class: "bar", style: `width:${(r.weight / maxW) * 100}%`, "aria-hidden": "true" })),
        h("td", { class: "num" }, r.shares)))))),
    h("div", { class: "cols" },
      h("div", { class: "block" }, h("h2", {}, "Limits"), h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, "Limit"), h("th", {}, "Rule"), h("th", { class: "num" }, "Now"), h("th", {}, ""))),
        h("tbody", {},
          limitRow("One stock", `at most ${pct(L.position)}`, pct(maxW === 0.0001 ? 0 : maxW, 1), maxW <= L.position + 1e-9),
          limitRow("One sector", `at most ${pct(L.sector)}`, pct(Math.max(0, ...Object.values(sectors)), 1), Math.max(0, ...Object.values(sectors)) <= L.sector + 1e-9),
          limitRow("Invested", `at most ${pct(L.gross)}`, pct(invested, 1), invested <= L.gross + 1e-9),
          limitRow("Worst stress loss", `at most ${pct(L.drawdown)}`, pct(-worst, 1), -worst <= L.drawdown + 1e-9))))),
      h("div", { class: "block" }, h("h2", {}, "Stress tests"), h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, "Scenario"), h("th", { class: "num" }, "Portfolio"), h("th", { class: "num" }, "Rupees"))),
        h("tbody", {}, p.stress.length ? p.stress.map((s) => h("tr", {}, h("td", {}, s.scenario),
          h("td", { class: "num" }, `${s.pnl >= 0 ? "+" : ""}${pct(s.pnl, 1)}`),
          h("td", { class: "num" }, `${s.pnl >= 0 ? "+" : "-"}Rs ${Math.abs(s.pnl * p.capital).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`)))
          : h("tr", {}, h("td", { colspan: 3 }, "All cash, so there is nothing to stress."))))))),
    p.ledger.length ? h("div", { class: "block" }, h("h2", {}, "Forecast ledger"),
      h("p", { class: "hint" }, "Every forecast is recorded with the prices at the time, so it can be scored when it resolves."),
      h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, ...["Made", "Forecast", "Stock price", "NIFTY", "Resolves"].map((x) => h("th", {}, x)))),
        h("tbody", {}, p.ledger.slice().reverse().map((l) => h("tr", {}, h("td", {}, l.made.slice(0, 16).replace("T", " ")),
          h("td", {}, l.forecast), h("td", {}, `Rs ${l.price_at}`), h("td", {}, l.nifty_at), h("td", {}, l.resolves))))))) : null);
}

async function analyseAll() {
  const page = $('[data-panel="portfolio"]');
  const status = h("p", { class: "stage", role: "status" });
  page.prepend(status);
  const tickers = state.data.universe.map((u) => u.ticker);
  for (const [i, t] of tickers.entries()) {
    status.textContent = `Running the desk on ${t} (${i + 1} of ${tickers.length})`;
    try {
      const res = await api(`/api/analyse/${t}`, { method: "POST" });
      await res.text(); // drain the event stream; the server stores the result in this session
    } catch (err) { status.textContent = `${t} failed: ${err.message}`; }
  }
  await load();
  renderPortfolio();
}

// ---------------------------------------------------------------- drill

function renderDrill(results) {
  const page = $('[data-panel="drill"]');
  const intro = [
    h("h1", {}, "Market shock drill"),
    h("p", { class: "sub" }, "The three judging scenarios, run through the same firewall the live feed uses, with a real news search and real URL checks."),
    h("div", { class: "head" },
      h("button", { class: "btn", onclick: runDrill }, results ? "Run the drill again" : "Run the drill"),
      results ? h("button", { class: "btn quiet", onclick: injectDrill }, "Add these items to the live feed") : null),
  ];
  if (!results) { page.replaceChildren(...intro); return; }
  page.replaceChildren(...intro, h("div", { class: "cards" }, results.map((r) => h("article", { class: "case" },
    h("h2", {}, r.label),
    h("p", { class: "verdict" }, h("span", { class: `chip ${r.doc.status}` }, STATUS[r.doc.status]), " ",
      h("span", { class: r.passed ? "ok-text" : "bad-text" }, r.passed ? "As expected" : `Expected ${STATUS[r.expect]}`)),
    h("p", {}, h("strong", {}, r.doc.title)),
    h("p", { class: "hint" }, `${r.doc.source}, ${TIER[r.doc.trust]}`),
    h("p", {}, r.doc.flags.join(". ") || "Clean. Accepted as evidence.")))));
}

async function runDrill() {
  const page = $('[data-panel="drill"]');
  page.append(h("div", { class: "cards" }, [1, 2, 3].map(() => h("article", { class: "case" }, h("div", { class: "sk line short" }), h("div", { class: "sk big" }), h("div", { class: "sk line" }), h("div", { class: "sk line" })))));
  renderDrill(await (await api("/api/drill", { method: "POST" })).json());
}

async function injectDrill() {
  await api("/api/drill?inject=true", { method: "POST" });
  await load();
  show("desk");
}

// ---------------------------------------------------------------- terminal: indices, quote, chart

function renderIndices() {
  $("#indices").replaceChildren(...state.quotes.indices.map((i) => h("li", {},
    h("span", { class: "ix-name" }, i.name), h("span", { class: "ix-val" }, inr(i.ltp)),
    h("span", { class: `ix-chg ${dir(i.pct)}` }, `${signed(i.chg)} (${signed(i.pct * 100)}%)`))));
}

function renderQuoteHead() {
  const u = state.data.universe.find((x) => x.ticker === state.ticker);
  const q = quoteOf(state.ticker);
  $("#quotehead").replaceChildren(h("div", { class: "quote" },
    h("div", {},
      h("h1", {}, u.name),
      h("p", { class: "sub" }, `${u.ticker} · NSE · ${u.sector}`)),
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

let chart = null;
async function drawChart() {
  state.charted = state.ticker;
  const box = $("#chart");
  $("#ranges").replaceChildren(...["1M", "3M", "6M", "1Y", "2Y"].map((r) => h("button", {
    class: "range", "aria-pressed": r === state.range ? "true" : "false",
    onclick: () => { state.range = r; drawChart(); },
  }, r)));
  if (!window.LightweightCharts) { box.replaceChildren(h("p", { class: "hint" }, "Chart library failed to load.")); return; }
  box.classList.add("sk");
  let d;
  try { d = await (await api(`/api/chart/${state.ticker}?range=${state.range}`)).json(); }
  catch (e) { box.classList.remove("sk"); box.replaceChildren(h("p", { class: "bad-text" }, `Chart unavailable: ${e.message}`)); return; }
  box.classList.remove("sk");
  if (chart) chart.remove();
  box.replaceChildren();
  const [muted, line, up, down, ma1, ma2, volc] = ["--muted", "--line", "--up", "--down", "--ma50", "--ma200", "--vol"].map(token);
  chart = LightweightCharts.createChart(box, {
    autoSize: true,
    layout: { background: { color: "transparent" }, textColor: muted, fontFamily: "IBM Plex Sans, sans-serif" },
    grid: { vertLines: { color: line }, horzLines: { color: line } },
    rightPriceScale: { borderColor: line }, timeScale: { borderColor: line },
    crosshair: { mode: 0 },
  });
  const candles = chart.addCandlestickSeries({ upColor: up, downColor: down, borderVisible: false, wickUpColor: up, wickDownColor: down });
  candles.setData(d.candles);
  const vol = chart.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
  chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  vol.setData(d.candles.map((c) => ({ time: c.time, value: c.volume })));
  vol.applyOptions({ color: volc });
  for (const [data, color] of [[d.ma50, ma1], [d.ma200, ma2]]) {
    chart.addLineSeries({ color, lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }).setData(data);
  }
  chart.timeScale().fitContent();
  $("#chart-legend").replaceChildren(
    h("span", { class: "lg ma50" }, "50-day average"), h("span", { class: "lg ma200" }, "200-day average"));
}

// ---------------------------------------------------------------- paper order ticket

const ticket = { ticker: null, side: "BUY" };

function openTicket(ticker, side) {
  ticket.ticker = ticker;
  setSide(side);
  $("#ticket-qty").value = 1;
  $("#ticket-msg").textContent = "";
  updateNeed();
  $("#ticket").showModal();
  $("#ticket-qty").focus();
}

function setSide(side) {
  ticket.side = side;
  const d = $("#ticket");
  d.classList.toggle("sell", side === "SELL");
  const q = quoteOf(ticket.ticker);
  $("#ticket-title").textContent = `${side === "BUY" ? "Buy" : "Sell"} ${ticket.ticker}`;
  $("#ticket-sub").textContent = q ? `NSE ₹${inr(q.ltp)} (${signed(q.pct * 100)}%)` : "NSE";
  $("#ticket-go").textContent = side === "BUY" ? "Buy" : "Sell";
  for (const b of d.querySelectorAll(".side-toggle button")) b.setAttribute("aria-pressed", b.dataset.side === side ? "true" : "false");
  updateNeed();
}

function updateNeed() {
  const q = quoteOf(ticket.ticker);
  const qty = Math.max(0, parseInt($("#ticket-qty").value || "0", 10));
  $("#ticket-need").textContent = q ? `${ticket.side === "BUY" ? "Approx. required" : "Approx. proceeds"}: ₹${inr(qty * q.ltp)}` : "";
}

for (const b of document.querySelectorAll(".side-toggle button")) b.addEventListener("click", () => setSide(b.dataset.side));
$("#ticket-qty").addEventListener("input", updateNeed);
$("#ticket-cancel").addEventListener("click", () => $("#ticket").close());
$("#ticket-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const qty = parseInt($("#ticket-qty").value, 10);
  const go = $("#ticket-go");
  go.disabled = true;
  try {
    const o = await (await api("/api/orders", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker: ticket.ticker, side: ticket.side, qty }) })).json();
    if (o.status === "REJECTED") { $("#ticket-msg").textContent = `Rejected by the risk check: ${o.reason}`; return; }
    $("#ticket").close();
    toast(`${o.side === "BUY" ? "Bought" : "Sold"} ${o.qty} ${o.ticker} at ₹${inr(o.price)} (paper).`);
  } catch (err) {
    $("#ticket-msg").textContent = `Order not placed: ${err.message}`;
  } finally { go.disabled = false; }
});

let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 4000);
}

// ---------------------------------------------------------------- orders & holdings

const sk = (n) => Array.from({ length: n }, () => h("div", { class: "sk line" }));

async function renderOrders() {
  const page = $('[data-panel="orders"]');
  page.replaceChildren(h("h1", {}, "Orders"), ...sk(4));
  const a = await (await api("/api/account")).json();
  page.replaceChildren(h("h1", {}, "Orders"),
    a.orders.length ? h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ...["Time", "Type", "Instrument", "Qty", "Price", "Status"].map((x, i) => h("th", { class: i === 3 || i === 4 ? "num" : "" }, x)))),
      h("tbody", {}, a.orders.map((o) => h("tr", {},
        h("td", {}, o.time.slice(11, 19)),
        h("td", {}, h("span", { class: `tag ${o.side === "BUY" ? "buy" : "sell"}` }, o.side)),
        h("td", {}, o.ticker),
        h("td", { class: "num" }, o.qty),
        h("td", { class: "num" }, inr(o.price)),
        h("td", {}, h("span", { class: `tag ${o.status === "FILLED" ? "ok" : "bad"}` }, o.status),
          o.reason ? h("span", { class: "why-row" }, o.reason) : null))))))
      : h("div", { class: "empty" }, h("h2", {}, "No orders yet"),
        h("p", {}, "Hover a stock in the watchlist and press B or S, or use the Buy and Sell buttons on the dashboard. Every order is paper only and passes the desk's risk checks."),
        h("button", { class: "btn", onclick: () => show("desk") }, "Go to the dashboard")));
}

async function renderHoldings() {
  const page = $('[data-panel="holdings"]');
  page.replaceChildren(h("h1", {}, "Holdings"), ...sk(4));
  const a = await (await api("/api/account")).json();
  const stat = (label, value, cls = "") => h("div", { class: "stat" }, h("span", { class: "hint" }, label), h("span", { class: `stat-v ${cls}` }, value));
  page.replaceChildren(h("h1", {}, "Holdings"),
    h("div", { class: "stats" },
      stat("Invested value", `₹${inr(a.invested, 0)}`),
      stat("Paper cash", `₹${inr(a.cash, 0)}`),
      stat("Account value", `₹${inr(a.equity, 0)}`),
      stat("Total P&L", `${a.pnl >= 0 ? "+" : "-"}₹${inr(Math.abs(a.pnl), 0)}`, dir(a.pnl))),
    a.holdings.length ? h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ...["Instrument", "Qty", "Avg. cost", "LTP", "Cur. val", "P&L", "Net chg."].map((x, i) => h("th", { class: i ? "num" : "" }, x)))),
      h("tbody", {}, a.holdings.map((r) => h("tr", {},
        h("td", {}, h("strong", {}, r.ticker), h("br"), h("span", { class: "hint" }, r.name)),
        h("td", { class: "num" }, r.qty), h("td", { class: "num" }, inr(r.avg)), h("td", { class: "num" }, inr(r.ltp)),
        h("td", { class: "num" }, inr(r.value)),
        h("td", { class: `num ${dir(r.pnl)}` }, signed(r.pnl)),
        h("td", { class: `num ${dir(r.pnl)}` }, `${signed(r.pnl_pct * 100)}%`))))))
      : h("div", { class: "empty" }, h("h2", {}, "No holdings yet"),
        h("p", {}, "You start with ₹10,00,000 of paper money. Buy from the watchlist to build a position; the risk check keeps each stock under 10% and each sector under 25%."),
        h("button", { class: "btn", onclick: () => show("desk") }, "Go to the dashboard")));
}

// ---------------------------------------------------------------- views

function show(view) {
  for (const b of document.querySelectorAll(".view")) b.setAttribute("aria-current", b.dataset.view === view ? "page" : "false");
  for (const p of document.querySelectorAll("[data-panel]")) p.hidden = p.dataset.panel !== view;
  const fail = (sel) => (e) => $(sel).replaceChildren(h("p", { class: "bad-text" }, e.message));
  if (view === "orders") renderOrders().catch(fail('[data-panel="orders"]'));
  if (view === "holdings") renderHoldings().catch(fail('[data-panel="holdings"]'));
  if (view === "portfolio") renderPortfolio().catch(fail('[data-panel="portfolio"]'));
  if (view === "drill" && !$('[data-panel="drill"]').childElementCount) renderDrill(null);
}

$("#search").addEventListener("input", (e) => { state.filter = e.target.value; renderRail(); });
// Refresh quotes every minute (server caches market data for 15 minutes)
setInterval(async () => {
  try { state.quotes = await (await api("/api/quotes")).json(); renderIndices(); renderRail(); renderQuoteHead(); } catch {}
}, 60_000);
for (const b of document.querySelectorAll(".view")) b.addEventListener("click", () => show(b.dataset.view));

// First paint: skeletons shaped like the real desk while live data loads
$("#desk").replaceChildren(h("div", { class: "sk big" }), h("section", { class: "forecast" }, h("div", { class: "sk big" }), h("div", { class: "sk bar" })),
  h("div", { class: "sk line" }), h("div", { class: "sk line" }), h("div", { class: "sk line short" }));
load().catch((e) => $("#desk").replaceChildren(h("p", { class: "bad-text", role: "alert" }, `Could not load market data: ${e.message}`)));
