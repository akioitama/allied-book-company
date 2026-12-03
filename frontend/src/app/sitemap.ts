import type { MetadataRoute } from "next";
import { listBooks } from "@/lib/books/supabase-books";

const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL?.trim().replace(/\/$/, "") ||
  "https://www.alliedbook.com";

/** Titles listed per sitemap chunk (one request per 48 book pages, max 500). */
const PAGE_SIZE = 48;
const MAX_BOOK_PAGES = 20;

export const revalidate = 60 * 60 * 24;

/**
 * Drop anything from a book's change stamp that moves on its own.
 *
 * The sitemap is rebuilt about once a day. Stamping `lastModified: new Date()`
 * told Google every one of its ~960 URLs had changed on every rebuild, so it
 * re-crawled URLs that had not changed at all — each crawl is a CDN request.
 * Using the book's own `created_at` (or publish year) keeps the stamp stable
 * until the catalogue record itself changes, which is what a change signal is
 * supposed to mean.
 */
function bookLastModified(row: {
  created_at?: string | null;
  publish_year?: number | null;
}): Date {
  const created = row.created_at ? new Date(row.created_at) : null;
  if (created && !Number.isNaN(created.getTime())) return created;
  if (row.publish_year) return new Date(`${row.publish_year}-01-01T00:00:00Z`);
  return new Date(0);
}

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  // Static pages: only the copy changes, not on a schedule — so a fixed
  // timestamp is more honest than "now" and does not invite re-crawls.
  const staticRoutes: MetadataRoute.Sitemap = [
    { url: `${SITE_URL}/`, changeFrequency: "weekly", priority: 1 },
    { url: `${SITE_URL}/shop`, changeFrequency: "daily", priority: 0.9 },
    { url: `${SITE_URL}/about`, changeFrequency: "monthly", priority: 0.5 },
    { url: `${SITE_URL}/contact`, changeFrequency: "monthly", priority: 0.5 },
  ];

  // Book pages are prerendered with `revalidate = 300`, so listing them tells
  // crawlers the canonical URL for each title instead of letting them walk
  // filtered shop URLs (which is what produced most of the crawl traffic).
  const books: MetadataRoute.Sitemap = [];
  try {
    for (let page = 1; page <= MAX_BOOK_PAGES; page += 1) {
      const { books: rows, total } = await listBooks({
        page,
        pageSize: PAGE_SIZE,
        orderBy: "created_at",
        ascending: false,
        withCount: page === 1,
      });
      for (const book of rows) {
        if (!book.slug) continue;
        books.push({
          url: `${SITE_URL}/shop/${book.slug}`,
          lastModified: bookLastModified(book),
          changeFrequency: "weekly",
          priority: 0.7,
        });
      }
      if (rows.length < PAGE_SIZE) break;
      if (page === 1 && Number.isFinite(total) && total <= PAGE_SIZE) break;
    }
  } catch {
    // Sitemap must still render (static routes) if the catalog read fails.
  }

  return [...staticRoutes, ...books];
}
