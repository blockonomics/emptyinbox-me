import { createElement } from "../../../utils/domHelpers.js";
import { copyToClipboard } from "../../../utils/clipboard.js";
import { confirmDialog } from "../../atoms/ConfirmDialog/index.js";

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

/** Header for the open inbox: address, copy, lifetime and the keep action. */
export function createInboxDetail(inbox) {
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
    keep.textContent = inbox.expired ? "Restore permanently" : "Keep permanently";
    keep.title = "Keep this address receiving mail forever, e.g. for password resets";
    keep.addEventListener("click", offerPurchase);
    footer.appendChild(keep);
  }

  container.append(top, footer);
  return container;
}

// Free inboxes expire; any payment makes every inbox on the account permanent.
async function offerPurchase() {
  const buy = await confirmDialog({
    title: "Keep your inboxes forever",
    body: "<p>$5 makes every inbox you have permanent, expired ones included, and adds 100 more that never expire.</p>",
    confirmText: "Buy inboxes",
    cancelText: "Not now",
  });
  if (buy) document.getElementById("buy-quota-btn")?.click();
}
