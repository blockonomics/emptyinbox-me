import { createElement } from "../../../utils/domHelpers.js";
import { createMessagePreview, formatWhen } from "../../molecules/MessagePreview/index.js";
import { fetchMessages } from "../../../services/apiService.js";
import { ROUTES } from "../../../utils/constants.js";
import { clearAllAuthData } from "../../../utils/storage.js";

const POLL_MS = 4000;
const POLL_MAX_MS = 60000;
// Timestamps are whole seconds and mail can be stored slightly out of order,
// so each poll re-reads the last minute and drops what is already on screen.
const OVERLAP_SECONDS = 60;

export function createMessageCards() {
  const container = createElement("div", "messages-container");
  container.id = "messages-container";
  container.innerHTML = buildSkeletonHTML();

  const announcer = createElement("div", "sr-only");
  announcer.setAttribute("role", "status");

  const wrapper = createElement("div");
  wrapper.append(announcer, container);
  startPolling(container, announcer);
  return wrapper;
}

/** Load the list, then keep it live for as long as the tab is visible. */
function startPolling(container, announcer) {
  const seen = new Set();
  let newest = 0;
  let loaded = false;
  let failures = 0;
  let timer = null;
  let inFlight = false;

  function remember(messages) {
    messages.forEach((m) => {
      seen.add(m.id);
      newest = Math.max(newest, m.timestamp || 0);
    });
  }

  async function poll() {
    if (inFlight) return;
    inFlight = true;
    try {
      const since = newest ? newest - OVERLAP_SECONDS : undefined;
      const messages = (await fetchMessages({ since })) || [];
      failures = 0;
      if (!loaded) {
        loaded = true;
        displayAllMessages(container, messages);
      } else {
        const fresh = messages.filter((m) => !seen.has(m.id));
        if (fresh.length) {
          prependMessages(container, fresh);
          announcer.textContent =
            fresh.length === 1
              ? `New message: ${fresh[0].subject || "No subject"}`
              : `${fresh.length} new messages`;
        }
      }
      remember(messages);
    } catch (error) {
      if (error.status === 401) {
        clearAllAuthData();
        window.location.href = ROUTES.LOGIN;
        return;
      }
      failures += 1;
      // Once the list is up, a failed poll leaves it alone and retries.
      if (!loaded) container.innerHTML = buildErrorHTML();
    } finally {
      inFlight = false;
    }
    refreshTimes(container);
    schedule();
  }

  function schedule() {
    clearTimeout(timer);
    if (document.hidden) return;
    timer = setTimeout(poll, Math.min(POLL_MS * 2 ** failures, POLL_MAX_MS));
  }

  // Coming back from the site that sent the code is the moment it matters
  // most, so check at once rather than waiting out the interval.
  document.addEventListener("visibilitychange", () => {
    clearTimeout(timer);
    if (!document.hidden) poll();
  });

  poll();
}

/** The page now stays open, so "just now" has to keep moving. */
function refreshTimes(container) {
  container.querySelectorAll("time.msg-date").forEach((el) => {
    el.textContent = formatWhen(new Date(el.dateTime));
  });
}

const SKELETON_CARD = `
  <div class="msg-skeleton-card">
    <div class="msg-skel-header">
      <div class="skel skel-avatar"></div>
      <div class="skel skel-line skel-line-md"></div>
      <div class="skel skel-line skel-line-sm" style="margin-left:auto"></div>
    </div>
    <div class="skel skel-block"></div>
  </div>`;

function buildSkeletonHTML() {
  return `<div class="msg-skeleton">${SKELETON_CARD}${SKELETON_CARD}${SKELETON_CARD}</div>`;
}

function buildErrorHTML() {
  return `
    <div class="msg-state-container">
      <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" class="msg-state-icon msg-state-icon--error" aria-hidden="true">
        <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
      </svg>
      <p class="msg-state-title">Couldn't load messages</p>
      <p class="msg-state-sub">Check your connection. Retrying automatically.</p>
    </div>`;
}

function buildEmptyHTML() {
  return `
    <div class="msg-state-container">
      <svg class="msg-empty-svg" width="88" height="72" viewBox="0 0 88 72" fill="none" aria-hidden="true">
        <rect class="msg-empty-envelope" x="8" y="22" width="72" height="46" rx="6" stroke-width="1.5"/>
        <path class="msg-empty-flap" d="M8 32L44 54L80 32" stroke-width="1.5" stroke-linejoin="round"/>
        <path class="msg-empty-tick" d="M32 8L56 8" stroke-width="1.5" stroke-linecap="round"/>
        <path class="msg-empty-tick" d="M40 2L48 2" stroke-width="1.5" stroke-linecap="round"/>
      </svg>
      <p class="msg-state-title">No messages yet</p>
      <p class="msg-state-sub">New mail shows up here on its own. No need to refresh.</p>
      <a href="${ROUTES.INBOXES}" class="msg-state-cta">View Inboxes</a>
    </div>`;
}

function displayAllMessages(container, messages) {
  container.innerHTML = "";
  if (messages.length === 0) {
    container.innerHTML = buildEmptyHTML();
    return;
  }
  container.append(...messages.map(createCard));
}

/** Add to the top without rebuilding, so an opened message stays open. */
function prependMessages(container, messages) {
  container.querySelector(".msg-state-container")?.remove();
  container.prepend(...messages.map(createCard));
}

function createCard(message, index) {
  const card = createElement("div", "message-card");
  card.style.setProperty("--card-i", index);
  card.appendChild(createMessagePreview(message));
  return card;
}
