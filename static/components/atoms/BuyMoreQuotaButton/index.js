import { API_BASE_URL } from "../../../utils/constants.js?v=2";
import { trapFocus } from "../../../utils/focusTrap.js?v=2";
import { formatInboxes, getCreditBalance } from "../../../utils/credits.js?v=2";

export function renderBuyQuotaButton() {
  const wrapper = document.createElement("div");
  wrapper.innerHTML = `<button type="button" id="buy-quota-btn" class="btn btn-secondary btn-sm">Buy inboxes</button>`;

  setTimeout(() => {
    setupPaymentModal();
  }, 0);

  return wrapper;
}

// Read on every open, not when the modal is built: the modal outlives the
// header, and the balance moves as inboxes are created and kept.
function balanceLine() {
  const n = getCreditBalance();
  return `${n !== null ? `${formatInboxes(n)} left · ` : ""}$5 for 100, 30 days each`;
}

// One price, $5 per 100; these are quantities of it, so a large buyer pays the
// network fee once. What each one buys comes from the server.
const AMOUNTS = [5, 20, 40];

const METHOD_HINTS = {
  btc: "Works from any Bitcoin wallet. Payments up to $20 count within seconds, larger ones in about 30 minutes.",
  usdt: "USDT on Ethereum. You need a browser wallet such as MetaMask, with some ETH for the network fee.",
};

