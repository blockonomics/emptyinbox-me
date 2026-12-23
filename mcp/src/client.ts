import { createRequire } from "module";

export const BASE_URL = process.env.EMPTYINBOX_BASE_URL ?? "https://emptyinbox.me/api";

// One source for the version. It drifted before: package.json said 1.2.1
// while every request still announced 1.2.0, so the logs could not tell
// which build a signup came from.
export const VERSION: string = createRequire(import.meta.url)("../package.json").version;

// Sent on every request so the server can tell MCP traffic from hand-rolled
// REST clients. Without it, registrations are indistinguishable in the logs.
export const CLIENT_ID = `emptyinbox-mcp/${VERSION}`;

export interface MessageLink {
  url: string;
  text: string;
  unsubscribe?: boolean;
}

/** The parsed shape the API returns for every message. */
export interface Message {
  id: string;
  inbox: string;
  to: string[];
  subject: string;
  sender: string;
  from_name: string;
  from_email: string;
  timestamp: number;
  received_at: string | null;
  /** What the mail wants: verification | password_reset | login_link | general */
  type: string;
  /** Best one-time code found in the body, if any. */
  code: string | null;
  codes: string[];
  /** The one link worth opening for this message type, if any. */
  action_url: string | null;
  links: MessageLink[];
  preview: string;
  has_html: boolean;
  /** Body fields are omitted when a listing is fetched with include_body=false. */
  text?: string;
  text_body?: string;
  html_body?: string;
  headers?: Record<string, string>;
}

export interface ListMessagesOptions {
  inbox?: string;
  limit?: number;
  /** Unix seconds; only messages received after this are returned. */
  since?: number;
  includeBody?: boolean;
}

export interface Inbox {
  inbox: string;
  created_at: string;
  /** Null when permanent. After it passes the inbox stops receiving mail. */
  expires_at: string | null;
  permanent: boolean;
  expired: boolean;
}

export interface CreatedInbox extends Inbox {
  keep_cost_credits: number;
  keep_url: string;
  note: string;
}

export interface KeepResult extends Inbox {
  charged_credits: number;
  inbox_quota?: number;
  message: string;
}

export interface Bundle {
  id: string;
  quota: number;
  usd: number;
}

export interface Quote {
  address: string;
  bundle: string;
  quota: number;
  usd: number;
  amount_satoshis: number;
  amount_btc: string;
  bip21: string;
  /** Page with a QR code and live status, for the human holding the wallet. */
  pay_url?: string;
  expires_at: string;
  status_url: string;
}

export interface PaymentState {
  address: string;
  status: number;
  expected_satoshis: number;
  received_satoshis: number;
  quota: number;
  quota_credited: boolean;
  settled: boolean;
  revoked: boolean;
  txid: string | null;
  expires_at: string;
}

export interface FeedbackReport {
  message: string;
  category?: "bug" | "payment" | "docs" | "feature_request" | "other";
  tool?: string;
  error?: string;
  context?: Record<string, unknown>;
  contact?: string;
}

/** Thrown when the account is out of inbox quota and must pay to continue. */
export class QuotaExhaustedError extends Error {
  constructor(public readonly detail: Record<string, unknown>) {
    super("Inbox quota exhausted. Use buy_quota to purchase more with Bitcoin.");
    this.name = "QuotaExhaustedError";
  }
}

export interface RegisterResult {
  api_key: string;
  username: string;
  inbox_quota: number;
  /** Present when the account was created with no free credits. */
  message?: string;
  bundles_url?: string;
}

/**
 * Create an account and return its key.
 *
 * `username` is optional. Leaving it to the server removes the only way this
 * call can fail for a reason the caller could not have predicted: a name
 * collision on a value nothing downstream ever reads.
 *
 * An account with `inbox_quota: 0` is a success, not a failure. The key works;
 * the first inbox costs money. Callers must not treat it as a broken signup.
 */
export async function registerAgent(username?: string): Promise<RegisterResult> {
  const res = await fetch(`${BASE_URL}/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Client": CLIENT_ID },
    body: JSON.stringify(username ? { username } : {}),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Registration failed: ${res.status} ${text}`);
  }
  return res.json();
}

export class EmptyInboxClient {
  private headers: Record<string, string>;

