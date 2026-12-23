export async function copyToClipboard(text, button) {
  try {
    await navigator.clipboard.writeText(text);
    showCopyFeedback(button);
  } catch (err) {
    fallbackCopy(text, button);
  }
}

function fallbackCopy(text, button) {
  const textArea = document.createElement('textarea');
  textArea.value = text;
  document.body.appendChild(textArea);
  textArea.select();
  document.execCommand('copy');
  document.body.removeChild(textArea);
  showCopyFeedback(button);
}

function showCopyFeedback(button) {
  const originalContent = button.innerHTML;
  const originalColor = button.style.color;
  
  button.innerHTML = `
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
      <polyline points="20,6 9,17 4,12"></polyline>
    </svg>
  `;
  button.style.color = '#10b981';
  
  setTimeout(() => {
    button.innerHTML = originalContent;
    button.style.color = originalColor;
  }, 1000);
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
