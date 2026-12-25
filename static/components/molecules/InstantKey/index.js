import { API_BASE_URL } from "../../../utils/constants.js?v=2";
import { copyToClipboard } from "../../../utils/clipboard.js?v=2";
import { formatInboxes } from "../../../utils/credits.js?v=2";

const TOP_UP = `<a href="/pricing.html#topup-title" class="text-link">Buy more inboxes for it</a>`;
const NEXT = `<a href="/docs.html" class="text-link">Read the docs</a> ${TOP_UP}`;
export const NEXT_ON_HOME = `<a href="#code" class="text-link">Use it in a test</a> ${NEXT}`;
export const NEXT_ON_DOCS = TOP_UP;

/**
 * Turn a button into "get a key right here": the same POST /auth/register a
 * script would make. The key replaces the button's container on success.
 */
export function setupInstantKey(button, slot, { onKey, next = NEXT } = {}) {
  const label = button.innerHTML;

  button.addEventListener("click", async () => {
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span> Creating key…`;
    slot.querySelector(".key-error")?.remove();
    try {
      const res = await fetch(`${API_BASE_URL}/api/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.api_key) {
        const error = new Error(data.message || "");
        error.fromServer = Boolean(data.message);
        throw error;
      }
      // Shown, never stored: closing the page loses it, and the card says so.
      showKey(slot, data, next, onKey);
      slot.querySelector("[data-copy-key]")?.focus({ preventScroll: true });
    } catch (error) {
      const note = document.createElement("p");
      note.className = "key-error";
      note.setAttribute("role", "alert");
      note.textContent = error.fromServer
        ? error.message
        : "Couldn't create a key. Check your connection and try again.";
      slot.appendChild(note);
    } finally {
      button.disabled = false;
      button.innerHTML = label;
    }
  });
}

function showKey(slot, { api_key: key, inbox_quota: quota }, next, onKey) {
  const card = document.createElement("div");
  card.className = "key-card";
  card.setAttribute("role", "group");
  card.setAttribute("aria-label", "Your API key");
  card.innerHTML = `
    <div class="key-card-top">
      <strong>Your API key</strong>
      <span data-quota></span>
    </div>
    <div class="key-row">
      <code class="key-value"></code>
      <button type="button" class="btn btn-primary btn-sm" data-copy-key><span data-label>Copy</span></button>
    </div>
    <p class="key-note"></p>
    <p class="key-next">${next}</p>`;
  card.querySelector(".key-value").textContent = key;
  const known = typeof quota === "number";
  card.querySelector("[data-quota]").textContent = known ? `${formatInboxes(quota)} left` : "";
  card.querySelector(".key-note").textContent = quota === 0
    ? "This key works but has no free inboxes, because several accounts were made from your network today. Save it: we can't show it again."
    : "Save it now, for example as the CI secret EMPTYINBOX_API_KEY. We can't show it again.";
  const copy = card.querySelector("[data-copy-key]");
  copy.addEventListener("click", () => copyToClipboard(key, copy));
  slot.replaceChildren(card);
  onKey?.(key);
}
