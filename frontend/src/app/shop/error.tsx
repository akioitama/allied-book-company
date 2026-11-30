"use client";

import { useEffect } from "react";
import Link from "next/link";

/**
 * Route-level error boundary for the shop section.
 *
 * Next.js renders this when a server component in `app/shop/**` throws — e.g. a
 * Supabase outage while loading a book. Without it, an unhandled error escaped
 * to the closest boundary, and a page that merely failed to load could end up
 * looking like a missing one.
 *
 * It deliberately shows NO technical detail: `error.message` and `digest` can
 * carry database text, so the customer sees a fixed, branded message. The raw
 * error is logged for the operator.
 */
export default function ShopError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    // Server-side detail never reaches the browser; this keeps a trace in the
    // console for whoever is debugging, without putting it on the page.
    console.error("shop route error:", error.message);
  }, [error]);

  return (
    <div className="mx-auto max-w-2xl px-5 py-20 text-center md:px-8">
      <p className="eyebrow mb-4">Something went wrong</p>
      <h1 className="font-display text-3xl leading-tight text-ink sm:text-4xl">
        We couldn&apos;t load this page
      </h1>
      <p className="mx-auto mt-5 max-w-md font-body text-base leading-relaxed text-ink-soft">
        This looks like a temporary problem on our side — the page itself still
        exists. Please try again in a moment.
      </p>

      <div className="mt-9 flex flex-wrap items-center justify-center gap-3">
        <button
          type="button"
          onClick={() => reset()}
          className="label-caps border border-oxblood bg-oxblood px-6 py-3 text-[0.7rem] text-parchment transition hover:bg-ink"
        >
          Try again
        </button>
        <Link
          href="/shop"
          className="label-caps border border-brass/50 px-6 py-3 text-[0.7rem] text-ink transition hover:border-oxblood hover:text-oxblood"
        >
          Back to the shop
        </Link>
      </div>

      <p className="mt-10 font-body text-sm text-ink-soft">
        Still stuck?{" "}
        <Link href="/contact" className="text-oxblood hover:underline">
          Contact us
        </Link>{" "}
        and we&apos;ll help you find the title.
      </p>
    </div>
  );
}
