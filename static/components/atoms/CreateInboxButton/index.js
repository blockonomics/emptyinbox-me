import { createElement } from "../../../utils/domHelpers.js?v=2";

export function createCreateInboxButton() {
  const button = createElement("button", "btn btn-primary btn-full create-inbox-btn");
  button.type = "button";
  button.innerHTML = `
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
    New inbox`;
  return button;
}
