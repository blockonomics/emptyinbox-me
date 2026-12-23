import { createCreateInboxButton } from "../../atoms/CreateInboxButton/index.js";
import { createInbox } from "../../../services/apiService.js";
import { ButtonStates } from "../../molecules/ButtonStates/index.js";
import { confirmDialog } from "../../atoms/ConfirmDialog/index.js";
import { setCreditBalance } from "../../../utils/credits.js";

/**
 * onCreating gets a promise of the new address as soon as the button is
 * clicked, while the click still counts as permission to use the clipboard.
 * onCreated gets the new inbox.
 */
export function createInboxButtonWithLogic({ onCreating, onCreated }) {
  const button = createCreateInboxButton();
  button.id = "create-inbox-btn";

  const originalContent = button.innerHTML;

  function show(state, resetAfter) {
    button.innerHTML = state.content;
    button.style.background = state.background || "";
    if (resetAfter) {
      setTimeout(() => {
        button.innerHTML = originalContent;
        button.style.background = "";
      }, resetAfter);
    }
  }

  button.addEventListener("click", async () => {
    button.disabled = true;
    show(ButtonStates.loading("Creating..."));

    const request = createInbox();
    onCreating(
      request.then(({ inbox }) => {
        if (!inbox) throw new Error("No inbox created");
        return inbox.inbox;
      })
    );

    try {
      const { response, success, inbox } = await request;

      if (success) {
        show(ButtonStates.success("Created!"), 2000);
        onCreated(inbox);
      } else if (response.status === 402) {
        show(ButtonStates.error("Out of credits"), 3000);
        setCreditBalance(0);

        const buy = await confirmDialog({
          title: "Out of credits",
          body: "<p>Each new inbox costs <strong>1 credit</strong> and lasts 30 days. Buy credits to keep creating inboxes; your existing inboxes keep receiving mail either way.</p>",
          confirmText: "Buy credits",
          cancelText: "Not now",
        });
        if (buy) document.getElementById("buy-quota-btn")?.click();
      } else {
        throw new Error("Failed to create inbox");
      }
    } catch {
      show(ButtonStates.error("Couldn't create. Try again"), 3000);
    } finally {
      button.disabled = false;
    }
  });

  return button;
}
