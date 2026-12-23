export declare const BASE_URL: string;
export declare const VERSION: string;
export declare const CLIENT_ID: string;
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
export declare class QuotaExhaustedError extends Error {
    readonly detail: Record<string, unknown>;
    constructor(detail: Record<string, unknown>);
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
export declare function registerAgent(username?: string): Promise<RegisterResult>;
export declare class EmptyInboxClient {
    private headers;
    /**
     * A client may start without a key. Registration happens on the first tool
     * call that needs one, not at boot, so a host that only starts the server
     * to read its tool list never creates an account.
     */
    constructor(apiKey: string | null);
    setKey(apiKey: string): void;
    createInbox(): Promise<CreatedInbox>;
    /** Make an inbox permanent. Costs credits; a no-op on one already permanent. */
    keepInbox(address: string): Promise<KeepResult>;
    listInboxes(): Promise<Inbox[]>;
    listMessages(options?: ListMessagesOptions): Promise<Message[]>;
    getMessage(msgid: string): Promise<Message>;
    /** The whole message flattened to text, ready to paste into a prompt. */
    getMessageText(msgid: string): Promise<string>;
    getBundles(): Promise<{
        currency: string;
        credits_per_usd?: number;
        default: string;
        bundles: Bundle[];
    }>;
    createQuote(bundle?: string, usd?: number): Promise<Quote>;
    getPaymentStatus(address: string): Promise<PaymentState>;
    /**
     * File a report. Works with or without a key: the callers with the most to
     * report include those whose registration or key is the problem.
     */
    sendFeedback(report: FeedbackReport): Promise<{
        id: string;
        status: string;
        message: string;
    }>;
    getQuota(): Promise<{
        inbox_quota: number;
        username: string;
    }>;
}
