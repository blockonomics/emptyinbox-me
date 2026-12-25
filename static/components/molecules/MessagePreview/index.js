import { copyToClipboard } from "../../../utils/clipboard.js?v=2";
import {
  createElement,
  extractActivationCode,
  getContentType,
  cleanHtmlContent,
} from "../../../utils/domHelpers.js?v=2";

const SVG_COPY = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>`;
const SVG_OPEN = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7M8 7h9v9"/></svg>`;
const SVG_CHEVRON = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>`;

// The rendered email is somebody else's HTML: it assumes a white page, sets no
// margins of its own, and would otherwise inherit nothing from us. Frame it as
// a sheet of paper rather than letting it bleed into the dark card.
const FRAME_MIN_HEIGHT = 48;
const FRAME_MAX_HEIGHT = 520;

const LINK_LABELS = {
  verification: "Verification link",
  email_verification: "Verification link",
  password_reset: "Password reset link",
  login_link: "Sign-in link",
};

let nextId = 0;

export function createMessagePreview(message) {
  const container = createElement("div", "message-preview");
  const bodyId = `msg-${++nextId}`;

  const senderFull = message.sender || message.from_email || "Unknown";
  const senderName =
    message.from_name ||
    senderFull.match(/^(.+?)\s*<(.+?)>$/)?.[1]?.trim() ||
    senderFull;
  const senderEmail =
    message.from_email || senderFull.match(/<(.+?)>/)?.[1] || senderFull;

  const date = new Date((message.timestamp || 0) * 1000);
  const subject = message.subject || "No subject";
  const recipient = message.inbox || "Unknown";

  // The API extracts the code and the link to click. A response without those
  // fields is from before it did, so fall back to picking them apart here.
  const parsed = "code" in message;
  const isCode = Boolean(message.code) && looksLikeCode(message, subject);
  const code = parsed ? (isCode ? message.code : message.action_url) : legacyCode(message);
  const link = isCode ? message.action_url : null;
  const contentType =
    (message.type && message.type !== "general" && message.type) ||
    (code ? getContentType(message.html_body, message.text_body, subject) : null);

  const plainText = message.text || message.text_body || "";

  container.innerHTML = `
    <div class="msg-head">
      <p class="msg-from"><strong title="${escAttr(senderFull)}">${escText(senderName)}</strong> <span>${escText(senderEmail)}</span></p>
      <time class="msg-date" datetime="${date.toISOString()}" title="${escAttr(date.toLocaleString())}">${formatWhen(date)}</time>
      <h3 class="msg-subject">
        <button type="button" class="msg-toggle" aria-expanded="false" aria-controls="${bodyId}">
          <span>${escText(subject)}</span>${SVG_CHEVRON}
        </button>
      </h3>
      <p class="msg-to">to ${escText(recipient)}</p>
    </div>

    ${code ? buildCodeSection(code, contentType, link) : ""}
    ${buildPreviewSection(message, plainText)}

    <div class="msg-full" id="${bodyId}" hidden>
      <div class="msg-meta">
        <span>Received ${escText(date.toLocaleString())}</span>
        ${message.html_body && plainText ? `<button class="msg-view-toggle" data-view-toggle type="button">View as plain text</button>` : ""}
      </div>
      ${message.html_body
        ? `<div class="msg-frame-wrap"><iframe class="msg-email-frame" sandbox="allow-same-origin" title="Email content" tabindex="-1" scrolling="no"></iframe></div>`
        : ""
      }
      <div class="msg-full-body${message.html_body ? " is-hidden" : ""}">
        <p class="msg-text-body">${escText(plainText || "This message has no text.")}</p>
      </div>
    </div>
  `;

  const toggleButton = container.querySelector(".msg-toggle");
  const full = container.querySelector(".msg-full");
  toggleButton.addEventListener("click", () => {
    const isExpanded = container.classList.toggle("is-expanded");
    full.hidden = !isExpanded;
    toggleButton.setAttribute("aria-expanded", String(isExpanded));
    const frame = container.querySelector(".msg-email-frame");
    if (isExpanded && frame) fitFrame(frame);
  });

  const frame = container.querySelector(".msg-email-frame");
  if (frame && message.html_body) mountEmailFrame(frame, message.html_body);

  const toggle = container.querySelector("[data-view-toggle]");
  if (toggle) {
    toggle.addEventListener("click", () => {
      const wrap = container.querySelector(".msg-frame-wrap");
      const text = container.querySelector(".msg-full-body");
      const showingText = wrap.classList.toggle("is-hidden");
      text.classList.toggle("is-hidden", !showingText);
      toggle.textContent = showingText ? "View formatted email" : "View as plain text";
    });
  }

  container.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.addEventListener("click", () => copyToClipboard(btn.dataset.copy, btn));
  });

  return container;
}

/**
 * The API returns its best guess, which can be a year in the footer or an order
 * number. Only a value the email itself calls a code earns the highlighter.
 */
function looksLikeCode(message, subject) {
  const text = `${subject}\n${message.text || message.text_body || message.preview || ""}`;
  const near = /\b(code|passcode|otp|pin|token|verification|verify|einmalcode|c[oó]digo)\b/i;
  for (let at = text.indexOf(message.code); at !== -1; at = text.indexOf(message.code, at + 1)) {
    if (near.test(text.slice(Math.max(0, at - 80), at + message.code.length + 40))) return true;
  }
  return false;
}

function legacyCode(message) {
  return extractActivationCode(
    message.html_body,
    message.text_body,
    message.subject
  );
}

/** Render the email inside a light "paper" document sized to its content. */
function mountEmailFrame(iframe, htmlBody) {
  iframe.addEventListener("load", () => {
    fitFrame(iframe);
    // Images arrive after load and change the height under us.
    try {
      const doc = iframe.contentDocument;
      if (!doc) return;
      [...doc.images].forEach((img) => {
        if (!img.complete) img.addEventListener("load", () => fitFrame(iframe), { once: true });
      });
    } catch {
      /* cross-origin document — the fallback height in fitFrame applies */
    }
  });
  iframe.srcdoc = wrapEmailHtml(htmlBody);
}

function fitFrame(iframe) {
  let height = null;
  try {
    const doc = iframe.contentDocument;
    if (doc && doc.body) {
      // Measured off the body and the root's box, never the root's
      // scrollHeight: that is floored at the iframe's own viewport height, so
      // a one-line email could only ever grow the frame, never shrink it.
      height = Math.ceil(
        Math.max(
          doc.body.scrollHeight,
          doc.body.offsetHeight,
          doc.documentElement?.getBoundingClientRect().height || 0
        )
      );
    }
  } catch {
    height = null;
  }
  if (!height) {
    iframe.style.height = "320px";
    return;
  }
  const clamped = Math.min(Math.max(height, FRAME_MIN_HEIGHT), FRAME_MAX_HEIGHT);
  iframe.style.height = `${clamped}px`;
  // Only the overflowing case gets a scrollbar, and only one.
  iframe.setAttribute("scrolling", height > FRAME_MAX_HEIGHT ? "auto" : "no");
}

function wrapEmailHtml(htmlBody) {
  return `<!doctype html><html><head><meta charset="utf-8">
