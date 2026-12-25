import { LOCAL_STORAGE_KEYS, ROUTES } from "../../../utils/constants.js?v=2";
import {
  checkUsername,
  registerCredential,
  verifyAuthentication,
} from "../../../services/apiService.js?v=2";
import { setupInstantKey } from "../../molecules/InstantKey/index.js?v=2";

const params = new URLSearchParams(window.location.search);
const wantsToBuy = params.get("next") === "buy";

// Fixed destinations only: a free-form return URL would be an open redirect.
const afterLogin = () => (wantsToBuy ? ROUTES.BUY : ROUTES.INBOXES);

export function renderLoginPage() {
  const main = document.createElement("main");
  main.id = "main";
  main.innerHTML = `
    <div class="login-page container">
      <section class="login" aria-labelledby="login-title">
        <h1 id="login-title"></h1>
        <p class="login-lede" id="login-lede"></p>

        <form id="create-form" novalidate>
          <div class="form-group">
            <label for="username-input">Username</label>
            <input type="text" id="username-input" class="form-input" autocomplete="username"
              autocapitalize="none" spellcheck="false" aria-describedby="username-hint error-message" />
            <p class="form-hint" id="username-hint">At least 3 characters. It only has to be unique.</p>
          </div>
          <p class="form-error" id="error-message" role="alert"></p>
          <button id="continue-btn" type="submit" class="btn btn-primary btn-lg btn-full">Create account</button>
        </form>

        <div id="sign-in">
          <p class="form-error" id="sign-in-error" role="alert"></p>
          <button id="sign-in-btn" type="button" class="btn btn-primary btn-lg btn-full">Log in with a passkey</button>
        </div>

        <p class="login-switch"><span id="switch-text"></span> <button type="button" id="switch-btn" class="link-button"></button></p>

        <details class="login-help">
          <summary>What is a passkey?</summary>
          <p>Your device creates it and unlocks it with your fingerprint, face or PIN. There is no password to remember or leak. If your passkeys sync, through iCloud Keychain or Google Password Manager for example, you can log in from your other devices too.</p>
        </details>
      </section>

      <aside class="login-aside" aria-labelledby="key-title">
        <h2 id="key-title">Only need a key for CI?</h2>
        <p>Skip the account. You get a key with up to 5 free inboxes, and everything works over the API. The web inbox needs an account.</p>
        <div id="instant-key-slot">
          <button type="button" id="instant-key" class="btn btn-secondary">Get a key without an account</button>
        </div>
      </aside>
    </div>
  `;
  document.body.appendChild(main);
  initializeLogin(main);
}

function initializeLogin(main) {
  const $ = (id) => main.querySelector(`#${id}`);
  const form = $("create-form");
  const input = $("username-input");
  const createBtn = $("continue-btn");
  const signInBtn = $("sign-in-btn");
  let busy = false;

  setupInstantKey($("instant-key"), $("instant-key-slot"));

  function setMode(signingIn) {
    $("login-title").textContent = signingIn ? "Log in" : "Create your account";
    $("login-lede").textContent = wantsToBuy
      ? signingIn
        ? "Log in and we'll take you to the purchase."
        : "Inboxes you buy are kept on an account. It takes a username and a passkey."
      : signingIn
        ? "Use the passkey you created with your account."
        : "5 inboxes free. No password or email address, just a username and a passkey.";
    form.hidden = signingIn;
    $("sign-in").hidden = !signingIn;
    $("switch-text").textContent = signingIn ? "New here?" : "Already have an account?";
    $("switch-btn").textContent = signingIn ? "Create an account" : "Log in";
    document.title = `${signingIn ? "Log in" : "Create your account"} - EmptyInbox.me`;
    showError("");
  }

  let signingIn = params.has("signin");
  setMode(signingIn);
  $("switch-btn").addEventListener("click", () => {
    if (busy) return;
    signingIn = !signingIn;
    setMode(signingIn);
    (signingIn ? signInBtn : input).focus();
  });

  function showError(message) {
    $("error-message").textContent = signingIn ? "" : message;
    $("sign-in-error").textContent = signingIn ? message : "";
    input.setAttribute("aria-invalid", String(Boolean(message) && !signingIn));
  }

  async function run(button, waitingText, task) {
    if (busy) return;
    busy = true;
    const label = button.textContent;
    const setText = (text) => {
      button.innerHTML = `<span class="spinner"></span> ${text}`;
    };
    button.disabled = true;
    setText(waitingText);
    showError("");
    try {
      await task(setText);
    } catch (error) {
      console.error(error);
      showError(plainError(error));
    } finally {
      busy = false;
      button.disabled = false;
      button.textContent = label;
    }
  }

  function finish(result) {
    if (!result.success) throw new Error("That didn't work. Try again.");
    localStorage.setItem(LOCAL_STORAGE_KEYS.IS_LOGGED_IN, true);
    window.location.href = afterLogin();
  }

  if (!window.PublicKeyCredential) {
    showError("This browser doesn't support passkeys. Open this page in a current version of Chrome, Safari, Edge or Firefox.");
    createBtn.disabled = true;
    signInBtn.disabled = true;
    return;
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const username = input.value.trim();
    if (username.length < 3) {
      showError(username ? "Use at least 3 characters." : "Choose a username first.");
      input.focus();
      return;
    }
    run(createBtn, "Checking username…", async (setText) => {
      const { exists, has_passkey: hasPasskey } = await checkUsername(username);
      if (exists) {
        showError(
          hasPasskey
            ? "That username is taken. If it's yours, log in instead."
            : "That username is taken. Try another."
        );
        input.focus();
        return;
      }
      setText("Follow your device's prompt…");
      finish(await registerCredential(username));
    });
  });

  signInBtn.addEventListener("click", () =>
    run(signInBtn, "Follow your device's prompt…", async () => finish(await verifyAuthentication()))
  );

  input.addEventListener("input", () => showError(""));
}

// The service wraps browser errors as "Registration failed: …". Say the part
// that helps, once.
function plainError(error) {
  const text = String(error?.message || "").replace(/^(Registration|Authentication) failed: /, "");
  if (!text || /failed to fetch|networkerror|load failed/i.test(text)) {
    return "Couldn't reach the server. Check your connection and try again.";
  }
  return text;
}
