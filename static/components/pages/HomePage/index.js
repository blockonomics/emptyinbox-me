// The page itself is static HTML; this only makes the copy buttons work.
export function renderHomePage() {
  const CHECK_ICON = `<svg width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`;

  document.querySelectorAll(".copy-btn").forEach((btn) => {
    const copyIcon = btn.innerHTML;
    btn.addEventListener("click", async () => {
      await navigator.clipboard.writeText(btn.closest("[data-copy]").dataset.copy);
      btn.innerHTML = CHECK_ICON;
      setTimeout(() => { btn.innerHTML = copyIcon; }, 2000);
    });
  });
}
