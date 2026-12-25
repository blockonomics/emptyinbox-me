import { LOGO } from "../../../utils/constants.js?v=2";

const SVG_NS = "http://www.w3.org/2000/svg";

// Inline <svg><use> reference to brand.svg, so the wordmark inherits
// --brand-ink from the page.
export function createBrandLogo(className) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", LOGO.viewBox);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", LOGO.alt);
  svg.setAttribute("class", className);

  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", LOGO.href);
  svg.appendChild(use);
  return svg;
}
