import { createCreateInboxButton } from "../../atoms/CreateInboxButton/index.js?v=2";
import { showToast } from "../../atoms/Toast/index.js?v=2";
import { createInbox } from "../../../services/apiService.js?v=2";
import { confirmDialog } from "../../atoms/ConfirmDialog/index.js?v=2";
import { setCreditBalance } from "../../../utils/credits.js?v=2";
import { TOAST_TYPES } from "../../../utils/constants.js?v=2";

/**
 * onCreating gets a promise of the new address as soon as the button is
 * clicked, while the click still counts as permission to use the clipboard.
 * onCreated gets the new inbox.
 */
export function createInboxButtonWithLogic({ onCreating, onCreated }) {
  const button = createCreateInboxButton();
  button.id = "create-inbox-btn";
  const label = button.innerHTML;

  button.addEventListener("click", async () => {
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span> Creating…`;

    const request = createInbox();
    onCreating(
      request.then(({ inbox }) => {
        if (!inbox) throw new Error("No inbox created");
        return inbox.inbox;
      })
    );

    let outOfInboxes = false;
    try {
      const { response, success, inbox } = await request;
      if (success) {
        onCreated(inbox);
      } else if (response.status === 402) {
        outOfInboxes = true;
      } else {
        throw new Error("Failed to create inbox");
      }
    } catch {
      showToast("Couldn't create an inbox. Try again in a moment.", TOAST_TYPES.ERROR);
    } finally {
      button.disabled = false;
      button.innerHTML = label;
    }

    if (!outOfInboxes) return;
    setCreditBalance(0);
    const buy = await confirmDialog({
      title: "No inboxes left",
      body: "<p><strong>$5</strong> buys 100 more. Each one receives mail for 30 days.</p>",
      confirmText: "Buy inboxes",
      cancelText: "Not now",
    });
    if (buy) document.getElementById("buy-quota-btn")?.click();
  });

  return button;
}
