import { renderSettingsCards } from "../../molecules/SettingsCards/index.js?v=2";
import { showToast } from "../../atoms/Toast/index.js?v=2";
import { fetchUserData } from "../../../services/apiService.js?v=2";
import { ROUTES, TOAST_TYPES } from "../../../utils/constants.js?v=2";
import { clearAllAuthData, getIsLoggedIn } from "../../../utils/storage.js?v=2";
import { updateUserDisplay } from "./helper.js?v=2";

export async function renderSettingsPage() {
  if (!getIsLoggedIn()) {
    window.location.href = ROUTES.SIGN_IN;
    return;
  }

  const main = document.createElement("main");
  main.id = "main";
  const page = renderSettingsCards();
  main.appendChild(page.el);
  document.body.appendChild(main);

  try {
    const user = await fetchUserData();
    page.setKey(user.api_key);
    updateUserDisplay(user);
  } catch (error) {
    if (error.status === 401) {
      clearAllAuthData();
      window.location.href = ROUTES.SIGN_IN;
      return;
    }
    console.error("User fetch failed:", error);
    page.setKey(null);
    document.getElementById("billing-transactions").textContent = "Couldn't load your purchases.";
    showToast("Couldn't load your settings. Check your connection and reload.", TOAST_TYPES.ERROR);
  }
}
