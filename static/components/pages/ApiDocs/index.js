import { fetchUserData } from "../../../services/apiService.js?v=2";
import { getIsLoggedIn } from "../../../utils/storage.js?v=2";
import { fillKey, highlightCode, setupCodeCopy } from "../../molecules/CodeTabs/index.js?v=2";
import { NEXT_ON_DOCS, setupInstantKey } from "../../molecules/InstantKey/index.js?v=2";

// The reference itself is static HTML; this only attaches behaviour.
export function renderApiDocsPage() {
  setupKey();
  highlightCode();
  setupCodeCopy();
  setupContents();
}

/** Swap the placeholder for a real key, so samples can be pasted and run. */
function setupKey() {
  const button = document.getElementById("docs-key-btn");
  const slot = document.getElementById("docs-key-slot");
  const title = document.getElementById("docs-key-title");
  const text = document.getElementById("docs-key-text");
  if (!button) return;

  const fill = (key) => {
    fillKey(document.querySelector(".docs-content"), key);
    title.textContent = "Your key is in the samples";
    text.textContent = "Copy any of them and run it. Reload the page to take the key out.";
  };

  if (!getIsLoggedIn()) {
    setupInstantKey(button, slot, { next: NEXT_ON_DOCS, onKey: fill });
    return;
  }

  // Only on request: a page of samples is easy to screenshot by accident.
  text.innerHTML = `Every sample on this page says <code>YOUR_API_KEY</code>. Fill in yours and they are ready to paste.`;
  button.textContent = "Use my key";
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const { api_key: key } = await fetchUserData();
      if (!key) throw new Error("No key");
      fill(key);
      button.remove();
    } catch {
      text.textContent = "Couldn't load your key. Copy it from Settings instead.";
      button.disabled = false;
    }
  });
}

/** Sidebar: marks the section on screen, and opens as a panel on small screens. */
function setupContents() {
  const toggle = document.getElementById("sidebar-toggle");
  const sidebar = document.getElementById("docs-sidebar");
  const overlay = document.getElementById("sidebar-overlay");
  const links = [...sidebar.querySelectorAll('.side-link[href^="#"]')];
  const targets = links.map((l) => document.querySelector(l.hash)).filter(Boolean);

  const markCurrent = () => {
    // The last heading above the reading line, a third of the way down.
    const line = window.innerHeight / 3;
    let current = targets[0];
    targets.forEach((t) => {
      if (t.getBoundingClientRect().top <= line) current = t;
    });
    links.forEach((l) => {
      if (l.hash === `#${current.id}`) {
        if (l.hasAttribute("aria-current")) return;
        l.setAttribute("aria-current", "true");
        // Keep it in view inside the sidebar without moving the page.
        const top = l.offsetTop - sidebar.clientHeight / 2;
        if (!toggle.offsetParent) sidebar.scrollTo({ top });
      } else {
        l.removeAttribute("aria-current");
      }
    });
  };
  let queued = false;
  window.addEventListener("scroll", () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      markCurrent();
    });
  }, { passive: true });
  markCurrent();

  const setOpen = (open) => {
    sidebar.classList.toggle("is-open", open);
    overlay.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "Close contents" : "Contents";
    document.body.style.overflow = open ? "hidden" : "";
  };
  toggle.addEventListener("click", () => setOpen(!sidebar.classList.contains("is-open")));
  overlay.addEventListener("click", () => setOpen(false));
  links.forEach((l) => l.addEventListener("click", () => setOpen(false)));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && sidebar.classList.contains("is-open")) {
      setOpen(false);
      toggle.focus();
    }
  });
}
