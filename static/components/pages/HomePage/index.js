import { highlightCode, setupCodeCopy, setupCodeTabs } from "../../molecules/CodeTabs/index.js";
import { setupInstantKey } from "../../molecules/InstantKey/index.js";
import { getIsLoggedIn } from "../../../utils/storage.js";

// The page itself is static HTML; this only attaches behaviour.
export function renderHomePage() {
  highlightCode();
  setupCodeTabs();
  setupCodeCopy();

  const button = document.getElementById("instant-key");
  const slot = document.getElementById("instant-key-slot");
  if (!button || !slot) return;
  if (getIsLoggedIn()) {
    // They have a key already, on the settings page.
    const link = document.createElement("a");
    link.className = "btn btn-primary";
    link.href = "/inboxes.html";
    link.textContent = "Open your inbox";
    button.replaceWith(link);
    return;
  }
  setupInstantKey(button, slot);
}
