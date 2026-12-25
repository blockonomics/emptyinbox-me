import { fillKey, highlightCode, setupCodeCopy, setupCodeTabs } from "../../molecules/CodeTabs/index.js?v=2";
import { NEXT_ON_HOME, setupInstantKey } from "../../molecules/InstantKey/index.js?v=2";
import { getIsLoggedIn } from "../../../utils/storage.js?v=2";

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
    document.getElementById("key-fine").innerHTML = 'Your API key is in <a href="/settings.html" class="text-link">Settings</a>.';
    return;
  }
  setupInstantKey(button, slot, {
    next: NEXT_ON_HOME,
    onKey: (key) => fillKey(document.getElementById("code"), key),
  });
}
