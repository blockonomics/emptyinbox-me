import { API_BASE_URL, ROUTES } from "../../../utils/constants.js?v=2";
import { clearAllAuthData } from "../../../utils/storage.js?v=2";

export function renderLogoutButton(className = "btn btn-secondary") {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = "Log out";

  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "Logging out…";
    try {
      await fetch(`${API_BASE_URL}/api/auth/logout`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
      });
    } catch (error) {
      console.error("Logout error:", error);
    }
    // Leave this browser signed out even if the server could not be told.
    clearAllAuthData();
    window.location.href = ROUTES.HOME;
  });
  return button;
}

window.addEventListener("DOMContentLoaded", () => {
  const params = new URLSearchParams(window.location.search);
  const paymentSuccess = params.get("payment");
  const txhash = params.get("txhash");
  const crypto = params.get("crypto");
  const quotaAmount = params.get("quota");

  if (paymentSuccess === "success" && txhash && crypto === "usdt") {
    console.log("Starting payment monitoring for txhash:", txhash);
    console.log("Quota amount:", quotaAmount);

    fetch(`${API_BASE_URL}/api/payments/monitor`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      credentials: "include",
      body: JSON.stringify({
        txhash,
        quotaAmount: quotaAmount ? parseInt(quotaAmount) : null,
      }),
    })
      .then((res) => {
        console.log("Response status:", res.status);
        if (!res.ok) {
          throw new Error(`HTTP error! status: ${res.status}`);
        }
        // Remove query parameters from URL on success
        console.log("Removing query parameters from URL");
        window.history.replaceState(
          {},
          document.title,
          window.location.pathname
        );
        return res.json();
      })
      .then((data) => {
        console.log("Monitoring started:", data);
      })
      .catch((err) => {
        console.error("Error starting monitoring:", err);
      });
  }
});
