import { copyToClipboard } from "../../../utils/clipboard.js?v=2";
import { highlightCode } from "../../molecules/CodeTabs/index.js?v=2";

/** Guides, comparisons and posts: give each code block a copy button. */
export function enhanceArticle() {
  highlightCode();
  document.querySelectorAll(".blog-body pre").forEach((pre) => {
    const wrap = document.createElement("div");
    wrap.className = "code-wrap";
    pre.replaceWith(wrap);
    wrap.appendChild(pre);
    // Long lines scroll, so a keyboard has to be able to reach them.
    pre.tabIndex = 0;

    const button = document.createElement("button");
    button.type = "button";
    button.className = "code-copy";
    button.innerHTML = "<span data-label>Copy</span>";
    button.setAttribute("aria-label", "Copy code");
    button.addEventListener("click", () => copyToClipboard(pre.textContent.trim(), button));
    wrap.appendChild(button);
  });
}
