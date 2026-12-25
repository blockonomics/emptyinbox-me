import { createElement } from "../../../utils/domHelpers.js?v=2";
import { copyToClipboard } from "../../../utils/clipboard.js?v=2";
import { createInboxButtonWithLogic } from "../../molecules/InboxButtonWithLogic/index.js?v=2";
import { lifetimeLabel } from "../../molecules/InboxDetail/index.js?v=2";

// Below this the whole list is readable at a glance and a filter is clutter.
const FILTER_FROM = 9;

const COPY_ICON = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>`;

/**
 * The list of inboxes. Selecting null means every inbox.
 * render() takes: inboxes (null while loading), failed, selected,
 * total (messages in every inbox), countFor(address) and unreadFor(address).
 */
export function createInboxSidebar({ onSelect, onCreating, onCreated }) {
  const el = createElement("aside", "inbox-sidebar");
  el.setAttribute("aria-label", "Inboxes");

  const createButton = createInboxButtonWithLogic({ onCreating, onCreated });

  const filter = createElement("input", "form-input inbox-filter");
  filter.type = "search";
  filter.placeholder = "Find an inbox";
  filter.setAttribute("aria-label", "Find an inbox");
  filter.hidden = true;

  const list = createElement("ul", "inbox-list");
  el.append(createButton, filter, list);

  let last = null;
  filter.addEventListener("input", () => last && render(last));

  function render(state) {
    last = state;
    const { inboxes, failed, selected, total, countFor, unreadFor } = state;

    if (!inboxes) {
      const note = createElement("li", "inbox-list-note");
      note.textContent = failed ? "Couldn't load inboxes. Retrying…" : "Loading inboxes…";
      list.replaceChildren(note);
      return;
    }

    filter.hidden = inboxes.length < FILTER_FROM;
    const query = filter.hidden ? "" : filter.value.trim().toLowerCase();
    const matches = inboxes.filter((i) => i.inbox.toLowerCase().includes(query));

    // Rebuilding drops keyboard focus and scroll, and this runs on new mail.
    const focused = list.contains(document.activeElement)
      ? document.activeElement.dataset.key
      : null;
    const scroll = list.scrollTop;

    const rows = [];
    if (inboxes.length && !query) {
      rows.push(createRow({ title: "All messages", active: selected === null, count: total, onClick: () => onSelect(null) }));
    }
    matches.forEach((inbox) => {
      const address = inbox.inbox;
      rows.push(createRow({
        address,
        title: address.split("@")[0],
        life: lifetimeLabel(inbox),
        active: selected === address,
        count: countFor(address),
        unread: unreadFor(address),
        onClick: () => onSelect(address),
      }));
    });
    if (query && !matches.length) {
      const note = createElement("li", "inbox-list-note");
      note.textContent = "No inbox matches that name.";
      rows.push(note);
    }
    list.replaceChildren(...rows);
    list.scrollTop = scroll;
    if (focused) {
      [...list.querySelectorAll("button")].find((b) => b.dataset.key === focused)?.focus({ preventScroll: true });
    }
  }

  return {
    el,
    render,
    create: () => createButton.click(),
    // A new inbox has to be visible even if a filter would hide it.
    showTop() {
      filter.value = "";
      list.scrollTop = 0;
    },
  };
}

function createRow({ address, title, life, active, count, unread, onClick }) {
  const row = createElement("li", "inbox-row");
  row.classList.toggle("is-active", active);

  const select = createElement("button", "inbox-select");
  select.type = "button";
  select.dataset.key = `select:${address || ""}`;
  if (active) select.setAttribute("aria-current", "true");
  select.addEventListener("click", onClick);

  const name = createElement("span", "inbox-name");
  name.textContent = title;
  name.title = address || title;
  select.appendChild(name);

  if (life) {
    const sub = createElement("span", `inbox-life inbox-life--${life.tone}`);
    sub.textContent = life.short;
    select.appendChild(sub);
  }
  if (unread || count) {
    const badge = createElement("span", unread ? "inbox-count is-new" : "inbox-count");
    badge.textContent = unread ? `${unread} new` : String(count);
    if (!unread) badge.setAttribute("aria-label", `${count} ${count === 1 ? "message" : "messages"}`);
    select.appendChild(badge);
  }
  row.appendChild(select);

  if (address) {
    const copy = createElement("button", "copy-email", COPY_ICON);
    copy.type = "button";
    copy.dataset.key = `copy:${address}`;
    copy.title = "Copy address";
    copy.setAttribute("aria-label", `Copy ${address}`);
    copy.addEventListener("click", () => copyToClipboard(address, copy));
    row.appendChild(copy);
  }
  return row;
}
