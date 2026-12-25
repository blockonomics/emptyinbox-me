import { createElement } from "../../../utils/domHelpers.js?v=2";
import { copyToClipboard } from "../../../utils/clipboard.js?v=2";

/** The key, masked until asked for: settings pages end up in screen shares. */
export function createApiKeyDisplay() {
  const container = createElement("div", "api-key-row");
  container.innerHTML = `
    <code class="api-key" id="api-key-display">Loading…</code>
    <button type="button" class="btn btn-secondary" data-reveal aria-pressed="false" disabled>Show</button>
    <button type="button" class="btn btn-primary" data-copy-key disabled><span data-label>Copy key</span></button>`;

  const display = container.querySelector(".api-key");
  const reveal = container.querySelector("[data-reveal]");
  const copy = container.querySelector("[data-copy-key]");
  let key = "";
  let shown = false;

  const render = () => {
    display.textContent = shown ? key : `${key.slice(0, 4)}${"•".repeat(20)}${key.slice(-4)}`;
    if (shown) display.removeAttribute("aria-label");
    else display.setAttribute("aria-label", `Key ending in ${key.slice(-4)}, hidden`);
    reveal.textContent = shown ? "Hide" : "Show";
    reveal.setAttribute("aria-pressed", String(shown));
  };

  reveal.addEventListener("click", () => {
    shown = !shown;
    render();
  });
  copy.addEventListener("click", () => copyToClipboard(key, copy));

  return {
    el: container,
    setKey(value) {
      if (!value) {
        display.textContent = "Not available. Reload the page to try again.";
        return;
      }
      key = value;
      reveal.disabled = copy.disabled = false;
      render();
    },
  };
}
