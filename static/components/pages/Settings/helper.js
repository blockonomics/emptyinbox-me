import { QUOTA_PER_USDT, USER_STARTING_QUOTA } from "../../../utils/constants.js?v=2";

export function updateUserDisplay(userData) {
  _renderUsername(userData.username);
  _renderQuota(userData.payments, userData.inbox_quota);
  _renderBilling(userData.payments);
}

function _renderUsername(username) {
  const el = document.getElementById("username-display");
  if (el) {
    el.textContent = username || "Unknown";
  }
}

function _renderQuota(payments, inboxQuota) {
  const paymentList = Array.isArray(payments) ? payments : [];
  const maxQuota = paymentList.reduce(
    (sum, p) => sum + (typeof p.amount === "number" ? p.amount : 0),
    USER_STARTING_QUOTA
  );
  // inbox_quota is the inboxes left, not the count consumed.
  const remaining = Math.max(0, typeof inboxQuota === "number" ? inboxQuota : 0);
  const totalQuota = Math.max(maxQuota, remaining);
  const pct = totalQuota > 0 ? (remaining / totalQuota) * 100 : 0;

  document.getElementById("quota-remaining-display").textContent = remaining;
  document.getElementById("quota-suffix").textContent = `of ${totalQuota} left to create`;
  const fill = document.getElementById("quota-fill");
  fill.style.width = `${pct}%`;
  fill.classList.toggle("quota-fill--low", pct <= 20);
}

function _renderBilling(payments) {
  const container = document.getElementById("billing-transactions");
  if (!container) return;

  const paymentList = Array.isArray(payments) ? payments : [];

  if (paymentList.length === 0) {
    container.innerHTML = `<p class="billing-empty">Nothing yet. <a href="/pricing.html">See pricing</a></p>`;
    return;
  }

  const table = document.createElement("table");
  table.className = "billing";
  table.innerHTML = `<thead><tr><th scope="col">Date</th><th scope="col">Inboxes</th><th scope="col">Paid</th><th scope="col">Transaction</th></tr></thead><tbody></tbody>`;
  container.replaceChildren(table);
  paymentList.forEach((payment) => {
    const date = new Date(payment.created_at);
    const formattedDate = date.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
    const isBtc = payment.currency === "BTC";
    const usdValue =
      typeof payment.usd === "number"
        ? payment.usd
        : payment.amount / QUOTA_PER_USDT;
    const cost = isBtc
      ? `$${usdValue.toFixed(2)} in BTC`
      : `${usdValue.toFixed(2)} USDT`;
    const txhash = payment.txhash || "";
    const shortHash = txhash
      ? txhash.slice(0, 10) + "…" + txhash.slice(-6)
      : "—";
    const addr = payment.address || "";
    const txLink = isBtc
      ? `https://www.blockonomics.co/#/search?q=${txhash}${addr ? `&addr=${addr}` : ""}`
      : `https://etherscan.io/tx/${txhash}`;
    const explorer = isBtc ? "Blockonomics" : "Etherscan";
    // Zero-conf credit: quota is already granted, confirmation still pending.
    const pending = isBtc && payment.settled === false;

    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${formattedDate}</td>
      <td>${payment.amount} inboxes${pending ? " (confirming)" : ""}</td>
      <td>${cost}</td>
      <td>${txhash ? `<a href="${txLink}" target="_blank" rel="noopener noreferrer" aria-label="View transaction on ${explorer}"><code>${shortHash}</code></a>` : "—"}</td>
    `;
    table.tBodies[0].appendChild(row);
  });
}
