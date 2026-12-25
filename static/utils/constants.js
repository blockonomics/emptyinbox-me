// Site-wide constants
export const ROUTES = {
  HOME: "/",
  ABOUT: "/about.html",
  LOGIN: "/login.html",
  SIGN_IN: "/login.html?signin=1",
  INBOXES: "/inboxes.html",
  BUY: "/inboxes.html?buy=1",
  LOGIN_TO_BUY: "/login.html?next=buy",
  SETTINGS: "/settings.html",
  PRICING: "/pricing.html",
  API_DOCS: "/docs.html",
  BLOG: "/blog/",
  USE_CASES: "/use-cases/",
  COMPARE: "/compare/",
  PRIVACY: "/privacy.html",
  TERMS: "/terms.html",
};

export const TEXT = {
  SITE_NAME: "EmptyInbox.me",
  TAGLINE: "Disposable email inboxes for automated tests.",
};

// The full footer lives in each page's HTML; only the slim one is built here.
export const FOOTER_LINKS = {
  legal: [
    { label: "Privacy", href: ROUTES.PRIVACY },
    { label: "Terms", href: ROUTES.TERMS },
  ],
};

export const LOGO = {
  // Referenced via <svg><use> so the wordmark picks up --brand-ink from the page.
  href: "/assets/brand.svg#logo",
  viewBox: "0 0 185 32",
  alt: "EmptyInbox home",
};

export const API_BASE_URL =
  window.location.hostname === "localhost" || window.location.hostname === ""
    ? "http://localhost:5000"
    : "https://emptyinbox.me";

export const TOAST_TYPES = {
  SUCCESS: "success",
  ERROR: "error",
  INFO: "info",
};

export const LOCAL_STORAGE_KEYS = {
  IS_LOGGED_IN: "isLoggedIn",
};

// Legacy rate for old USDT rows with no dollar value. Not the current price.
export const QUOTA_PER_USDT = 10;


export const USER_STARTING_QUOTA = 5;
