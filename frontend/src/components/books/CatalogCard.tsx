"use client";

import Link from "next/link";
import type { Book } from "@/types";
import { formatPrice } from "@/lib/utils";
import { resolveOurPrice } from "@/lib/books/pricing";
import { AddToCartButton } from "@/components/books/AddToCartButton";
import { BookCover, BookCoverBadge } from "@/components/books/BookCover";
import { coverSourcesForBook } from "@/lib/books/covers";
import { cn } from "@/lib/utils";

type Props = {
  book: Book;
  className?: string;
};

export function CatalogCard({ book, className }: Props) {
  const { cents: salePrice, discountPercent: discount } = resolveOurPrice(
    book.price_cents,
    book.discount_percent
  );
  const [primary, ...fallbacks] = coverSourcesForBook({
    cover_image_url: book.cover_image_url,
    isbn: book.isbn,
  });

  return (
    <article
      className={cn(
        // Width comes from `.book-card` (globals.css): exactly 5 per row on
        // desktop, fixed 186px + horizontal scroll below md.
        "book-card group flex shrink-0 flex-col",
        className
      )}
    >
      <Link
        href={`/shop/${book.slug}`}
        // No speculative prefetch. A grid/carousel link becomes "visible" as
        // soon as it is within 200px of the viewport, and every book card is a
        // distinct route, so automatic prefetching would fetch one cached RSC
        // payload per title — a billed CDN request each — for books the shopper
        // never opens. Navigation is unchanged; the payload is fetched when
        // the link is clicked.
        prefetch={false}
        // Width-driven cover frame. 31:40 (0.775) sits deliberately between the
        // catalogue median (0.700) and the old 3:4: ~10% shorter than 7:10 while
        // keeping more artwork visible than 3:4 did. `min-h` keeps narrow
        // viewports exactly as they were.
        className="relative block aspect-[31/40] min-h-[240px] overflow-visible"
      >
        <BookCover
          src={primary}
          fallbackSrcs={fallbacks}
          alt={`Cover of ${book.title}`}
          title={book.title}
          sizes="180px"
          imageClassName="transition duration-500 hover:scale-[1.03]"
          book3d
          tilt
          className="h-full w-full"
          overlay={
            discount > 0 ? (
              <BookCoverBadge>
                <span className="inline-block bg-oxblood px-2 py-1 font-label text-[0.58rem] uppercase tracking-[0.12em] text-white">
                  −{discount}%
                </span>
              </BookCoverBadge>
            ) : book.is_new ? (
              <BookCoverBadge>
                <span className="inline-block bg-forest px-2 py-1 font-label text-[0.58rem] uppercase tracking-[0.12em] text-white">
                  New
                </span>
              </BookCoverBadge>
            ) : null
          }
        />
      </Link>

      <h3 className="mt-3 line-clamp-2 min-h-[2.6em] font-display text-base leading-snug text-ink">
        <Link href={`/shop/${book.slug}`} prefetch={false} className="hover:text-oxblood">
          {book.title}
        </Link>
      </h3>
      <p className="mt-1 line-clamp-2 min-h-[2.6em] font-body text-sm leading-snug text-ink-soft">
        By: <span className="text-oxblood">{book.author}</span>
      </p>

      <div className="mt-2 flex flex-wrap items-baseline gap-2">
        {discount > 0 && (
          <span className="font-body text-sm text-oxblood line-through">
            {formatPrice(book.price_cents)}
          </span>
        )}
        <span className="font-display text-lg text-ink">{formatPrice(salePrice)}</span>
      </div>

      <div className="mt-3">
        <AddToCartButton book={book} compact className="w-full" />
      </div>
    </article>
  );
}
