/**
 * Where customers send an upfront payment.
 *
 * Kept dependency-free and in one place so the checkout screen, the order
 * email and the success page can never drift apart.
 *
 * ── ADMIN: edit the account details here ────────────────────────────────────
 * The real numbers must NOT be guessed. Either set the matching
 * `NEXT_PUBLIC_PAY_*` environment variables (Vercel → Settings → Environment
 * Variables, no redeploy needed for a preview but a rebuild is required), or
 * replace the `value` strings below with the real details and redeploy.
 *
 * While a value still holds its `PLACEHOLDER_*` token the checkout shows it as
 * "To be confirmed", so a customer is never told to send money to a fake
 * account, and the store email lists every missing field for the team.
 */

/** A value the admin has not filled in yet. */
export const PLACEHOLDER_PREFIX = "PLACEHOLDER_";

/** Read an admin-provided value, keeping the placeholder when it is unset. */
function setting(envName: string, placeholder: string): string {
  const value =
    typeof process !== "undefined" && process.env
      ? process.env[envName]?.trim()
      : "";
  return value || placeholder;
}

/** True when a detail is still a placeholder and must not be shown as real. */
export function isPlaceholder(value?: string | null): boolean {
  return !value || value.trim().startsWith(PLACEHOLDER_PREFIX);
}

export type PaymentOptionId =
  | "jazzcash"
  | "easypaisa"
  | "hbl_bank_transfer";

/** Display label used in the order email. */
function bankLabel(bank?: string | null): string {
  return bank?.trim() || "Bank";
}

export type PaymentOption = {
  /** Internal id stored on the order (`payment_account`). */
  id: PaymentOptionId;
  /** Customer-facing name of the channel. */
  title: string;
  /** Short line under the title. */
  subtitle: string;
  /** Label/value rows exactly as they should be read out. */
  rows: { label: string; value: string; copyable?: boolean }[];
  /** Logo file in /public — omitted when no logo asset exists. */
  logo?: string;
};

/** Shown above the payment methods on the checkout screen. */
export const PAYMENT_INSTRUCTIONS =
  "Please pay using any one of the following payment methods and upload a screenshot of your payment receipt to confirm your order.";

/**
 * Logo files (in `frontend/public`). To use an official asset, drop the file
 * into `public/payments/` and change only the path here — any image format
 * works (`*.png`, `*.jpg`, `*.webp`, `*.svg`). A missing file falls back to
 * initials, so a typo can never break the checkout.
 *
 * `LOGO_VERSION` is appended as `?v=` to bust browser caches: these files sit
 * at stable paths, and browsers (plus the CDN) may hold an old copy for a long
 * time even after the file is replaced. Bump this number whenever a logo image
 * changes and every visitor picks up the new artwork on their next visit.
 */
const LOGO_VERSION = "3";

const logo = (file: string) => `/payments/${file}?v=${LOGO_VERSION}`;

export const PAYMENT_LOGOS = {
  jazzcash: logo("jazzcash.svg"),
  easypaisa: logo("easypaisa.svg"),
  bank: logo("habib-metro.svg"),
} as const;

export const PAYMENT_OPTIONS: PaymentOption[] = [
  {
    id: "jazzcash",
    title: "JazzCash",
    subtitle: "Send the amount to this JazzCash account",
    logo: PAYMENT_LOGOS.jazzcash,
    rows: [
      {
        label: "Account Title",
        value: setting("NEXT_PUBLIC_PAY_JAZZCASH_TITLE", "Nasrullah"),
      },
      {
        label: "Account No.",
        value: setting("NEXT_PUBLIC_PAY_JAZZCASH_NUMBER", "03028414014"),
        copyable: true,
      },
    ],
  },
  {
    id: "easypaisa",
    title: "Easypaisa",
    subtitle: "Send the amount to this Easypaisa account",
    logo: PAYMENT_LOGOS.easypaisa,
    rows: [
      {
        label: "Account Title",
        value: setting("NEXT_PUBLIC_PAY_EASYPAISA_TITLE", "Nasrullah"),
      },
      {
        label: "Account No.",
        value: setting("NEXT_PUBLIC_PAY_EASYPAISA_NUMBER", "03028414014"),
        copyable: true,
      },
    ],
  },
  {
    // The account is at Habib Metropolitan Bank — the title and subtitle are
    // derived from the configured bank so they can never name a different bank.
    id: "hbl_bank_transfer",
    title: `${bankLabel(
      setting("NEXT_PUBLIC_PAY_BANK", "Habib Metropolitan Bank")
    )} Bank Transfer`,
    subtitle: `Transfer the amount to our ${setting(
      "NEXT_PUBLIC_PAY_BANK",
      "Habib Metropolitan Bank"
    )} account`,
    logo: PAYMENT_LOGOS.bank,
    rows: [
      {
        label: "Bank",
        value: setting("NEXT_PUBLIC_PAY_BANK", "Habib Metropolitan Bank"),
      },
      {
        label: "Branch",
        value: setting(
          "NEXT_PUBLIC_PAY_BANK_BRANCH",
          "Shahrah-e-Quaid-e-Azam Branch, Lahore"
        ),
      },
      {
        label: "Branch Code",
        value: setting("NEXT_PUBLIC_PAY_BANK_BRANCH_CODE", "0284"),
        copyable: true,
      },
      {
        label: "Account Title",
        value: setting("NEXT_PUBLIC_PAY_BANK_TITLE", "ALLIED BOOK CO."),
      },
      {
        label: "Account No.",
        value: setting("NEXT_PUBLIC_PAY_BANK_NUMBER", "06714015 5471"),
        copyable: true,
      },
      {
        // 24 characters, verified against the ISO 13616 mod-97 checksum.
        label: "IBAN",
        value: setting("NEXT_PUBLIC_PAY_BANK_IBAN", "PK79MPBL0284067140155471"),
        copyable: true,
      },
    ],
  },
];

