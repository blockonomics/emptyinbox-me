import { createElement } from "../../../utils/domHelpers.js?v=2";
import { createMessagePreview, formatWhen } from "../../molecules/MessagePreview/index.js?v=2";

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
        const card = createElement("article", "message-card");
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
    /** Draw the highlighter across codes that arrived while the page was open. */
    markNew(messages) {
      const ids = new Set(messages.map((m) => m.id));
      entries.forEach(({ message, card }) => card.classList.toggle("is-new", ids.has(message.id)));
    },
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
  <div class="message-card">
    <div class="skel skel-line skel-line-sm"></div>
    <div class="skel skel-line skel-line-md"></div>
    <div class="skel skel-block"></div>
  </div>`;

function buildSkeletonHTML() {
  return `<div class="msg-skeleton" aria-hidden="true">${SKELETON_CARD}${SKELETON_CARD}${SKELETON_CARD}</div>`;
}

function buildErrorHTML() {
  return `
    <div class="msg-state-container">
      <p class="msg-state-title">Couldn't load your messages</p>
      <p class="msg-state-sub">Check your connection. This page keeps trying.</p>
    </div>`;
}

function buildEmpty({ title, text, action }) {
  const box = createElement("div", "msg-state-container", `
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
