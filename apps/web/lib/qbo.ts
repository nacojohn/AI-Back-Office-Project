/** Browser side of "Connect QuickBooks" (docs/upload.md, batch 2b). */

/** Holds the OAuth state between /api/qbo/connect and Intuit's redirect to /api/qbo/callback. */
export const STATE_COOKIE = "bo_qbo_state";
export const STATE_COOKIE_PATH = "/api/qbo";
export const STATE_MAX_AGE = 600; // seconds to finish signing in at Intuit

/** Where the Admin lands afterwards: /admin?qbo=<result>. */
export type ConnectResult = "connected" | "setup-failed" | "denied" | "expired" | "failed" | "not-configured";

export const RESULT_MESSAGES: Record<ConnectResult, { ok: boolean; text: string }> = {
  connected: { ok: true, text: "QuickBooks is connected and its accounts are set up." },
  "setup-failed": {
    ok: false,
    text: "QuickBooks is connected, but its accounts could not be set up. The upload will try again and show why.",
  },
  denied: { ok: false, text: "QuickBooks was not connected: access was declined at Intuit." },
  expired: { ok: false, text: "The QuickBooks sign-in expired or came from another browser. Connect again." },
  failed: { ok: false, text: "QuickBooks could not be connected. Try again in a minute." },
  "not-configured": {
    ok: false,
    text: "QuickBooks keys are missing on the server (QBO_CLIENT_ID, QBO_CLIENT_SECRET, QBO_REDIRECT_URI, QBO_TOKEN_KEY).",
  },
};

export function isConnectResult(value: string | undefined): value is ConnectResult {
  return value !== undefined && Object.hasOwn(RESULT_MESSAGES, value);
}

export type QboStatus =
  | { connected: false; environment: string }
  | {
      connected: true;
      company_name: string;
      realm_id: string;
      environment: string;
      connected_at: string;
      connected_by: string | null;
      refresh_token_expires_at: string;
    };
