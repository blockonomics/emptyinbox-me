import { fetchUserData } from "../../../services/apiService.js?v=2";
import { ROUTES } from "../../../utils/constants.js?v=2";
import { clearAllAuthData, getIsLoggedIn } from "../../../utils/storage.js?v=2";
import { renderLogoutButton } from "../../atoms/LogoutButton/index.js?v=2";
import { createBrandLogo } from "../../atoms/BrandLogo/index.js?v=2";

const LINKS = [
  { label: "Docs", href: ROUTES.API_DOCS },
  { label: "Guides", href: ROUTES.USE_CASES },
  { label: "Pricing", href: ROUTES.PRICING },
  { label: "Blog", href: ROUTES.BLOG },
];

/**
 * Pages ship the signed-out navbar as HTML, so it works before this runs and
 * nothing moves when it does. A signed-in visitor gets the links swapped from
 * the local flag at once; the server is asked afterwards.
 */
export function mountNavbar() {
  let navbar = document.querySelector(".site-navbar");
  if (!navbar) {
    navbar = document.createElement("header");
    navbar.className = "site-navbar";
    navbar.appendChild(buildContainer());
    document.body.prepend(navbar);
  }

  const nav = navbar.querySelector(".site-nav");
  const toggle = navbar.querySelector(".nav-toggle");

  renderLinks(nav, Boolean(getIsLoggedIn()));
  setupToggle(navbar, nav, toggle);

  if (getIsLoggedIn()) {
    sessionEnded().then((ended) => {
      if (!ended) return;
      clearAllAuthData();
      renderLinks(nav, false);
    });
  }
  return navbar;
}

function buildContainer() {
  const container = document.createElement("div");
  container.className = "navbar-container";

  const logo = document.createElement("a");
  logo.href = ROUTES.HOME;
  logo.className = "logo-link";
  logo.appendChild(createBrandLogo("site-logo"));

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "nav-toggle";
  toggle.textContent = "Menu";

  const nav = document.createElement("nav");
  nav.className = "site-nav";
  nav.id = "site-nav";
  nav.setAttribute("aria-label", "Main");

  container.append(logo, toggle, nav);
  return container;
}

function renderLinks(nav, signedIn) {
  const main = signedIn ? [{ label: "Inbox", href: ROUTES.INBOXES }, ...LINKS] : LINKS;
  const end = document.createElement("div");
  end.className = "nav-end";

  if (signedIn) {
    end.append(createLink({ label: "Settings", href: ROUTES.SETTINGS }), renderLogoutButton("btn btn-secondary btn-sm"));
  } else {
    const cta = createLink({ label: "Get API key", href: ROUTES.LOGIN });
    cta.className = "btn btn-primary btn-sm";
    end.append(createLink({ label: "Log in", href: ROUTES.SIGN_IN }), cta);
  }
  nav.replaceChildren(...main.map(createLink), end);
}

function createLink({ label, href }) {
  const link = document.createElement("a");
  link.href = href;
  link.className = "nav-link";
  link.textContent = label;
  if (isCurrent(href)) link.setAttribute("aria-current", "page");
  return link;
}

function isCurrent(href) {
  const path = window.location.pathname;
  if (href.includes("?")) return false;
  // Section links stay lit on the pages inside them.
  if (href.endsWith("/") && href !== ROUTES.HOME) return path.startsWith(href);
  return path === href || path === href.replace(/\.html$/, "");
}

function setupToggle(navbar, nav, toggle) {
  if (!toggle) return;
  toggle.setAttribute("aria-controls", nav.id);

  const setOpen = (open) => {
    nav.classList.toggle("nav-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "Close" : "Menu";
  };
  setOpen(false);

  toggle.addEventListener("click", () => setOpen(!nav.classList.contains("nav-open")));
  nav.addEventListener("click", (e) => e.target.closest("a") && setOpen(false));
  document.addEventListener("click", (e) => {
    if (!navbar.contains(e.target)) setOpen(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && nav.classList.contains("nav-open")) {
      setOpen(false);
      toggle.focus();
    }
  });
}

async function sessionEnded() {
  try {
    const user = await fetchUserData();
    return !user?.user_id;
  } catch (error) {
    // Only a 401 means the session is gone. A dropped connection or a server
    // error says nothing about it, so keep the user signed in.
    return error.status === 401;
  }
}
