import { getIsLoggedIn } from "../../../utils/storage.js?v=2";
import { ROUTES } from "../../../utils/constants.js?v=2";

const PRICE_PER_INBOX = 0.05; // $5 for 100
const DAYS = 30;

export function renderPricingPage() {
  setupCalculator();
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
    out.querySelector("[data-inboxes]").textContent = `${inboxes.toLocaleString("en-US")} inboxes`;
  };
  tests.addEventListener("input", update);
  runs.addEventListener("input", update);
  update();
}
