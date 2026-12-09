// The live feed panel: source health, firewall verdicts, and the form to add news, rumours or documents.
import { $, api, app, h, state, STATUS, TIER } from "./core.js";
import { openSource } from "./source.js";

const ALWAYS_ON = ["Yahoo Finance", "Google News"]; // the RSS feeds report their own status from the server
const STATUS_RANK = { quarantined: 0, unverified: 1, ok: 2 };
const VERDICT_MESSAGE = {
  ok: "Added. Run the desk again to see what changes.",
  unverified: "Held back until it can be verified.",
  quarantined: "Quarantined. No agent will see it.",
};

function feedItem(d) {
  return h("li", { class: `item ${d.status} ${state.fresh === d.id ? "fresh" : ""}` },
    h("div", {}, h("span", { class: `chip ${d.status}` }, STATUS[d.status]), " ", h("span", { class: "chip tier" }, TIER[d.trust])),
    h("span", { class: "t" }, d.title),
    h("span", { class: "src" }, `${d.source}${d.published ? `, ${d.published.slice(0, 10)}` : ""}${d.ticker === "MACRO" ? ", whole market" : ""}`),
    d.flags.length ? h("span", { class: "flags" }, d.flags.join(". ")) : null,
    d.status === "quarantined" ? h("button", { class: "btn quiet", onclick: () => openSource(d, "") }, "Inspect the raw text") : null);
}

function renderSources() {
  const s = state.data.sources || {};
  $("#sources").replaceChildren(...ALWAYS_ON.map((n) => h("li", { class: "src-ok" }, n)),
    ...Object.entries(s).map(([n, st]) => h("li", { class: st === "ok" ? "src-ok" : "src-down", title: st === "ok" ? "Live" : "Unavailable from this server right now" }, n)));
}

/** User items first, then blocked before used, then official before unknown. */
export function renderFeed() {
  renderSources();
  const items = [...state.data.feed].reverse();
  items.sort((a, b) => (a.kind === "user" ? 0 : 1) - (b.kind === "user" ? 0 : 1) || STATUS_RANK[a.status] - STATUS_RANK[b.status] || a.trust - b.trust);
  $("#feed").replaceChildren(...items.map(feedItem));
  state.fresh = null; // animate a newly added item once, not on every later re-render
}

function postItem(form) {
  const f = new FormData(form);
  const file = f.get("file");
  if (file && file.size) return api("/api/feed/file", { method: "POST", body: f });
  const body = Object.fromEntries(["ticker", "title", "text", "source", "url"].map((k) => [k, f.get(k) || ""]));
  return api("/api/feed", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

async function submit(e) {
  e.preventDefault();
  const form = e.currentTarget, msg = $("#add-msg"), btn = form.querySelector("button[type=submit]");
  btn.disabled = true;
  msg.textContent = "";
  // Optimistic placeholder while the firewall runs: live search and URL checks can take a few seconds
  const pending = h("li", { class: "item", "aria-busy": "true" }, h("div", { class: "sk line short" }), h("div", { class: "sk line" }),
    h("span", { class: "src" }, "Firewall is checking this item"));
  $("#feed").prepend(pending);
  try {
    const doc = await (await postItem(form)).json();
    state.fresh = doc.id;
    form.reset();
    msg.textContent = VERDICT_MESSAGE[doc.status];
    if (doc.ticker !== "MACRO") state.ticker = doc.ticker;
    await app.load();
  } catch (err) {
    pending.remove();
    msg.textContent = `Could not add the item: ${err.message}`;
  } finally {
    btn.disabled = false;
  }
}

export function initFeed() {
  $("#add").addEventListener("submit", submit);
}
