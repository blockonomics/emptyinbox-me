import { createElement } from "../../../utils/domHelpers.js";
import { copyToClipboard } from "../../../utils/clipboard.js";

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

/** Header for the open inbox: address, copy and lifetime. */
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

  container.append(top, footer);
  return container;
}
