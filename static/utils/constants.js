// Site-wide constants
export const ROUTES = {
  HOME: "/",
  ABOUT: "/about.html",
  LOGIN: "/login.html",
  INBOXES: "/inboxes.html",
  BUY: "/inboxes.html?buy=1",
  LOGIN_TO_BUY: "/login.html?next=buy",
  SETTINGS: "/settings.html",
  PRICING: "/pricing.html",
  MESSAGES: "/messages.html",
  API_DOCS: "/docs.html",
  BLOG: "/blog/",
  USE_CASES: "/use-cases/",
  COMPARE: "/compare/",
  PRIVACY: "/privacy.html",
  TERMS: "/terms.html",
};

export const TEXT = {
  SITE_NAME: "EmptyInbox.me",
  TAGLINE: "Disposable email infrastructure for AI agents and developers.",
};

export const NAV_LINKS = [
  { label: "Login", href: ROUTES.LOGIN },
  { label: "Messages", href: ROUTES.MESSAGES },
  { label: "Inboxes", href: ROUTES.INBOXES },
  { label: "Settings", href: ROUTES.SETTINGS },
  { label: "Pricing", href: ROUTES.PRICING },
  { label: "Docs", href: ROUTES.API_DOCS },
  { label: "Blog", href: ROUTES.BLOG },
];

export const FOOTER_LINKS = {
  product: [
    { label: "Pricing", href: ROUTES.PRICING },
    { label: "API Docs", href: ROUTES.API_DOCS },
    { label: "Use Cases", href: ROUTES.USE_CASES },
    { label: "Comparisons", href: ROUTES.COMPARE },
  ],
  company: [
    { label: "About", href: ROUTES.ABOUT },
    { label: "Blog", href: ROUTES.BLOG },
    { label: "GitHub", href: "https://github.com/blockonomics/emptyinbox-me", external: true },
  ],
  legal: [
    { label: "Privacy", href: ROUTES.PRIVACY },
    { label: "Terms", href: ROUTES.TERMS },
  ],
};

export const LOGO = {
  // Referenced via <svg><use> so the mark picks up --logo-ink / --logo-brand
  // from the page instead of its baked-in fallback colours.
  href: "/assets/logo.svg#logo",
  viewBox: "0 0 194 40",
  alt: "EmptyInbox.me",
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

// Mirrors KEEP_INBOX_CREDITS in api/constants.py.
export const KEEP_INBOX_CREDITS = 30;

export const USER_STARTING_QUOTA = 5;
