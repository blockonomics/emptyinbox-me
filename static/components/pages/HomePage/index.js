// The page itself is static HTML; this only makes the copy buttons work.
export function renderHomePage() {
  const CHECK_ICON = `<svg width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`;

  document.querySelectorAll(".copy-btn").forEach((btn) => {
    const copyIcon = btn.innerHTML;
    const label = btn.getAttribute("aria-label");
    btn.addEventListener("click", async () => {
      const block = btn.closest("[data-copy]");
      try {
        await navigator.clipboard.writeText(block.dataset.copy);
      } catch {
        // Clipboard refused or missing: select the text so it can be copied by hand.
        window.getSelection().selectAllChildren(block.querySelector("pre"));
        return;
      }
      btn.innerHTML = CHECK_ICON;
      btn.setAttribute("aria-label", "Copied");
      setTimeout(() => {
        btn.innerHTML = copyIcon;
        btn.setAttribute("aria-label", label);
      }, 2000);
    });
  });
}
