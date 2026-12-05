import { createClient } from "@supabase/supabase-js";

/**
 * Allocate a guaranteed-unique order number for the store inbox.
 *
 * The number must be unique: two orders sharing `ABC-0007` is worse than no
 * number at all. A counter held in this process cannot guarantee that (a cold
 * start restarts at 1, and two serverless instances count independently), so
 * the authoritative counter is a Postgres sequence reached through
 * `next_order_number()` — see supabase/migrations/014_order_number_sequence.sql.
 * `nextval()` is atomic across every connection, so two orders can never
 * receive the same number.
 *
 * If Supabase is unreachable the order still has to go out, so this falls back
 * to a random suffix. That keeps the email identifiable without ever reusing a
 * sequential number — a fallback number like `ABC-X7K2M9QP` cannot collide with
 * `ABC-0042`, and `parseSequentialOrderNumber` deliberately refuses to read it
 * as a counter.
 */

function adminClient() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  // Prefer the service role key; the anon key also works via the
  // SECURITY DEFINER function and its grant.
  const key =
    process.env.SUPABASE_SERVICE_ROLE_KEY?.trim() ||
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) return null;
  return createClient(url, key, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
}

export type OrderNumberResult = {
  /** The number to print on the email, e.g. `ABC-0042`. */
  orderNumber: string;
  /** `true` when the database sequence supplied it. */
  authoritative: boolean;
  /** Present when the sequence could not be reached (a fallback was used). */
  warning?: string;
};

/** Unambiguous random fallback — never parsed as a sequence number. */
function fallbackOrderNumber(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const bytes = new Uint8Array(6);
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
    code += alphabet[bytes[i] % alphabet.length];
  }
  return `ABC-${code}`;
}

/**
 * Result of `select next_order_number()`.
 *
 * PostgREST returns a scalar function's value as the raw body, so this may
 * arrive as a plain string or as `{ next_order_number: "ABC-0042" }`.
 */
function readNumberFromRpc(data: unknown): string | null {
  if (typeof data === "string") return data.trim() || null;
  if (data && typeof data === "object") {
    const value = (data as Record<string, unknown>).next_order_number;
    if (typeof value === "string") return value.trim() || null;
  }
  return null;
}

export async function allocateUniqueOrderNumber(): Promise<OrderNumberResult> {
  const supabase = adminClient();
  if (!supabase) {
    return {
      orderNumber: fallbackOrderNumber(),
      authoritative: false,
      warning:
        "Supabase is not configured, so the order number was generated locally and is not from the shared sequence.",
    };
  }

  const { data, error } = await supabase.rpc("next_order_number");

  if (error) {
    // PGRST202 = function not found (migration 014 not applied yet).
    const missing =
      error.code === "PGRST202" || /next_order_number/i.test(error.message);
    return {
      orderNumber: fallbackOrderNumber(),
      authoritative: false,
      warning: missing
        ? "order-number sequence missing (run supabase/migrations/014_order_number_sequence.sql) — a local fallback number was used."
        : `order-number sequence unavailable (${error.message}) — a local fallback number was used.`,
    };
  }

  const orderNumber = readNumberFromRpc(data);
  if (!orderNumber) {
    return {
      orderNumber: fallbackOrderNumber(),
      authoritative: false,
      warning:
        "order-number sequence returned nothing — a local fallback number was used.",
    };
  }

  return { orderNumber, authoritative: true };
}
