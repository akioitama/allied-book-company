/**
 * SEO policy for `/shop` query strings.
 *
 * Pure and dependency-free (unit-tested in `shop-seo.test.ts`) so the rule can
 * be applied by `middleware.ts` and asserted without a running Next.js server.
 *
 * Why this exists: `/shop` is prerendered for CDN caching (see
 * `src/app/shop/page.tsx`), so ONE document is shared by `/shop` and by every
 * parameterized variant. The policy that `generateMetadata` used to compute per
 * request is therefore computed here instead, from the query string alone.
 */

export const SHOP_PATH = "/shop";

/** Query keys that are kept (and made canonical) on a shop URL. */
const CANONICAL_KEYS = ["q", "category", "author", "brand"] as const;

/** Extra `<meta name="robots">` appended to the body (never to the shared head). */
export const SHOP_NOINDEX_META =
  '<meta name="robots" content="noindex, follow"/>';

export type ShopSearchPolicy = {
  /**
   * Raw query string to append to `/shop` for the canonical address, or `null`
   * when the URL carries no known key (`?utm_source=…`), in which case the
   * page's own canonical (`/shop`) is already correct.
   */
  canonicalQuery: string | null;
  /** True when the URL is a free-text search and must not be indexed. */
  addNoindexMeta: boolean;
  /** Markup appended to the response body when `addNoindexMeta` is true. */
  appendHtml: string;
};

/**
 * Derive the policy for a shop URL, or `null` when nothing has to change
 * (no query string at all — the plain `/shop` URL keeps the prerendered
 * canonical/robots from the root layout).
 *
 * A query string is rebuilt from the four known keys only, in a fixed order, so
 * `?brand=x&category=y` and `?category=y&brand=x` share one canonical address.
 * Unknown keys (tracking parameters) are dropped: a canonical is an absolute
 * address, so it never has to be resolved against the request URL.
 */
export function shopSearchPolicy(search: string): ShopSearchPolicy | null {
  const params = new URLSearchParams(search);
  if (Array.from(params.keys()).length === 0) return null;

  const canonical = new URLSearchParams();
  for (const key of CANONICAL_KEYS) {
    const value = params.get(key)?.trim();
    if (value) canonical.set(key, value);
  }
  const query = canonical.toString();
  const hasFreeText = Boolean(canonical.get("q"));

  return {
    canonicalQuery: query || null,
    addNoindexMeta: hasFreeText,
    appendHtml: hasFreeText ? SHOP_NOINDEX_META : "",
  };
}
