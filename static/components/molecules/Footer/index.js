import { FOOTER_LINKS } from "../../../utils/constants.js?v=2";

/** One line for the signed-in screens. Every other page has its footer in HTML. */
export function createSlimFooter() {
  const footer = document.createElement("footer");
  footer.className = "site-footer site-footer--slim";
  footer.innerHTML = `
    <div class="footer-container">
      <div class="footer-bottom">
        <p class="footer-copyright">&copy; ${new Date().getFullYear()} EmptyInbox.me</p>
        <div class="footer-meta"></div>
      </div>
    </div>`;
  const meta = footer.querySelector(".footer-meta");
  FOOTER_LINKS.legal.forEach(({ label, href }) => {
    const a = document.createElement("a");
    a.href = href;
    a.className = "footer-meta-link";
    a.textContent = label;
    meta.appendChild(a);
  });
  return footer;
}
