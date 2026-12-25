import { LOCAL_STORAGE_KEYS, ROUTES } from "../../../utils/constants.js?v=2";
import { createElement } from "../../../utils/domHelpers.js?v=2";
import { copyWhenReady } from "../../../utils/clipboard.js?v=2";
import { getCreditBalance, setCreditBalance } from "../../../utils/credits.js?v=2";
import { clearAllAuthData } from "../../../utils/storage.js?v=2";
import { startPolling } from "../../../utils/poll.js?v=2";
import {
  MESSAGE_LIMIT,
  fetchInboxes,
  fetchMessages,
  fetchUserData,
} from "../../../services/apiService.js?v=2";
import { renderInboxesHeader } from "../../molecules/InboxesHeader/index.js?v=2";
import { createInboxDetail } from "../../molecules/InboxDetail/index.js?v=2";
import { createInboxSidebar } from "../../organisms/InboxSidebar/index.js?v=2";
import { createMessageList } from "../../organisms/MessageCards/index.js?v=2";
import { showToast } from "../../atoms/Toast/index.js?v=2";

// Timestamps are whole seconds and mail can be stored slightly out of order,
// so each poll re-reads the last minute and drops what is already on screen.
const OVERLAP_SECONDS = 60;

const PAGE_TITLE = document.title;

