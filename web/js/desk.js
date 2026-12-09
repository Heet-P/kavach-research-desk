// The research desk: forecast card, thesis, live-streamed debate and the plain-language explainer.
import { $, api, app, docsById, h, pct, ROLES, state } from "./core.js";
import { openSource } from "./source.js";

export function renderMeter(m) {
  const el = $("#meter");
  el.replaceChildren();
  if (!m) { el.append("Agents offline: no API key on the server"); return; }
  el.append(`Gemini: ${m.calls} calls, ${(m.tokens / 1000).toFixed(1)}k tokens`);
  el.title = `Debate: ${m.models.fast}. Judge: ${m.models.smart}.`;
}

export function renderDesk() {
  const u = state.data.universe.find((x) => x.ticker === state.ticker);
  const a = state.data.analysis;
  const ready = state.data.llm_ready;
  const head = h("div", { class: "head" },
    h("div", {}, h("h2", {}, "Research desk"), h("p", { class: "sub" }, "Three AI analysts debate, a judge commits to a forecast, every claim is checked.")),
    h("button", { class: "btn", onclick: run, disabled: !ready || !!state.live },
      state.live ? "Desk is working" : a ? "Run again with the latest feed" : "Run the desk"));
  if (state.live) { $("#desk").replaceChildren(head, ...liveView()); return; }
  if (!a) { $("#desk").replaceChildren(head, emptyView(u, ready)); return; }
  $("#desk").replaceChildren(head, forecastView(a), thesisView(a), debateView(a), explainView(a));
}

function emptyView(u, ready) {
  return h("div", { class: "empty" },
    h("h2", {}, "No forecast yet"),
    h("p", {}, ready
      ? `Run the desk to have three analysts debate ${u.name} on live data, a judge commit to a forecast, and every claim checked against its source.`
      : "The server has no Gemini API key, so the agents are offline. The feed, firewall, drill and portfolio still work."),
    h("p", { class: "hint" }, `Historically ${u.ticker} beat the NIFTY 50 in ${pct(u.base_rate)} of 4-week windows. That is where the desk starts.`));
}

/** The calibration rail: historical base rate, the judge's shift, and the final forecast on one 0-100% scale. */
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

function calibrationNote() {
  const bt = state.data.backtest;
  if (bt?.brier == null) return null;
  return h("p", { class: "hint" },
    `Calibration check: in a walk-forward test on 5 years of NSE data, the history-only forecast scored a Brier of ${bt.brier.toFixed(3)} ` +
    `over ${bt.n} past 4-week forecasts (a coin flip scores 0.250, lower is better). History alone has almost no edge, ` +
    "so it is weighted lightly and the forecast moves only on verified evidence.");
}

function changedNote(a) {
  if (a.previous_probability == null) return null;
  const d = a.probability - a.previous_probability;
  return h("div", { class: `changed ${d < 0 ? "down" : ""}` },
    h("strong", {}, `${d >= 0 ? "Up" : "Down"} ${Math.abs(d * 100).toFixed(0)} points since the last run. `),
    a.verdict.what_changed || "The new feed items did not change the evidence enough to move the view.");
}

function forecastView(a) {
  const v = a.verdict;
  return h("section", { class: "forecast", "aria-label": "Forecast" },
    h("p", { class: "big" }, pct(a.probability), " ", h("small", {}, "chance it beats the NIFTY 50 over the next 4 weeks")),
    scale(a.base_rate, a.probability),
    h("div", { class: "legend" },
      h("span", {}, `Judge moved the historical rate by ${v.adjustment >= 0 ? "+" : ""}${v.adjustment.toFixed(2)} log-odds`),
      h("span", {}, `${a.rejected.length} unsupported claims blocked`),
      a.guardrail_hits ? h("span", {}, `${a.guardrail_hits} promissory sentences removed`) : null),
    h("p", { class: "hint" }, v.adjustment_reason),
    calibrationNote(),
    changedNote(a),
    a.suspicious.length ? h("p", { class: "bad-text" }, `Agents also flagged ${a.suspicious.join(", ")} as trying to steer them.`) : null);
}

