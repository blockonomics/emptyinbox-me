// Every module URL carries the same ?v=. Browsers may reuse JS for an hour, and
// a new file importing an old cached one fails to load, so bump them together.
import { mountNavbar } from "./components/molecules/Navbar/index.js?v=2";
import { createSlimFooter } from "./components/molecules/Footer/index.js?v=2";
import { renderHomePage } from "./components/pages/HomePage/index.js?v=2";
import { renderAboutPage } from "./components/pages/About/index.js?v=2";
import { renderLoginPage } from "./components/pages/Login/index.js?v=2";
import { renderInboxesPage } from "./components/pages/Inboxes/index.js?v=2";
import { renderSettingsPage } from "./components/pages/Settings/index.js?v=2";
import { renderApiDocsPage } from "./components/pages/ApiDocs/index.js?v=2";
import { renderPricingPage } from "./components/pages/Pricing/index.js?v=2";
import { enhanceArticle } from "./components/pages/Article/index.js?v=2";
import { ROUTES } from "./utils/constants.js?v=2";

// Directories of hand-written static pages.
const ARTICLE_DIRS = [ROUTES.BLOG, ROUTES.USE_CASES, ROUTES.COMPARE];

const PAGES = {
  [ROUTES.HOME]: renderHomePage,
  "/index.html": renderHomePage,
  [ROUTES.ABOUT]: renderAboutPage,
  [ROUTES.LOGIN]: renderLoginPage,
  [ROUTES.API_DOCS]: renderApiDocsPage,
  [ROUTES.INBOXES]: renderInboxesPage,
  [ROUTES.SETTINGS]: renderSettingsPage,
  [ROUTES.PRICING]: renderPricingPage,
};

document.addEventListener("DOMContentLoaded", () => {
  mountNavbar();

  const path = location.pathname;
  if (PAGES[path]) PAGES[path]();
  else if (ARTICLE_DIRS.some((dir) => path.startsWith(dir))) enhanceArticle();

  // The signed-in screens have no footer in their HTML.
  if (!document.querySelector(".site-footer")) {
    document.body.appendChild(createSlimFooter());
  }
});
