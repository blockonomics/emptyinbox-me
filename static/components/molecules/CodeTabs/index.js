import { copyToClipboard } from "../../../utils/clipboard.js?v=2";

/** Wire up every [data-tabs] block: role=tab buttons, arrow keys, panels. */
export function setupCodeTabs(root = document) {
  root.querySelectorAll("[data-tabs]").forEach((block) => {
    const tabs = [...block.querySelectorAll('[role="tab"]')];

    const select = (tab, focus) => {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tab.focus();
    };

    tabs.forEach((tab, i) => {
      tab.addEventListener("click", () => select(tab));
      tab.addEventListener("keydown", (e) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (!step) return;
        e.preventDefault();
        select(tabs[(i + step + tabs.length) % tabs.length], true);
      });
    });
    if (tabs.length) select(tabs.find((t) => t.getAttribute("aria-selected") === "true") || tabs[0]);
  });
}

/** Copy buttons take their text from the code on screen, so they cannot drift. */
export function setupCodeCopy(root = document) {
  root.querySelectorAll("[data-copy-code]").forEach((button) => {
    button.addEventListener("click", () => {
      const scope = button.closest(".code");
      const code = [...scope.querySelectorAll("pre")].find((pre) => pre.offsetParent !== null);
      if (code) copyToClipboard(code.dataset.copy || code.textContent.trim(), button);
    });
  });
}

const PLACEHOLDER = "YOUR_API_KEY";

/** Swap the placeholder for a real key, so samples can be pasted and run. */
export function fillKey(root, key) {
  root.querySelectorAll("pre code").forEach((code) => {
    if (!code.textContent.includes(PLACEHOLDER)) return;
    code.textContent = code.textContent.replaceAll(PLACEHOLDER, key);
  });
  highlightCode(root);
}

const TOKENS = /("(?:[^"\\\n]|\\.)*"(?=\s*:))|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)|((?:^|(?<=\s))(?:#|\/\/)[^\n]*)/gm;

/** Colour strings, JSON keys and comments. Enough to scan by, with no library. */
export function highlightCode(root = document) {
  root.querySelectorAll("pre code").forEach((code) => {
    if (code.children.length) return; // already marked up by hand
    const text = code.textContent;
    const out = document.createDocumentFragment();
    let at = 0;
    for (const match of text.matchAll(TOKENS)) {
      out.append(text.slice(at, match.index));
      const span = document.createElement("span");
      span.className = match[1] ? "tok-k" : match[2] ? "tok-s" : "tok-c";
      span.textContent = match[0];
      out.append(span);
      at = match.index + match[0].length;
    }
    out.append(text.slice(at));
    code.replaceChildren(out);
    markFound(code);
  });
}

/** data-mark names the expression that holds the code from the email. */
function markFound(code) {
  const wanted = code.dataset.mark;
  if (!wanted) return;
  [...code.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE).forEach((node) => {
    const at = node.data.lastIndexOf(`${wanted})`);
    if (at === -1) return;
    const found = node.splitText(at);
    found.splitText(wanted.length);
    const mark = document.createElement("mark");
    found.replaceWith(mark);
    mark.textContent = wanted;
  });
}