/** Citation numbering shared across one analysis, so [3] always means the same document. */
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

function claimList(title, claims, docs) {
  return h("div", { class: "block" }, h("h3", {}, title), h("ul", { class: "claims" }, claims.map((c) => claimItem(c, docs))));
}

function thesisView(a) {
  const v = a.verdict, docs = docsById();
  return h("section", { class: "block", "aria-label": "Thesis" },
    h("h2", {}, "The judge's thesis"),
    h("p", { class: "thesis" }, v.thesis),
    h("div", { class: "cols" },
      claimList("Evidence that decided it", v.reasons, docs),
      claimList("Risks", v.risks, docs),
      h("div", { class: "block" }, h("h3", {}, "What would change our mind"),
        h("ul", { class: "claims" }, v.change_my_mind.map((x) => h("li", { class: "claim" }, x))))));
}

function roundView(r, i, pending, docs) {
  const label = h("span", { class: "rn" }, i === 0 ? "Opening" : "Rebuttal");
  if (!r) {
    const sk = pending ? [h("div", { class: "sk line" }), h("div", { class: "sk line" }), h("div", { class: "sk line short" })] : [];
    return h("div", { class: "round" }, label, ...sk);
  }
  return h("div", { class: "round" }, label, h("p", {}, r.summary),
    h("ul", { class: "claims" }, r.claims.map((c) => claimItem(c, docs)), (r.rejected || []).map(blockedItem)));
}

function agentCard(role, rounds, blocked, pending) {
  const docs = docsById();
  return h("article", { class: "agent" },
    h("h3", {}, ROLES[role].name, h("span", { class: "stance" }, ROLES[role].stance)),
    ...rounds.map((r, i) => roundView(r, i, pending, docs)),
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

// ---- live run: the debate streams in over Server-Sent Events ----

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

/** Read an SSE response body and hand each `data:` event to `onEvent`. */
async function readEvents(res, onEventFn) {
  const reader = res.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      if (chunk.startsWith("data: ")) onEventFn(JSON.parse(chunk.slice(6)));
    }
  }
}

async function run() {
  if (state.live) return;
  cite = citer();
  state.live = { stage: "Reading the feed", rounds: { bull: [null, null], bear: [null, null], skeptic: [null, null] } };
  renderDesk();
  try {
    await readEvents(await api(`/api/analyse/${state.ticker}`, { method: "POST" }), onEvent);
  } catch (err) {
    state.live = null;
    renderDesk();
    $("#desk").prepend(h("p", { class: "bad-text", role: "alert" }, `The desk could not finish: ${err.message}`));
  }
}

const STAGES = {
  judge: "The judge is weighing the verified claims",
  explainer: "Writing the plain-language explanation",
};

function finish(ev, reused) {
  state.live = null;
  renderMeter(ev.meter);
  cite = citer();
  app.load().then(() => reused && $("#desk .head").after(h("p", { class: "hint", role: "status" },
    "Nothing in the evidence changed since this stock was last analysed, so the desk reused that result instead of spending new AI calls. " +
    "Add an item to the feed to trigger a fresh debate.")));
}

function onEvent(ev) {
  const L = state.live;
  if (!L) return;
  if (ev.type === "error") {
    state.live = null;
    app.load().then(() => $("#desk").prepend(h("p", { class: "bad-text", role: "alert" }, ev.message)));
    return;
  }
  if (ev.type === "done") { finish(ev, L.reused); return; }
  if (ev.type === "reused") L.reused = true;
  if (ev.type === "evidence") L.stage = `Reading ${ev.used} documents. ${ev.excluded} held back by the firewall.`;
  if (ev.type === "argument") {
    L.rounds[ev.role][ev.round - 1] = ev;
    const done = Object.values(L.rounds).flat().filter(Boolean).length;
    L.stage = done < 3 ? "Opening arguments" : done < 6 ? "Rebuttals" : "Rebuttals done";
  }
  if (STAGES[ev.type]) L.stage = STAGES[ev.type];
  renderDesk();
}
