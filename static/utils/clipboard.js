/** Write to the clipboard, with a fallback for http pages. Resolves to success. */
export async function writeClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return fallbackCopy(text);
  }
}

function fallbackCopy(text) {
  const textArea = document.createElement("textarea");
  textArea.value = text;
  textArea.style.cssText = "position:fixed;top:0;left:0;opacity:0";
  // Inside an open dialog, focus cannot leave it, so the field goes in there.
  const host = document.activeElement?.closest('[role="dialog"]') || document.body;
  const previous = document.activeElement;
  host.appendChild(textArea);
  textArea.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  textArea.remove();
  previous?.focus?.({ preventScroll: true });
  return ok;
}

const CHECK = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`;

/**
 * Copy and say so on the button. A button with a [data-label] inside changes
 * that text; an icon-only one swaps its icon.
 */
export async function copyToClipboard(text, button) {
  const ok = await writeClipboard(text);
  if (!button || button.dataset.busy) return ok;
  button.dataset.busy = "1";

  const label = button.querySelector("[data-label]") || (button.children.length ? null : button);
  const target = label || button;
  const original = target.innerHTML;
  const name = button.getAttribute("aria-label");
  if (label) label.textContent = ok ? "Copied" : "Copy failed";
  else if (ok) button.innerHTML = CHECK;
  if (name) button.setAttribute("aria-label", ok ? "Copied" : "Copy failed");
  button.classList.toggle("is-copied", ok);

  setTimeout(() => {
    target.innerHTML = original;
    if (name) button.setAttribute("aria-label", name);
    button.classList.remove("is-copied");
    delete button.dataset.busy;
  }, 1600);
  return ok;
}

/**
 * Copy text that is still being fetched. Call it inside the click handler:
 * Safari only allows a clipboard write that starts there, so the pending text
 * is handed over as a promise. Resolves to whether the copy worked.
 */
export async function copyWhenReady(textPromise) {
  try {
    if (window.ClipboardItem && navigator.clipboard?.write) {
      const blob = textPromise.then((text) => new Blob([text], { type: "text/plain" }));
      blob.catch(() => {}); // the caller reports a failed fetch itself
      await navigator.clipboard.write([new ClipboardItem({ "text/plain": blob })]);
      return true;
    }
  } catch {
    // Fall through: some browsers reject a promise here but allow writeText.
  }
  try {
    await navigator.clipboard.writeText(await textPromise);
    return true;
  } catch {
    return false;
  }
}