  /**
   * A client may start without a key. Registration happens on the first tool
   * call that needs one, not at boot, so a host that only starts the server
   * to read its tool list never creates an account.
   */
  constructor(apiKey: string | null) {
    this.headers = {
      "Content-Type": "application/json",
      "X-Client": CLIENT_ID,
    };
    if (apiKey) this.setKey(apiKey);
  }

  setKey(apiKey: string): void {
    this.headers["Authorization"] = `Bearer ${apiKey}`;
  }

  async createInbox(): Promise<CreatedInbox> {
    const res = await fetch(`${BASE_URL}/inbox?format=json`, {
      method: "POST",
      headers: this.headers,
    });
    if (res.status === 402) throw new QuotaExhaustedError(await res.json());
    if (!res.ok) throw new Error(`createInbox failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  /** Make an inbox permanent. Costs credits; a no-op on one already permanent. */
  async keepInbox(address: string): Promise<KeepResult> {
    const res = await fetch(`${BASE_URL}/inbox/${encodeURIComponent(address)}/keep`, {
      method: "POST",
      headers: this.headers,
    });
    if (res.status === 402) throw new QuotaExhaustedError(await res.json());
    if (!res.ok) throw new Error(`keepInbox failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  async listInboxes(): Promise<Inbox[]> {
    const res = await fetch(`${BASE_URL}/inboxes`, { headers: this.headers });
    if (!res.ok) throw new Error(`listInboxes failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  async listMessages(options: ListMessagesOptions = {}): Promise<Message[]> {
    // Filtering server-side keeps a poll from dragging down every message on
    // the account just to notice one new arrival.
    const params = new URLSearchParams();
    if (options.inbox) params.set("inbox", options.inbox);
    if (options.limit !== undefined) params.set("limit", String(options.limit));
    if (options.since !== undefined) params.set("since", String(options.since));
    if (options.includeBody === false) params.set("include_body", "false");
    const query = params.toString();
    const res = await fetch(`${BASE_URL}/messages${query ? `?${query}` : ""}`, {
      headers: this.headers,
    });
    if (!res.ok) throw new Error(`listMessages failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  async getMessage(msgid: string): Promise<Message> {
    const res = await fetch(`${BASE_URL}/message/${msgid}`, { headers: this.headers });
    if (!res.ok) throw new Error(`getMessage failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  /** The whole message flattened to text, ready to paste into a prompt. */
  async getMessageText(msgid: string): Promise<string> {
    const res = await fetch(`${BASE_URL}/message/${msgid}?format=text`, { headers: this.headers });
    if (!res.ok) throw new Error(`getMessageText failed: ${res.status} ${await res.text()}`);
    return res.text();
  }

  async getBundles(): Promise<{ currency: string; credits_per_usd?: number; default: string; bundles: Bundle[] }> {
    const res = await fetch(`${BASE_URL}/payments/bundles`, { headers: this.headers });
    if (!res.ok) throw new Error(`getBundles failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  async createQuote(bundle?: string, usd?: number): Promise<Quote> {
    // usd wins when both are given: a caller that names an amount means it.
    const body = usd !== undefined ? { usd } : bundle ? { bundle } : {};
    const res = await fetch(`${BASE_URL}/payments/quote`, {
      method: "POST",
      headers: this.headers,
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`createQuote failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  async getPaymentStatus(address: string): Promise<PaymentState> {
    const res = await fetch(`${BASE_URL}/payments/status/${address}`, { headers: this.headers });
    if (!res.ok) throw new Error(`getPaymentStatus failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  /**
   * File a report. Works with or without a key: the callers with the most to
   * report include those whose registration or key is the problem.
   */
  async sendFeedback(report: FeedbackReport): Promise<{ id: string; status: string; message: string }> {
    const res = await fetch(`${BASE_URL}/feedback`, {
      method: "POST",
      headers: this.headers,
      body: JSON.stringify(report),
    });
    if (!res.ok) throw new Error(`sendFeedback failed: ${res.status} ${await res.text()}`);
    return res.json();
  }

  async getQuota(): Promise<{ inbox_quota: number; username: string }> {
    const res = await fetch(`${BASE_URL}/auth/me`, { headers: this.headers });
    if (!res.ok) throw new Error(`getQuota failed: ${res.status} ${await res.text()}`);
    return res.json();
  }
}
