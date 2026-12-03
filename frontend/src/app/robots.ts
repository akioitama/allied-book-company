import type { MetadataRoute } from "next";

const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL?.trim().replace(/\/$/, "") ||
  "https://www.alliedbook.com";

/**
 * Crawlers are welcome on the pages that matter, but not on parameterized
 * search/filter permutations. Each crawled URL is a billable CDN request, and
 * `?q=` pages are user-specific, so they are excluded here (and marked
 * noindex on the page itself). The sitemap then tells crawlers exactly which
 * canonical URLs to fetch, instead of letting them discover what they like.
 */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        // `/shop?*q=` — free-text searches are per-visitor URLs.
        // `/admin` — the cover-import dashboard. It already sends `noindex`,
        //   but it was never disallowed here, so crawlers still fetched it,
        //   its client bundle and its RSC payload for nothing.
        // `/shop/` (trailing slash) — the canonical form is `/shop`; a crawler
        //   that guesses the slash form used to spend a request on it.
        disallow: [
          "/shop?*q=",
          "/admin",
          "/admin/",
          "/cart",
          "/checkout",
          "/api/",
          "/shop/",
        ],
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
