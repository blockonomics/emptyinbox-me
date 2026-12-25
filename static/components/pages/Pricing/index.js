import { API_BASE_URL } from "../../../utils/constants.js?v=2";
import { getIsLoggedIn } from "../../../utils/storage.js?v=2";
import { ROUTES } from "../../../utils/constants.js?v=2";

const PRICE_PER_INBOX = 0.05; // $5 for 100
const DAYS = 30;
const PACK_USD = 5;

export function renderPricingPage() {
  setupCalculator();
  setupTopUp();
  if (getIsLoggedIn()) {
    const buy = document.getElementById("buy-cta");
    if (buy) buy.href = ROUTES.BUY;
    const free = document.getElementById("free-cta");
    if (free) {
      free.href = ROUTES.INBOXES;
      free.textContent = "Open your inbox";
    }
  }
}

/** Tests that need an inbox x runs a day x 30 days, at the one price there is. */
function setupCalculator() {
  const tests = document.getElementById("calc-tests");
  const runs = document.getElementById("calc-runs");
  const out = document.getElementById("calc-out");
  if (!tests || !runs || !out) return;

  const read = (input) => Math.min(9999, Math.max(0, Math.floor(Number(input.value) || 0)));
  const update = () => {
    const inboxes = read(tests) * read(runs) * DAYS;
    const cost = inboxes * PRICE_PER_INBOX;
    const money = cost.toLocaleString("en-US", {
      style: "currency",
      currency: "USD",
      minimumFractionDigits: Number.isInteger(cost) ? 0 : 2,
    });
    out.querySelector("[data-cost]").textContent = money;
    // Below the smallest purchase the useful answer is how long one lasts.
    const days = Math.floor(PACK_USD / PRICE_PER_INBOX / (inboxes / DAYS));
    out.querySelector("[data-lasts]").textContent =
      inboxes && cost < PACK_USD ? `The smallest purchase, $${PACK_USD}, lasts about ${days} days.` : "";
    out.querySelector("[data-inboxes]").textContent = `${inboxes.toLocaleString("en-US")} inboxes`;
  };
  tests.addEventListener("input", update);
  runs.addEventListener("input", update);
  update();
}

/**
 * A key made without an account has no web inbox to buy from. This asks for the
 * same quote a script would, with that key, and opens the page that takes it.
 */
function setupTopUp() {
  const form = document.getElementById("topup-form");
  if (!form) return;
  const input = document.getElementById("topup-key");
  const button = document.getElementById("topup-btn");
  const error = document.getElementById("topup-error");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const key = input.value.trim();
    error.textContent = key ? "" : "Paste your API key first.";
    if (!key) return input.focus();

    const label = button.textContent;
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span> Getting a price…`;
    try {
      const res = await fetch(`${API_BASE_URL}/api/payments/quote`, {
        method: "POST",
        // The key alone decides which account is paid for, not a login here.
        credentials: "omit",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
        body: JSON.stringify({ usd: PACK_USD }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.pay_url) {
        error.textContent =
          res.status === 401
            ? "We don't know that key. Check that all of it was copied."
            : data.error || data.message || "Couldn't create the payment. Try again in a moment.";
        return;
      }
      window.location.href = `${data.pay_url}&from=key`;
    } catch {
      error.textContent = "Couldn't reach the server. Check your connection and try again.";
    } finally {
      button.disabled = false;
      button.textContent = label;
    }
  });
}
