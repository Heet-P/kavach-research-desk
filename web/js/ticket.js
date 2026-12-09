// The paper order ticket: blue for Buy, orange for Sell, quantity and required funds, like every broker.
import { $, api, inr, quoteOf, signed, toast } from "./core.js";

const ticket = { ticker: null, side: "BUY" };

function updateNeed() {
  const q = quoteOf(ticket.ticker);
  const qty = Math.max(0, parseInt($("#ticket-qty").value || "0", 10));
  $("#ticket-need").textContent = q ? `${ticket.side === "BUY" ? "Approx. required" : "Approx. proceeds"}: ₹${inr(qty * q.ltp)}` : "";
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

export function openTicket(ticker, side) {
  ticket.ticker = ticker;
  setSide(side);
  $("#ticket-qty").value = 1;
  $("#ticket-msg").textContent = "";
  updateNeed();
  $("#ticket").showModal();
  $("#ticket-qty").focus();
}

async function submit(e) {
  e.preventDefault();
  const go = $("#ticket-go");
  go.disabled = true;
  try {
    const body = JSON.stringify({ ticker: ticket.ticker, side: ticket.side, qty: parseInt($("#ticket-qty").value, 10) });
    const o = await (await api("/api/orders", { method: "POST", headers: { "Content-Type": "application/json" }, body })).json();
    if (o.status === "REJECTED") { $("#ticket-msg").textContent = `Rejected by the risk check: ${o.reason}`; return; }
    $("#ticket").close();
    toast(`${o.side === "BUY" ? "Bought" : "Sold"} ${o.qty} ${o.ticker} at ₹${inr(o.price)} (paper).`);
  } catch (err) {
    $("#ticket-msg").textContent = `Order not placed: ${err.message}`;
  } finally {
    go.disabled = false;
  }
}

export function initTicket() {
  for (const b of document.querySelectorAll(".side-toggle button")) b.addEventListener("click", () => setSide(b.dataset.side));
  $("#ticket-qty").addEventListener("input", updateNeed);
  $("#ticket-cancel").addEventListener("click", () => $("#ticket").close());
  $("#ticket-form").addEventListener("submit", submit);
}
