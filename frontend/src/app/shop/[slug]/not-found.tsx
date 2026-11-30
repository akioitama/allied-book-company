import Link from "next/link";

/**
 * Shown when a book detail page calls `notFound()` — i.e. the slug genuinely
 * matches no book. This is a real "missing", so it stays a 404 with `noindex`.
 * A failed database request never lands here; that renders `../error.tsx`.
 */
export default function BookNotFound() {
  return (
    <div className="mx-auto max-w-2xl px-5 py-20 text-center md:px-8">
      <p className="eyebrow mb-4">Not found</p>
      <h1 className="font-display text-3xl leading-tight text-ink sm:text-4xl">
        We couldn&apos;t find that book
      </h1>
      <p className="mx-auto mt-5 max-w-md font-body text-base leading-relaxed text-ink-soft">
        The title may have been moved or is no longer stocked. Try searching the
        catalogue, or browse the shelves.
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
