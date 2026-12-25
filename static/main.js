import { mountNavbar } from "./components/molecules/Navbar/index.js";
import { createSlimFooter } from "./components/molecules/Footer/index.js";
import { renderHomePage } from "./components/pages/HomePage/index.js";
import { renderAboutPage } from "./components/pages/About/index.js";
import { renderLoginPage } from "./components/pages/Login/index.js";
import { renderInboxesPage } from "./components/pages/Inboxes/index.js";
import { renderSettingsPage } from "./components/pages/Settings/index.js";
import { renderApiDocsPage } from "./components/pages/ApiDocs/index.js";
import { renderPricingPage } from "./components/pages/Pricing/index.js";
import { enhanceArticle } from "./components/pages/Article/index.js";
import { ROUTES } from "./utils/constants.js";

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
