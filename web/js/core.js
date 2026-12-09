// Shared state, DOM helper, API client and formatting for every view.
// Untrusted text (news, user items, model output) is only ever inserted through h(), which uses
// text nodes and setAttribute, never innerHTML, so a poisoned document cannot inject markup.

export const SESSION = (() => {
  try {
    let s = localStorage.getItem("kavach-session");
    if (!s) { s = crypto.randomUUID(); localStorage.setItem("kavach-session", s); }
    return s;
  } catch { return crypto.randomUUID(); } // private mode: the session lasts for this tab
})();

export const ROLES = {
  bull: { name: "Bull", stance: "argues it beats the index" },
  bear: { name: "Bear", stance: "argues it lags the index" },
  skeptic: { name: "Skeptic", stance: "tests the evidence" },
};
export const STATUS = { ok: "Used", unverified: "Unverified, excluded", quarantined: "Quarantined" };
export const TIER = { 1: "Official", 2: "Established media", 3: "Unknown source" };

/** Everything the views read. Mutated only by the modules that own each field. */
export const state = { ticker: "HDFCBANK", data: null, live: null, fresh: null, quotes: null, range: "6M", filter: "", charted: null };

/** Late-bound app actions, filled in by main.js, so feature modules never import each other in a cycle. */
export const app = { load: async () => {}, show: () => {} };

export const $ = (sel) => document.querySelector(sel);
export const pct = (x, d = 0) => `${(x * 100).toFixed(d)}%`;
export const inr = (x, d = 2) => x.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
export const signed = (x, d = 2) => `${x >= 0 ? "+" : ""}${inr(x, d)}`;
export const dir = (x) => (x >= 0 ? "up" : "down");
export const quoteOf = (t) => state.quotes?.stocks.find((s) => s.ticker === t);

/** Create an element. Strings become text nodes; attrs starting with "on" become listeners. */
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v; // CSSOM, which the strict CSP allows
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid);
  return el;
}

/** fetch() with the session header; non-2xx responses become Errors carrying the server's message. */
export async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { "X-Session": SESSION, ...(opts.headers || {}) } });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : msg; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  return res;
}

export const getJSON = async (path, opts) => (await api(path, opts)).json();

/** Skeleton lines shaped like the content that is loading. */
export const skeleton = (n) => Array.from({ length: n }, () => h("div", { class: "sk line" }));

/** Every document the current view can cite: the feed plus the analysis' own evidence. */
export function docsById() {
  const map = {};
  for (const d of state.data?.feed || []) map[d.id] = d;
  Object.assign(map, state.data?.analysis?.docs || {});
  return map;
}

let toastTimer;
export function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 4000);
}
