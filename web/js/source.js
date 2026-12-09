// The source dialog: shows a cited document with the exact quoted passage highlighted.
import { $, h, STATUS, TIER } from "./core.js";

/** Split `text` into [before, <mark>quote</mark>, after], tolerant of case and whitespace differences. */
function highlighted(text, quote) {
  const norm = (s) => s.toLowerCase().replace(/\s+/g, " ");
  const t = text.replace(/\s+/g, " ");
  let i = quote ? norm(t).indexOf(norm(quote).trim()) : -1;
  let len = quote ? quote.trim().replace(/\s+/g, " ").length : 0;
  if (i < 0 && quote) {
    const head = norm(quote).trim().slice(0, 40);
    i = norm(t).indexOf(head);
    len = head.length;
  }
  if (i < 0) return [t];
  return [t.slice(0, i), h("mark", {}, t.slice(i, i + len)), t.slice(i + len)];
}

export function openSource(doc, quote) {
  const body = $("#source-body");
  if (!doc) {
    body.replaceChildren(h("p", {}, "This document is no longer in the feed."));
    $("#source").showModal();
    return;
  }
  $("#source-title").textContent = doc.title;
  body.replaceChildren(
    h("p", {}, h("span", { class: `chip ${doc.status}` }, STATUS[doc.status]), " ",
      h("span", { class: "chip tier" }, `${TIER[doc.trust]}`), " ", doc.source, doc.published ? `, ${doc.published.slice(0, 10)}` : ""),
    h("pre", {}, ...highlighted(doc.text, quote)),
    doc.url && /^https?:\/\//.test(doc.url) ? h("a", { href: doc.url, target: "_blank", rel: "noopener noreferrer" }, "Open the original") : null,
    h("p", { class: "hint" }, `Document ${doc.id}. The highlighted passage is the quote the agent cited.`));
  $("#source").showModal();
}
