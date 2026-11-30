import Link from "next/link";

/**
 * Site-wide 404 for any URL that matches no route at all.
 *
 * Kept separate from `app/shop/error.tsx` on purpose: this one means "the
 * address is wrong", that one means "we failed to load something that exists".
 */
export default function NotFound() {
  return (
    <div className="mx-auto max-w-2xl px-5 py-20 text-center md:px-8">
      <p className="eyebrow mb-4">Page not found</p>
      <h1 className="font-display text-3xl leading-tight text-ink sm:text-4xl">
        This page doesn&apos;t exist
      </h1>
      <p className="mx-auto mt-5 max-w-md font-body text-base leading-relaxed text-ink-soft">
        The address may be mistyped, or the page may have moved.
      </p>

      <div className="mt-9 flex flex-wrap items-center justify-center gap-3">
        <Link
          href="/shop"
          className="label-caps border border-oxblood bg-oxblood px-6 py-3 text-[0.7rem] text-parchment transition hover:bg-ink"
        >
          Browse the shop
        </Link>
        <Link
          href="/"
          className="label-caps border border-brass/50 px-6 py-3 text-[0.7rem] text-ink transition hover:border-oxblood hover:text-oxblood"
        >
          Back home
        </Link>
      </div>
    </div>
  );
}
