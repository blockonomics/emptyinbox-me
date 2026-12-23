import { createElement } from "../../../utils/domHelpers.js";
import { createMessagePreview, formatWhen } from "../../molecules/MessagePreview/index.js";

/**
 * The list of message cards. Every loaded message has a card in the page and
 * changing inbox only hides or shows them, so an opened message stays open
 * and its email frame is not reloaded.
 */
export function createMessageList() {
  const el = createElement("div", "messages-container");
  const state = createElement("div", "", buildSkeletonHTML());
  const cards = createElement("div");
  el.append(state, cards);

  // Newest first, matching the order in the page.
  const entries = [];

  function add(messages) {
    [...messages]
      .sort((a, b) => (a.timestamp || 0) - (b.timestamp || 0))
      .forEach((message) => {
        const card = createElement("div", "message-card");
        card.appendChild(createMessagePreview(message));
        const at = entries.findIndex((e) => (e.message.timestamp || 0) <= (message.timestamp || 0));
        if (at === -1) {
          entries.push({ message, card });
          cards.appendChild(card);
        } else {
          cards.insertBefore(card, entries[at].card);
          entries.splice(at, 0, { message, card });
        }
      });
  }

  /** Show one inbox, or every inbox for null. `empty` describes an empty list. */
  function show(inbox, empty) {
    let visible = 0;
    entries.forEach(({ message, card }) => {
      card.hidden = inbox !== null && message.inbox !== inbox;
      if (!card.hidden) card.style.setProperty("--card-i", Math.min(visible++, 8));
    });
    // The address is already in the heading above.
    el.classList.toggle("is-single-inbox", inbox !== null);
    state.replaceChildren(...(visible ? [] : [buildEmpty(empty)]));
  }

  return {
    el,
    add,
    show,
    showError: () => (state.innerHTML = buildErrorHTML()),
    /** The page stays open, so "just now" has to keep moving. */
    refreshTimes() {
      cards.querySelectorAll("time.msg-date").forEach((time) => {
        time.textContent = formatWhen(new Date(time.dateTime));
      });
    },
  };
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

function buildEmpty({ title, text, action }) {
  const box = createElement("div", "msg-state-container", `
      <svg class="msg-empty-svg" width="88" height="72" viewBox="0 0 88 72" fill="none" aria-hidden="true">
        <rect class="msg-empty-envelope" x="8" y="22" width="72" height="46" rx="6" stroke-width="1.5"/>
        <path class="msg-empty-flap" d="M8 32L44 54L80 32" stroke-width="1.5" stroke-linejoin="round"/>
        <path class="msg-empty-tick" d="M32 8L56 8" stroke-width="1.5" stroke-linecap="round"/>
        <path class="msg-empty-tick" d="M40 2L48 2" stroke-width="1.5" stroke-linecap="round"/>
      </svg>
      <p class="msg-state-title"></p>
      <p class="msg-state-sub"></p>`);
  box.querySelector(".msg-state-title").textContent = title;
  box.querySelector(".msg-state-sub").textContent = text;
  if (action) {
    const button = createElement("button", "btn btn-primary");
    button.type = "button";
    button.textContent = action.label;
    button.addEventListener("click", action.onClick);
    box.appendChild(button);
  }
  return box;
}