function setupPaymentModal() {
  const buyBtn = document.getElementById("buy-quota-btn");
  let release = null; // gives focus back when the modal closes

  function createModal() {
    const modal = document.createElement("div");
    modal.id = "payment-modal";
    modal.className = "payment-modal";
    modal.style.display = "none";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    modal.setAttribute("aria-labelledby", "qm-title");

    modal.innerHTML = `
      <div class="qm-shell">

        <!-- Step 1: Select -->
        <div class="modal-step" id="step-select">
          <div class="qm-header">
            <div>
              <h2 id="qm-title" class="qm-title">Buy inboxes</h2>
              <p class="qm-subtitle" id="qm-balance"></p>
            </div>
            <button class="close-modal" aria-label="Close"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
          </div>

          <div class="qm-body">
            <div class="qm-field">
              <span class="qm-label">Amount</span>
              <div class="qm-bundles" id="bundles" role="group" aria-label="Amount">${'<span class="qm-bundle skel" aria-hidden="true"></span>'.repeat(AMOUNTS.length)}</div>
            </div>

            <div class="qm-field">
              <span class="qm-label">Pay with</span>
              <div class="qm-methods" role="group" aria-label="Payment method">
                <button type="button" class="qm-method active" data-method="btc" aria-pressed="true">Bitcoin<small>Any wallet</small></button>
                <button type="button" class="qm-method" data-method="usdt" aria-pressed="false">USDT<small>Browser wallet only</small></button>
              </div>
            </div>

            <div class="qm-total-row">
              <span class="qm-total-label">Total</span>
              <span class="qm-total-value" id="total">—</span>
            </div>

            <p class="qm-hint" id="method-hint">${METHOD_HINTS.btc}</p>

            <div id="select-error" class="qm-error hidden" role="alert"></div>

            <button id="proceed-payment-btn" class="btn btn-primary btn-full" disabled>Continue</button>
          </div>
        </div>

        <!-- Step 2: Confirm (USDT) -->
        <div class="modal-step hidden" id="step-confirm">
          <div class="qm-header">
            <button id="back-to-select" class="modal-back-btn">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>
              Back
            </button>
            <button class="close-modal" aria-label="Close"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
          </div>

          <div class="qm-body">
            <h2 class="qm-title">Order summary</h2>

            <div class="qm-receipt">
              <div class="qm-receipt-row">
                <span id="confirm-slots"></span>
                <span class="qm-receipt-muted">30 days each</span>
              </div>
              <div class="qm-receipt-divider"></div>
              <div class="qm-receipt-row qm-receipt-total">
                <span>Total due</span>
                <span id="confirm-cost"></span>
              </div>
            </div>

            <p class="qm-hint">The total includes a fraction of a cent that identifies your order. Send exactly this amount. Inboxes are added once it confirms on-chain, usually within 1–2 minutes.</p>

            <button id="pay-now-btn" class="btn btn-primary btn-full">Pay with USDT</button>
          </div>
        </div>

        <!-- Step 3: Pay (USDT) -->
        <div class="modal-step hidden" id="step-pay">
          <div class="qm-header">
            <button id="back-to-confirm" class="modal-back-btn">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>
              Back
            </button>
            <button class="close-modal" aria-label="Close"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
          </div>

          <div class="qm-body">
            <h2 class="qm-title" id="pay-title"></h2>
            <p class="qm-subtitle">30 days each. Your wallet adds a network fee, paid in ETH.</p>
            <web3-payment
              id="web3-payment-widget"
              order_amount="5"
              receive_address="0x5C0ed91604E92D7f488d62058293ce603BCC68eF"
              redirect_url="/inboxes.html?payment=success"
            ></web3-payment>
          </div>
        </div>

      </div>
    `;

    document.body.appendChild(modal);
    return modal;
  }

  buyBtn?.addEventListener("click", () => {
    let modal = document.getElementById("payment-modal");
    if (!modal) {
      modal = createModal();
      setupModalEvents(modal);
    }
    modal.querySelector("#qm-balance").textContent = balanceLine();
    modal.style.display = "flex";
    document.body.style.overflow = "hidden";
    release = trapFocus(modal);
    // The title, so a screen reader starts there and Tab goes to the amounts.
    const title = modal.querySelector(".qm-title");
    title.tabIndex = -1;
    title.focus({ preventScroll: true });
  });

  function setupModalEvents(modal) {
    const bundlesEl = modal.querySelector("#bundles");
    const methodBtns = modal.querySelectorAll(".qm-method");
    const total = modal.querySelector("#total");
    const methodHint = modal.querySelector("#method-hint");
    const proceedBtn = modal.querySelector("#proceed-payment-btn");
    const selectError = modal.querySelector("#select-error");
    const stepSelect = modal.querySelector("#step-select");
    const stepConfirm = modal.querySelector("#step-confirm");
    const stepPay = modal.querySelector("#step-pay");
    const confirmSlots = modal.querySelector("#confirm-slots");
    const confirmCost = modal.querySelector("#confirm-cost");
    const paymentWidget = modal.querySelector("#web3-payment-widget");

    // One rate for both coins, loaded from the server so the modal
    // never drifts from what a payment is actually credited at. Bitcoin is
    // the default: it works from any wallet, where USDT needs a browser one.
    let options = [];
    let selected = null;
    let method = "btc";
    let usdtOrder = null;

    function closeModal() {
      modal.style.display = "none";
      document.body.style.overflow = "";
      resetModal();
      release?.();
      release = null;
    }

    modal.querySelectorAll(".close-modal").forEach(btn =>
      btn.addEventListener("click", closeModal)
    );
    modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modal.style.display !== "none") closeModal();
    });

    function showError(text) {
      selectError.textContent = text;
      selectError.classList.remove("hidden");
    }

    function render() {
      bundlesEl.querySelectorAll(".qm-bundle").forEach(el => {
        const on = Number(el.dataset.usd) === selected?.usd;
        el.classList.toggle("active", on);
        el.setAttribute("aria-pressed", String(on));
      });
      methodBtns.forEach(b => {
        const on = b.dataset.method === method;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", String(on));
      });
      total.textContent = !selected ? "—" : method === "btc" ? `$${selected.usd}` : `${selected.usd.toFixed(2)} USDT`;
      methodHint.innerHTML = METHOD_HINTS[method];
      proceedBtn.disabled = !selected;
    }

    methodBtns.forEach(b => b.addEventListener("click", () => {
      method = b.dataset.method;
      selectError.classList.add("hidden");
      render();
    }));

    async function loadPrices() {
      try {
        const res = await fetch(`${API_BASE_URL}/api/payments/bundles`);
        if (!res.ok) throw new Error(res.status);
        const { credits_per_usd: rate } = await res.json();
        if (!rate) throw new Error("no rate");
        options = AMOUNTS.map(usd => ({ usd, credits: usd * rate }));
        bundlesEl.innerHTML = options.map(o => `
          <button type="button" class="qm-bundle" data-usd="${o.usd}">
            <span class="qm-bundle-qty">$${o.usd}</span>
            <span class="qm-bundle-price">${o.credits} inboxes</span>
          </button>`).join("");
        bundlesEl.querySelectorAll(".qm-bundle").forEach((el, i) =>
          el.addEventListener("click", () => {
            selected = options[i];
            selectError.classList.add("hidden");
            render();
          })
        );
        selected = options[0];
        render();
      } catch {
        showError("Could not load prices. Close this and try again in a moment.");
      }
    }

    async function payWithBitcoin() {
      proceedBtn.disabled = true;
      proceedBtn.textContent = "Creating payment…";
      try {
        const res = await fetch(`${API_BASE_URL}/api/payments/quote`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ usd: selected.usd }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.pay_url) throw new Error(data.message || data.error || "");
        // The pay page polls for the credit itself and links back here.
        window.location.href = `${data.pay_url}&from=web`;
      } catch (e) {
        showError(e.message || "Could not create the payment. Try again in a moment.");
        proceedBtn.disabled = false;
        proceedBtn.textContent = "Continue";
      }
    }

    // Every USDT order pays the same address, so the server reserves an
    // amount unique to this order. That amount, not the txhash, is what ties
    // the payment to this account.
    async function createUsdtOrder() {
      const res = await fetch(`${API_BASE_URL}/api/payments/usdt/order`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ usd: selected.usd }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.amount) throw new Error(data.message || data.error || "");
      return data;
    }

    // Step 1 → Bitcoin pay page, or Step 2 for USDT
    proceedBtn.addEventListener("click", async () => {
      if (!selected) return;
      if (method === "btc") return payWithBitcoin();

      proceedBtn.disabled = true;
      proceedBtn.textContent = "Creating order…";
      try {
        usdtOrder = await createUsdtOrder();
      } catch (e) {
        showError(e.message || "Could not create the order. Try again in a moment.");
        proceedBtn.disabled = false;
        proceedBtn.textContent = "Continue";
        return;
      }
      proceedBtn.disabled = false;
      proceedBtn.textContent = "Continue";

      confirmSlots.textContent = `${usdtOrder.quota} inboxes`;
      confirmCost.textContent = `${usdtOrder.amount} USDT`;
      stepSelect.classList.add("hidden");
      stepConfirm.classList.remove("hidden");
    });

    // Step 2 → Step 1
    modal.querySelector("#back-to-select").addEventListener("click", () => {
      stepConfirm.classList.add("hidden");
      stepSelect.classList.remove("hidden");
    });

    // Step 2 → Step 3
    modal.querySelector("#pay-now-btn").addEventListener("click", () => {
      if (!usdtOrder) return;
      modal.querySelector("#pay-title").textContent = `Buy ${usdtOrder.quota} inboxes`;
      paymentWidget.setAttribute("order_amount", usdtOrder.amount);
      paymentWidget.setAttribute("redirect_url", `/inboxes.html?payment=success&quota=${usdtOrder.quota}`);
      stepConfirm.classList.add("hidden");
      stepPay.classList.remove("hidden");
    });

    // Step 3 → Step 2
    modal.querySelector("#back-to-confirm").addEventListener("click", () => {
      stepPay.classList.add("hidden");
      stepConfirm.classList.remove("hidden");
    });

    function resetModal() {
      stepSelect.classList.remove("hidden");
      stepConfirm.classList.add("hidden");
      stepPay.classList.add("hidden");
      selectError.classList.add("hidden");
      paymentWidget.setAttribute("redirect_url", "/inboxes.html?payment=success");
      proceedBtn.textContent = "Continue";
      selected = options[0] || null;
      method = "btc";
      usdtOrder = null;
      render();
    }

    // Init
    loadPrices();
  }
}
