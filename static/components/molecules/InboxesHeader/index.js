import { createElement } from "../../../utils/domHelpers.js";
import { renderBuyQuotaButton } from "../../atoms/BuyMoreQuotaButton/index.js";

/** The balance stays blank until setCreditBalance() is given one. */
export function renderInboxesHeader() {
  const header = createElement("div", "inboxes-header");

  const title = createElement("h1", "inboxes-title");
  title.textContent = "Inbox";

  const balance = createElement("span", "quota-text");
  balance.id = "credit-balance";
  balance.title = "Inboxes you can still create";

  const right = createElement("div", "quota-right");
  right.append(balance, renderBuyQuotaButton());

  header.append(title, right);
  return header;
}