export function renderInboxesPage() {
  const urlParams = new URLSearchParams(window.location.search);
  const wantsToBuy = urlParams.has("buy");
  const goToLogin = () => {
    window.location.href = wantsToBuy ? ROUTES.LOGIN_TO_BUY : ROUTES.SIGN_IN;
  };

  if (!localStorage.getItem(LOCAL_STORAGE_KEYS.IS_LOGGED_IN)) {
    goToLogin();
    return;
  }

  const main = document.createElement("main");
  main.id = "main";
  const page = createElement("div", "inboxes-page container");
  if (urlParams.get("payment") === "success") page.appendChild(createPaymentBanner());
  page.appendChild(renderInboxesHeader());

  const panes = createElement("div", "inbox-panes");
  const pane = createElement("section", "inbox-messages");
  pane.setAttribute("aria-label", "Messages");
  // On a phone the list and the messages take turns on screen.
  const back = createElement("button", "inbox-back", `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg> All inboxes`);
  back.type = "button";
  back.addEventListener("click", () => {
    history.pushState(null, "", location.pathname);
    openFromUrl();
  });
  const detail = createElement("div");
  const live = createElement("p", "inbox-live");
  live.hidden = true;
  const messages = createMessageList();
  const announcer = createElement("div", "sr-only");
  announcer.setAttribute("role", "status");
  pane.append(back, detail, live, messages.el, announcer);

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
  let paidFrom = urlParams.get("payment") === "success" ? "unknown" : null; // balance before the payment lands
  let missed = 0; // messages that came in while the tab was in the background

  const sidebar = createInboxSidebar({ onSelect: open, onCreating, onCreated });
  panes.append(sidebar.el, pane);
  page.appendChild(panes);
  main.appendChild(page);
  document.body.appendChild(main);

  if (urlParams.has("payment") || wantsToBuy) {
    window.history.replaceState({}, document.title, window.location.pathname);
  }
  window.addEventListener("popstate", openFromUrl);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    missed = 0;
    document.title = PAGE_TITLE;
  });

  /* --- State → page --- */

  function renderSidebar() {
    sidebar.render({
      inboxes,
      failed: inboxesFailed,
      selected,
      total: hasOlder ? 0 : byId.size,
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
        ? [createInboxDetail(inbox)]
        : inboxes?.length
          ? [createElement("h2", "inbox-detail-address inbox-detail-all", "All messages")]
          : [])
    );
    live.hidden = !inboxes?.length || Boolean(inbox?.expired);
  }

  function renderMessages() {
    // Until both have answered, "nothing here" might not be true.
    if (messagesLoaded && (inboxes || byId.size)) messages.show(selected, describeEmpty());
  }

  function describeEmpty() {
    if (inboxes && !inboxes.length) {
      return {
        title: "Create your first inbox",
        text: "You get an address to paste into a signup form or a test. Codes and links from the mail show up here.",
        action: { label: "Create inbox", onClick: sidebar.create },
      };
    }
    if (inboxes?.find((i) => i.inbox === selected)?.expired) {
      return {
        title: "This inbox has expired",
        text: "It no longer receives mail, and messages are deleted after 7 days. Create a new inbox to carry on.",
        action: { label: "New inbox", onClick: sidebar.create },
      };
    }
    return {
      title: selected ? "No mail yet" : "No messages",
      text: selected
        ? "Send something to this address. It shows up here on its own, usually within seconds."
        : "Messages to any of your inboxes show up here on their own and are kept for 7 days.",
    };
  }

  /* --- Actions --- */

  // The open inbox is in the URL, so the back button, a reload and a shared
  // bookmark all lead to the same place. "#all" matters on a phone only,
  // where the bare page is the list.
  function open(address) {
    const hash = address === null ? "#all" : `#${encodeURIComponent(address)}`;
    if (location.hash !== hash) history.pushState(null, "", hash);
    select(address);
    page.classList.add("is-reading");
    if (isNarrow()) window.scrollTo({ top: 0 });
  }

  function openFromUrl() {
    let hash = "";
    try {
      hash = decodeURIComponent(location.hash.slice(1));
    } catch {
      // A mangled link opens the plain list.
    }
    const known = inboxes?.some((i) => i.inbox === hash);
    page.classList.toggle("is-reading", hash === "all" || Boolean(known));
    select(known ? hash : null);
  }

  function select(address) {
    selected = address;
    if (address === null) unread.clear();
    else unread.delete(address);
    renderSidebar();
    renderDetail();
    renderMessages();
    if (address && hasOlder && !complete.has(address)) loadHistory(address);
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
    open(inbox.inbox);
    showToast((await copied) ? "Inbox created, address copied" : "Inbox created. Copy the address to use it.");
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
    const first = !inboxes;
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
    if (first && inboxes && location.hash) return openFromUrl();
    renderSidebar();
    renderDetail();
    renderMessages();
  }

  async function loadBalance() {
    try {
      const user = await fetchUserData();
      // inbox_quota is the balance: the API decrements it per inbox and adds
      // every purchase to it, so it is already the number to show.
      const balance = typeof user.inbox_quota === "number" ? user.inbox_quota : 0;
      const before = getCreditBalance();
      setCreditBalance(balance);
      balanceKnown = true;
      // Back from paying: keep asking until the inboxes are in.
      if (paidFrom === "unknown") paidFrom = balance;
      else if (paidFrom !== null && balance > Math.min(paidFrom, before ?? paidFrom)) {
        paidFrom = null;
        page.querySelector(".payment-banner")?.replaceWith(createPaymentBanner(balance));
      }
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
      messages.markNew(fresh);
      if (document.hidden) {
        missed += fresh.length;
        document.title = `(${missed}) ${PAGE_TITLE}`;
      }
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
        balanceKnown && paidFrom === null ? null : loadBalance(),
      ]);
      const errors = results.filter((r) => r.status === "rejected").map((r) => r.reason);
      if (errors.length) throw errors.find((e) => e.status === 401) || errors[0];
    },
    {
      onSettled(failures) {
        live.classList.toggle("is-offline", failures > 0);
        live.textContent = failures
          ? "Can't reach the server. Retrying."
          : "Checking for new mail every few seconds";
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

const isNarrow = () => window.matchMedia("(max-width: 899px)").matches;

/** Without a balance: still waiting for the payment. With one: it is in. */
function createPaymentBanner(balance) {
  const banner = document.createElement("div");
  const done = balance !== undefined;
  banner.className = `alert payment-banner ${done ? "alert-success" : "alert-info"}`;
  banner.setAttribute("role", "status");
  banner.innerHTML = `
    ${done ? "" : '<span class="spinner"></span>'}
    <span>${
      done
        ? `<strong>Payment received.</strong> You can create ${balance} inboxes.`
        : "<strong>Payment sent.</strong> Your inboxes are added once it confirms, usually within 1–2 minutes. This page updates on its own."
    }</span>
    <button type="button" class="banner-dismiss">Dismiss</button>
  `;
  banner.querySelector(".banner-dismiss").addEventListener("click", () => banner.remove());
  return banner;
}
