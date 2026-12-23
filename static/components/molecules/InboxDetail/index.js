import { createElement } from "../../../utils/domHelpers.js";
import { keepInbox } from "../../../services/apiService.js";
import { copyToClipboard } from "../../../utils/clipboard.js";
import { showToast } from "../../atoms/Toast/index.js";
import { KEEP_INBOX_CREDITS } from "../../../utils/constants.js";
import { confirmDialog } from "../../atoms/ConfirmDialog/index.js";
import { formatCredits, getCreditBalance, setCreditBalance } from "../../../utils/credits.js";

const DAY_MS = 86400000;

/** `text` for the open inbox, `short` for a row in the list. */
export function lifetimeLabel(inbox) {
  // Inboxes from before expiry existed come back without the field; treat
  // them as what they are, permanent.
  if (inbox.permanent === undefined || inbox.permanent) {
    return { text: "Permanent", short: "Permanent", tone: "permanent" };
  }
  if (inbox.expired) {
    return { text: "Expired · no longer receiving mail", short: "Expired", tone: "expired" };
  }
  const days = Math.ceil((new Date(inbox.expires_at) - Date.now()) / DAY_MS);
  const text = days <= 1 ? "Expires within a day" : `Expires in ${days} days`;
  return { text, short: text, tone: days <= 7 ? "soon" : "temporary" };
}

/**
 * Header for the open inbox: address, copy, lifetime and the keep action.
 * onChange runs after the inbox is made permanent.
 */
export function createInboxDetail(inbox, { onChange }) {
  const container = createElement("div", "inbox-detail");

  const top = createElement("div", "inbox-detail-top");
  const address = createElement("h2", "inbox-detail-address");
  address.textContent = inbox.inbox;
  const copy = createElement("button", "btn btn-secondary btn-sm");
  copy.type = "button";
  copy.textContent = "Copy address";
  copy.addEventListener("click", () => copyToClipboard(inbox.inbox, copy));
  top.append(address, copy);

  const life = lifetimeLabel(inbox);
  const footer = createElement("div", "inbox-lifetime");
  const badge = createElement("span", `lifetime-badge lifetime-${life.tone}`);
  badge.textContent = life.text;
  footer.appendChild(badge);

  if (life.tone !== "permanent") {
    const keep = createElement("button", "keep-inbox-btn");
    keep.type = "button";
    keep.textContent = inbox.expired
      ? `Restore permanently · ${KEEP_INBOX_CREDITS} credits`
      : `Keep permanently · ${KEEP_INBOX_CREDITS} credits`;
    keep.title = "Keep this address receiving mail forever, e.g. for password resets";
    keep.addEventListener("click", () => onKeep(inbox, keep, onChange));
    footer.appendChild(keep);
  }

  container.append(top, footer);
  return container;
}

const escapeHtml = (s) =>
  String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Short of credits: say so and offer the purchase, instead of a confirm the
// server is only going to refuse.
async function offerPurchase(have) {
  const buy = await confirmDialog({
    title: "Not enough credits",
    body: `<p>Keeping an inbox costs <strong>${formatCredits(KEEP_INBOX_CREDITS)}</strong>. You have <strong>${formatCredits(have)}</strong>.</p>`,
    confirmText: "Buy credits",
  });
  if (buy) document.getElementById("buy-quota-btn")?.click();
}

async function onKeep(inbox, button, onChange) {
  const balance = getCreditBalance();
  if (balance !== null && balance < KEEP_INBOX_CREDITS) return offerPurchase(balance);

  const ok = await confirmDialog({
    title: inbox.expired ? "Restore this inbox permanently?" : "Keep this inbox permanently?",
    body:
      `<p><strong>${escapeHtml(inbox.inbox)}</strong> will never expire and keeps receiving mail, ` +
      `so password resets for accounts signed up with it keep arriving.</p>` +
      `<p>Costs <strong>${formatCredits(KEEP_INBOX_CREDITS)}</strong>, once` +
      (balance !== null ? `. You will have ${formatCredits(balance - KEEP_INBOX_CREDITS)} left.` : ".") +
      `</p>`,
    confirmText: `Keep for ${KEEP_INBOX_CREDITS} credits`,
  });
  if (!ok) return;

  button.disabled = true;
  try {
    const { status, ok, body } = await keepInbox(inbox.inbox);
    if (ok) {
      Object.assign(inbox, { permanent: true, expired: false, expires_at: null });
      if (typeof body.inbox_quota === "number") setCreditBalance(body.inbox_quota);
      showToast("Inbox is now permanent");
      onChange();
      return;
    }
    if (status === 402) {
      setCreditBalance(body.credits_available ?? 0);
      button.disabled = false;
      return offerPurchase(body.credits_available ?? 0);
    } else {
      showToast(body.message || "Could not keep inbox", "error");
    }
  } catch {
    showToast("Could not keep inbox", "error");
  }
  button.disabled = false;
}
