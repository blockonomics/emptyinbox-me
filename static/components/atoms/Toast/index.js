import { TOAST_TYPES } from "../../../utils/constants.js?v=2";

let hideTimer = null;

export function showToast(message, type = TOAST_TYPES.SUCCESS) {
  let toast = document.getElementById("toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "toast";
    // Announced by screen readers without taking focus.
    toast.setAttribute("role", "status");
    document.body.appendChild(toast);
  }
  toast.className = `toast toast--${type}`;
  toast.textContent = message;
  toast.offsetHeight; // start the transition from the hidden state
  toast.classList.add("is-visible");

  // A second toast restarts the clock, or the first one's timer cuts it short.
  clearTimeout(hideTimer);
  hideTimer = setTimeout(() => toast.classList.remove("is-visible"), 3500);
}
