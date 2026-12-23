import { LOCAL_STORAGE_KEYS, ROUTES } from "../../../utils/constants.js";
import { createElement } from "../../../utils/domHelpers.js";
import { copyWhenReady } from "../../../utils/clipboard.js";
import { getCreditBalance, setCreditBalance } from "../../../utils/credits.js";
import { clearAllAuthData } from "../../../utils/storage.js";
import { startPolling } from "../../../utils/poll.js";
import {
  MESSAGE_LIMIT,
  fetchInboxes,
  fetchMessages,
  fetchUserData,
} from "../../../services/apiService.js";
import { renderInboxesHeader } from "../../molecules/InboxesHeader/index.js";
import { createInboxDetail } from "../../molecules/InboxDetail/index.js";
import { createInboxSidebar } from "../../organisms/InboxSidebar/index.js";
import { createMessageList } from "../../organisms/MessageCards/index.js";
import { showToast } from "../../atoms/Toast/index.js";

// Timestamps are whole seconds and mail can be stored slightly out of order,
// so each poll re-reads the last minute and drops what is already on screen.
const OVERLAP_SECONDS = 60;

export function renderInboxesPage() {
  const urlParams = new URLSearchParams(window.location.search);
  const wantsToBuy = urlParams.has("buy");
  const goToLogin = () => {
    window.location.href = wantsToBuy ? ROUTES.LOGIN_TO_BUY : ROUTES.LOGIN;
  };

  if (!localStorage.getItem(LOCAL_STORAGE_KEYS.IS_LOGGED_IN)) {
    goToLogin();
    return;
  }

  const main = document.createElement("main");
  const page = createElement("div", "inboxes-page container");
  if (urlParams.get("payment") === "success") page.appendChild(createPaymentBanner());
  page.appendChild(renderInboxesHeader());

  const panes = createElement("div", "inbox-panes");
  const pane = createElement("section", "inbox-messages");
  pane.setAttribute("aria-label", "Messages");
  const detail = createElement("div");
  const messages = createMessageList();
  const announcer = createElement("div", "sr-only");
  announcer.setAttribute("role", "status");
  pane.append(detail, messages.el, announcer);

  let inboxes = null; // null until loaded
  let inboxesFailed = false;
  let messagesLoaded = false;
  let hasOlder = false; // the first load hit the limit, so some mail is missing
  let selected = null; // null shows every inbox
  let newest = 0;
  let balanceKnown = false;
  const byId = new Map();
  const unread = new Map();
  const complete = new Set(); // inboxes whose whole history is loaded

  const sidebar = createInboxSidebar({ onSelect: select, onCreating, onCreated });
  panes.append(sidebar.el, pane);
  page.appendChild(panes);
  main.appendChild(page);
  document.body.appendChild(main);

  if (urlParams.has("payment") || wantsToBuy) {
    window.history.replaceState({}, document.title, window.location.pathname);
  }

  /* --- State → page --- */

  function renderSidebar() {
    sidebar.render({
      inboxes,
      failed: inboxesFailed,
      selected,
      unreadFor: (address) => unread.get(address) || 0,
      // A count that leaves out older mail would be wrong, so show none.
      countFor: (address) =>
        hasOlder && !complete.has(address)
          ? 0
          : [...byId.values()].filter((m) => m.inbox === address).length,
    });
  }

  function renderDetail() {
    const inbox = inboxes?.find((i) => i.inbox === selected);
    detail.replaceChildren(
      ...(inbox
        ? [createInboxDetail(inbox, { onChange: () => { renderSidebar(); renderDetail(); renderMessages(); } })]
        : [])
    );
  }

  function renderMessages() {
    // Until both have answered, "nothing here" might not be true.
    if (messagesLoaded && (inboxes || byId.size)) messages.show(selected, describeEmpty());
  }

  function describeEmpty() {
    if (inboxes && !inboxes.length) {
      return {
        title: "Create your first inbox",
        text: "You get an address to paste into any signup form. The code shows up here.",
        action: { label: "Create inbox", onClick: sidebar.create },
      };
    }
    if (inboxes?.find((i) => i.inbox === selected)?.expired) {
      return {
        title: "This inbox has expired",
        text: "It no longer receives mail. Restore it to use the address again.",
      };
    }
    return {
      title: "Waiting for mail",
      text: "New messages show up here on their own and are kept for 7 days.",
    };
  }

  /* --- Actions --- */

  function select(address) {
    selected = address;
    if (address === null) unread.clear();
    else unread.delete(address);
    renderSidebar();
    renderDetail();
    renderMessages();
    if (address && hasOlder && !complete.has(address)) loadHistory(address);
    // On a phone the messages sit below the list.
    if (window.matchMedia("(max-width: 899px)").matches) {
      pane.scrollIntoView({ block: "start" });
    }
  }

  // Set on click and read once the inbox exists.
  let copied = Promise.resolve(false);
  function onCreating(addressPromise) {
    copied = copyWhenReady(addressPromise);
  }

  async function onCreated(inbox) {
    inboxes = [inbox, ...(inboxes || []).filter((i) => i.inbox !== inbox.inbox)];
    complete.add(inbox.inbox);
    const balance = getCreditBalance();
    if (balance !== null) setCreditBalance(Math.max(0, balance - 1));
    sidebar.showTop();
    select(inbox.inbox);
    showToast((await copied) ? "Address copied" : "Inbox created. Copy the address to use it.");
  }

  /* --- Loading --- */

  /** Store messages not seen before and return them. */
  function remember(list) {
    const fresh = list.filter((m) => !byId.has(m.id));
    fresh.forEach((m) => byId.set(m.id, m));
    messages.add(fresh);
    return fresh;
  }

  async function loadHistory(address) {
    try {
      const list = (await fetchMessages({ inbox: address })) || [];
      complete.add(address);
      if (remember(list).length && selected === address) renderMessages();
      renderSidebar();
    } catch {
      // What is already loaded stays up; opening the inbox again retries.
    }
  }

  async function loadInboxes() {
    try {
      const list = (await fetchInboxes()) || [];
      // One created while this was in flight is not in the answer yet.
      const known = new Set(list.map((i) => i.inbox));
      inboxes = [...(inboxes || []).filter((i) => !known.has(i.inbox)), ...list];
      inboxesFailed = false;
    } catch (error) {
      if (error.status === 401) throw error;
      inboxesFailed = true;
    }
    renderSidebar();
    renderDetail();
    renderMessages();
  }

  async function loadBalance() {
    try {
      const user = await fetchUserData();
      // inbox_quota is the balance: the API decrements it per inbox and adds
      // every purchase to it, so it is already the number to show.
      setCreditBalance(typeof user.inbox_quota === "number" ? user.inbox_quota : 0);
      balanceKnown = true;
    } catch (error) {
      if (error.status === 401) throw error;
    }
  }

  async function loadMessages() {
    const since = newest ? newest - OVERLAP_SECONDS : undefined;
    let list;
    try {
      list = (await fetchMessages({ since })) || [];
    } catch (error) {
      if (!messagesLoaded && error.status !== 401) messages.showError();
      throw error;
    }
    const first = !messagesLoaded;
    messagesLoaded = true;
    if (first) hasOlder = list.length >= MESSAGE_LIMIT;

    const fresh = remember(list);
    list.forEach((m) => (newest = Math.max(newest, m.timestamp || 0)));

    if (!first && fresh.length) {
      fresh
        .filter((m) => selected !== null && m.inbox !== selected)
        .forEach((m) => unread.set(m.inbox, (unread.get(m.inbox) || 0) + 1));
      announcer.textContent =
        fresh.length === 1
          ? `New message: ${fresh[0].subject || "No subject"}`
          : `${fresh.length} new messages`;
      // Mail for an address not in the list: it was created over the API.
      if (inboxes && fresh.some((m) => !inboxes.some((i) => i.inbox === m.inbox))) {
        await loadInboxes();
      }
    }
    if (first || fresh.length) {
      renderSidebar();
      renderMessages();
    }
    messages.refreshTimes();
  }

  renderSidebar();
  let buyPending = wantsToBuy;
  startPolling(
    async () => {
      const results = await Promise.allSettled([
        loadMessages(),
        // Loaded once, and retried here for as long as they have not been.
        inboxes ? null : loadInboxes(),
        balanceKnown ? null : loadBalance(),
      ]);
      const errors = results.filter((r) => r.status === "rejected").map((r) => r.reason);
      if (errors.length) throw errors.find((e) => e.status === 401) || errors[0];
    },
    {
      onSettled() {
        // Pricing and settings link here to buy. Opened after the first round
        // so the balance is in and an ended session goes to login instead.
        if (buyPending) document.getElementById("buy-quota-btn")?.click();
        buyPending = false;
      },
      onUnauthorized() {
        clearAllAuthData();
        goToLogin();
      },
    }
  );
}

function createPaymentBanner() {
  const banner = document.createElement("div");
  banner.className = "alert alert-info payment-pending-banner";
  banner.innerHTML = `
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;margin-top:1px" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
    <span><strong>Payment submitted.</strong> Your credits will be added once the transaction confirms on-chain — usually within 1–2 minutes. Refresh to see your updated balance.</span>
    <button class="banner-dismiss" aria-label="Dismiss">&times;</button>
  `;
  banner.querySelector(".banner-dismiss").addEventListener("click", () => banner.remove());
  return banner;
}
