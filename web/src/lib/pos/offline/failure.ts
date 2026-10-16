import {
  ApiError,
  MANAGER_APPROVAL_REQUIRED,
  SUBSCRIPTION_EXPIRED,
  TENANT_SUSPENDED,
} from "@/lib/apiCore";

/**
 * How a failed outbox replay is handled (docs/v2/types/offline.md, Flush step 4).
 *
 * - retryable: stays `pending` and is retried automatically with backoff
 *   (network, timeouts, throttling, server errors, non-JSON replies).
 * - not retryable: becomes `error` and waits for staff (Retry / Dismiss) —
 *   validation, permission / manager PIN, closed bill, idempotency conflict, not found.
 *
 * 401 / invalid token is handled by the flush itself (job back to pending, stop).
 */
export type ReplayFailure = {
  retryable: boolean;
  /** End this flush pass (the connection or server as a whole is unhealthy). */
  stopPass: boolean;
  status: number;
  code: string;
  /** Human reason, shown in the queue. */
  message: string;
  /** Next step for staff. */
  hint: string;
};

const AUTO = "Retries automatically.";

export const BACKOFF_BASE_MS = 10_000;
export const BACKOFF_MAX_MS = 5 * 60_000;

/** Delay before retry number `attempts` (1-based): 10 s, 20 s, 40 s … capped at 5 min. */
export function backoffMs(attempts: number): number {
  const n = Math.max(1, Math.floor(attempts));
  return Math.min(BACKOFF_MAX_MS, BACKOFF_BASE_MS * 2 ** (n - 1));
}

function ref(err: ApiError): string {
  return err.requestId ? ` (Ref: ${err.requestId})` : "";
}

export function describeFailure(err: unknown): ReplayFailure {
  if (!(err instanceof ApiError)) {
    return {
      retryable: true,
      stopPass: false,
      status: -1,
      code: "client_error",
      message: "Something went wrong while sending this change.",
      hint: AUTO,
    };
  }
  const { status, code } = err;
  const base = { status, code };

  if (status === 0 || code === "network_error") {
    return {
      ...base,
      retryable: true,
      stopPass: true,
      message: "Couldn't reach MeelMate.",
      hint: "Retries automatically when the connection is back.",
    };
  }
  if (status === 429) {
    return {
      ...base,
      retryable: true,
      stopPass: true,
      message: "MeelMate is busy right now (too many requests).",
      hint: "Retries automatically in a moment.",
    };
  }
  if (status === 408 || status === 425) {
    return {
      ...base,
      retryable: true,
      stopPass: false,
      message: "MeelMate took too long to answer.",
      hint: AUTO,
    };
  }
  if (status === 502 || status === 503 || status === 504) {
    return {
      ...base,
      retryable: true,
      stopPass: true,
      message: "MeelMate is temporarily unavailable.",
      hint: AUTO,
    };
  }
  if (status >= 500) {
    return {
      ...base,
      retryable: true,
      stopPass: false,
      message: `MeelMate had a problem saving this change${ref(err)}.`,
      hint: `${AUTO} If it keeps failing, tell your manager the reference.`,
    };
  }
  if (code === "bad_response" || status < 400) {
    // Non-JSON reply below 500: usually a Wi-Fi login page or a proxy.
    return {
      ...base,
      retryable: status < 400,
      stopPass: status < 400,
      message: "Got an unexpected reply instead of MeelMate (Wi-Fi login page or proxy?).",
      hint:
        status < 400
          ? `${AUTO} Check the Wi-Fi if it keeps happening.`
          : "Check the Wi-Fi, then Retry — or Dismiss if it's no longer needed.",
    };
  }

  // Not retryable: staff must decide.
  const fatal = { ...base, retryable: false, stopPass: false };
  if (status === 403 && code === MANAGER_APPROVAL_REQUIRED) {
    return {
      ...fatal,
      message: "Needs a manager PIN.",
      hint:
        "Queued changes can't carry a manager approval. Dismiss this item, then redo the change on the ticket with a manager.",
    };
  }
  if (status === 403 && (code === TENANT_SUSPENDED || code === SUBSCRIPTION_EXPIRED)) {
    // Shop suspended / plan ended: not this user's fault, and the change is still valid.
    return {
      ...fatal,
      message: err.message,
      hint: "Don't dismiss this item. Tap Retry after MeelMate re-activates the shop.",
    };
  }
  if (status === 403) {
    return {
      ...fatal,
      message: "Your login isn't allowed to do this.",
      hint: "Ask a manager to do it from their login, then dismiss this item.",
    };
  }
  if (status === 409 && code === "invoice_closed") {
    return {
      ...fatal,
      message: "This bill is already closed.",
      hint: "A closed bill can't change. Dismiss this item; use Bills → Refund if a correction is needed.",
    };
  }
  if (status === 409 && code === "invoice_void") {
    return {
      ...fatal,
      message: "This bill was discarded.",
      hint: "Dismiss this item and redo it on the current bill.",
    };
  }
  if (status === 409 && code === "idempotency_conflict") {
    return {
      ...fatal,
      message: "MeelMate already saved a different change under this ID.",
      hint: "Open the ticket and check it. If the change is already there, dismiss this item.",
    };
  }
  if (status === 404) {
    return {
      ...fatal,
      message: "The order or bill was not found on MeelMate.",
      hint: "It may have been cancelled or discarded on another device. Check the ticket, then dismiss this item.",
    };
  }
  if (status === 409) {
    return {
      ...fatal,
      message: err.message,
      hint: "Open the ticket and check its current state, then Retry or Dismiss.",
    };
  }
  return {
    ...fatal,
    message: `Rejected: ${err.message}`,
    hint: "Fix it on the ticket (or ask a manager), then Retry — or Dismiss if it's no longer needed.",
  };
}
