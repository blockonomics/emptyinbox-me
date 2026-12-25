import { createElement } from "../../../utils/domHelpers.js?v=2";
import { createApiKeyDisplay } from "../../molecules/ApiKeyDisplay/index.js?v=2";
import { highlightCode, setupCodeCopy } from "../../molecules/CodeTabs/index.js?v=2";
import { renderLogoutButton } from "../../atoms/LogoutButton/index.js?v=2";
import { ROUTES } from "../../../utils/constants.js?v=2";

function block(title, html) {
  const section = createElement("section", "settings-block");
  section.innerHTML = `<h2>${title}</h2>${html}`;
  return section;
}

export function renderSettingsCards() {
  const page = createElement("div", "settings-page container");
  page.innerHTML = "<h1>Settings</h1>";

  const key = createApiKeyDisplay();
  const keyBlock = block(
    "API key",
    `<p>Put it in your CI secrets as <code>EMPTYINBOX_API_KEY</code>. Anyone who has it can read your mail and use your inboxes.</p>
     <details>
       <summary>Try it from a terminal</summary>
       <div class="code">
         <pre tabindex="0"><code>curl -X POST https://emptyinbox.me/api/inbox \\
  -H "Authorization: Bearer $EMPTYINBOX_API_KEY"</code></pre>
         <button type="button" class="code-copy" data-copy-code><span data-label>Copy</span></button>
       </div>
     </details>`
  );
  keyBlock.querySelector("details").before(key.el);
  highlightCode(keyBlock);
  setupCodeCopy(keyBlock);

  const account = block(
    "Account",
    `<div class="account-row"><span>Logged in as <span id="username-display" class="account-username">…</span></span></div>`
  );
  account.querySelector(".account-row").appendChild(renderLogoutButton());

  page.append(
    keyBlock,
    block(
      "Inboxes",
      `<div class="balance">
         <span><span id="quota-remaining-display" class="balance-number">–</span> <span id="quota-suffix" class="balance-text">left to create</span></span>
         <a href="${ROUTES.BUY}" class="btn btn-secondary">Buy 100 for $5</a>
       </div>
       <div class="quota-bar" aria-hidden="true"><div class="quota-fill" id="quota-fill" style="width: 0%"></div></div>`
    ),
    block("Purchases", `<div id="billing-transactions"><p class="billing-empty">Loading…</p></div>`),
    account
  );

  return { el: page, setKey: key.setKey };
}
