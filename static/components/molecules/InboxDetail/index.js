import { createElement } from "../../../utils/domHelpers.js?v=2";
import { copyToClipboard } from "../../../utils/clipboard.js?v=2";
import { highlightCode, setupCodeCopy } from "../CodeTabs/index.js?v=2";

const DAY_MS = 86400000;

/** `text` for the open inbox, `short` for a row in the list. */
export function lifetimeLabel(inbox) {
  // Inboxes from before expiry existed come back without the field; treat
  // them as what they are, permanent.
  if (inbox.permanent === undefined || inbox.permanent) {
    return { text: "Permanent", short: "Permanent", tone: "permanent" };
  }
  if (inbox.expired) {
    return { text: "Expired. No longer receives mail", short: "Expired", tone: "expired" };
  }
  const days = Math.ceil((new Date(inbox.expires_at) - Date.now()) / DAY_MS);
  const text = days <= 1 ? "Expires within a day" : `Receives mail for ${days} more days`;
  const short = days <= 1 ? "Last day" : `${days} days left`;
  return { text, short, tone: days <= 7 ? "soon" : "temporary" };
}

/** Header for the open inbox: address, copy, lifetime and how to read it from code. */
export function createInboxDetail(inbox) {
  const container = createElement("div", "inbox-detail");

  const top = createElement("div", "inbox-detail-top");
  const address = createElement("h2", "inbox-detail-address");
  // The only place an address may break is before the @.
  const [name, domain] = inbox.inbox.split("@");
  address.append(name, document.createElement("wbr"), `@${domain}`);
  const copy = createElement("button", inbox.expired ? "btn btn-secondary" : "btn btn-primary", "<span data-label>Copy address</span>");
  copy.type = "button";
  copy.addEventListener("click", () => copyToClipboard(inbox.inbox, copy));
  top.append(address, copy);

  const life = lifetimeLabel(inbox);
  const lifetime = createElement("p", `inbox-lifetime inbox-life--${life.tone}`);
  lifetime.textContent = life.text;

  container.append(top, lifetime);
  if (!inbox.expired) container.append(createApiHint(inbox.inbox));
  return container;
}

function createApiHint(address) {
  const details = createElement("details", "api-hint");
  details.innerHTML = `
    <summary>Read this inbox from a test</summary>
    <div class="code">
      <pre tabindex="0"><code></code></pre>
      <button type="button" class="code-copy" data-copy-code><span data-label>Copy</span></button>
    </div>
    <p>Your key is in <a href="/settings.html" class="text-link">Settings</a>. More in the <a href="/docs.html#messages-list" class="text-link">docs</a>.</p>`;
  details.querySelector("code").textContent =
    `curl "https://emptyinbox.me/api/messages?inbox=${address}" \\\n  -H "Authorization: Bearer $EMPTYINBOX_API_KEY"`;
  highlightCode(details);
  setupCodeCopy(details);
  return details;
}