/** Label for an option id, used in the order email ("JazzCash"). */
export function paymentOptionLabel(id?: string | null): string {
  return PAYMENT_OPTIONS.find((o) => o.id === id)?.title ?? "";
}

/** Details still waiting to be filled in — surfaced to the store, not customers. */
export function pendingPaymentDetails(): string[] {
  const missing: string[] = [];
  for (const option of PAYMENT_OPTIONS) {
    for (const row of option.rows) {
      if (isPlaceholder(row.value)) missing.push(`${option.title} ${row.label}`);
    }
  }
  return missing;
}

/**
 * Upload rules for the payment screenshot. Mirrored in `POST /api/orders`,
 * which re-validates everything server-side.
 */
export const SCREENSHOT_MAX_BYTES = 4 * 1024 * 1024;
export const SCREENSHOT_MIME_TYPES = [
  "image/jpeg",
  "image/png",
  "image/webp",
  "image/heic",
  "image/heif",
  "image/gif",
] as const;

/** Human-readable list for error messages ("JPG, PNG, WebP, HEIC or GIF"). */
export const SCREENSHOT_TYPE_LABEL = "JPG, PNG, WebP, HEIC or GIF";

/** Order numbers look like `ABC-8F3K2QW1`. */
const ORDER_ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

/**
 * Short, unambiguous, copy-friendly order number. Avoids 0/O and 1/I so a
 * customer reading it over the phone cannot confuse the characters.
 */
export function createOrderNumber(now: Date = new Date()): string {
  const bytes = new Uint8Array(8);
  const cryptoApi =
    typeof globalThis !== "undefined" ? globalThis.crypto : undefined;
  if (cryptoApi?.getRandomValues) {
    cryptoApi.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  let code = "";
  for (let i = 0; i < bytes.length; i += 1) {
    code += ORDER_ID_ALPHABET[bytes[i] % ORDER_ID_ALPHABET.length];
  }
  const year = String(now.getFullYear()).slice(-2);
  return `ABC-${year}${code}`;
}

/** Width of the running counter: `ABC-0001`, `ABC-0042`, … `ABC-9999`. */
const SEQUENTIAL_ORDER_DIGITS = 4;

/**
 * Sequential, readable order number — `ABC-0001`, `ABC-0002`, …
 *
 * Unlike `createOrderNumber` (random, so two orders can never collide and no
 * counter is needed), this gives the inbox a number that is easy to read, sort
 * and say over the phone. The caller owns the counter; this only formats it:
 *
 *     formatSequentialOrderNumber(1)    // "ABC-0001"
 *     formatSequentialOrderNumber(42)   // "ABC-0042"
 *
 * Past `SEQUENTIAL_ORDER_DIGITS` the number simply grows (`ABC-12345`) instead
 * of wrapping, so an order number is never reused.
 */
export function formatSequentialOrderNumber(sequence: number): string {
  const safe = Number.isFinite(sequence) ? Math.floor(sequence) : 0;
  const n = safe > 0 ? safe : 1;
  return `ABC-${String(n).padStart(SEQUENTIAL_ORDER_DIGITS, "0")}`;
}

/**
 * Reads the counter encoded in a sequential order number, or `null` when the
 * string is not one. Used to tell a real sequence number (`ABC-0042`) apart
 * from a random fallback (`ABC-X7K2M9`), so a fallback is never treated as the
 * authoritative counter.
 */
export function parseSequentialOrderNumber(
  orderNumber: string | null | undefined
): number | null {
  const match = /^ABC-(\d{1,9})$/.exec((orderNumber ?? "").trim());
  if (!match) return null;
  const value = Number.parseInt(match[1], 10);
  return Number.isFinite(value) && value > 0 ? value : null;
}