<base target="_blank">
<style>
  :root { color-scheme: light; }
  html, body { margin: 0; background: #ffffff; }
  body {
    padding: 16px;
    color: #1a1a1a;
    font: 14px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    word-break: break-word;
  }
  body > :first-child { margin-top: 0; }
  body > :last-child { margin-bottom: 0; }
  img { max-width: 100%; height: auto; }
  table { max-width: 100%; }
  a { color: #1a56db; }
</style></head><body>${htmlBody}</body></html>`;
}

function safeUrl(url) {
  return /^https?:\/\//i.test(url) || url.startsWith("/") ? url : "#";
}

/** The one thing the reader came for, under the highlighter. */
function buildCodeSection(code, contentType, link) {
  const isUrl = /^https?:\/\//i.test(code) || code.startsWith("/");
  const openLink = (url, text) =>
    `<a href="${escAttr(safeUrl(url))}" class="btn btn-secondary" target="_blank" rel="noopener noreferrer">${text} ${SVG_OPEN}</a>`;

  if (isUrl) {
    return `
      <div class="msg-find">
        <p class="msg-find-label">${escText(LINK_LABELS[contentType] || "Link")}</p>
        <span class="msg-link" title="${escAttr(code)}"><span class="mark">${escText(code.replace(/^https?:\/\//i, ""))}</span></span>
        <div class="msg-find-actions">
          ${openLink(code, "Open link")}
          <button type="button" class="btn btn-secondary" data-copy="${escAttr(code)}">${SVG_COPY}<span data-label>Copy link</span></button>
        </div>
      </div>`;
  }

  return `
    <div class="msg-find msg-find--code">
      <span class="msg-code"><span class="mark">${escText(code)}</span></span>
      <div class="msg-find-actions">
        <button type="button" class="btn btn-secondary" data-copy="${escAttr(code)}">${SVG_COPY}<span data-label>Copy code</span></button>
        ${link ? openLink(link, "Open link") : ""}
      </div>
    </div>`;
}

function buildPreviewSection(message, plainText) {
  let content =
    message.preview ||
    plainText.trim() ||
    cleanHtmlContent(message.html_body) ||
    "No preview available";
  content = content.replace(/\s+/g, " ").trim();
  if (content.length > 140) content = content.substring(0, 140) + "…";
  return `<p class="msg-preview-text">${escText(content)}</p>`;
}

export function formatWhen(date) {
  const seconds = (Date.now() - date.getTime()) / 1000;
  if (!Number.isFinite(seconds) || seconds < 0) return dateLabel(date);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  if (seconds < 604800) return `${Math.floor(seconds / 86400)}d ago`;
  return dateLabel(date);
}

function dateLabel(date) {
  return date.toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "2-digit",
  });
}

function escAttr(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function escText(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}
