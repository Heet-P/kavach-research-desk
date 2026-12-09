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

const state = { ticker: "HDFCBANK", data: null, live: null, fresh: null };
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
  state.data = await (await api(`/api/state?ticker=${state.ticker}`)).json();
  $("#disclaimer").textContent = state.data.disclaimer;
  renderMeter(state.data.meter);
  renderRail();
  renderDesk();
  renderFeed();
}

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

function renderRail() {
  const list = $("#rail");
  list.replaceChildren(...state.data.universe.map((u) =>
    h("li", {}, h("button", {
      class: "stock", "aria-current": u.ticker === state.ticker ? "true" : "false",
      onclick: () => { if (state.live) return; state.ticker = u.ticker; load(); },
    },
      h("span", { class: "sym" }, u.ticker),
      h("span", { class: "nm" }, u.name),
      u.probability != null
        ? h("span", { class: "pr mine", title: "Desk forecast: chance of beating the NIFTY 50 in 4 weeks" }, pct(u.probability))
        : h("span", { class: "pr", title: "Historical base rate" }, pct(u.base_rate)),
    ))));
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
    h("div", {}, h("h1", {}, u.name), h("p", { class: "sub" }, `${u.ticker} on NSE, ${u.sector} sector`)),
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

function renderFeed() {
  const items = [...state.data.feed].reverse(); // newest user items first
  const rank = { quarantined: 0, unverified: 1, ok: 2 };
  items.sort((a, b) => (a.kind === "user" ? 0 : 1) - (b.kind === "user" ? 0 : 1) || rank[a.status] - rank[b.status]);
  $("#feed").replaceChildren(...items.map(feedItem));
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

// ---------------------------------------------------------------- views

function show(view) {
  for (const b of document.querySelectorAll(".view")) b.setAttribute("aria-current", b.dataset.view === view ? "page" : "false");
  for (const p of document.querySelectorAll("[data-panel]")) p.hidden = p.dataset.panel !== view;
  if (view === "portfolio") renderPortfolio().catch((e) => $('[data-panel="portfolio"]').replaceChildren(h("p", { class: "bad-text" }, e.message)));
  if (view === "drill" && !$('[data-panel="drill"]').childElementCount) renderDrill(null);
}
for (const b of document.querySelectorAll(".view")) b.addEventListener("click", () => show(b.dataset.view));

// First paint: skeletons shaped like the real desk while live data loads
$("#desk").replaceChildren(h("div", { class: "sk big" }), h("section", { class: "forecast" }, h("div", { class: "sk big" }), h("div", { class: "sk bar" })),
  h("div", { class: "sk line" }), h("div", { class: "sk line" }), h("div", { class: "sk line short" }));
load().catch((e) => $("#desk").replaceChildren(h("p", { class: "bad-text", role: "alert" }, `Could not load market data: ${e.message}`)));
