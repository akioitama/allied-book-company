/**
 * SEO policy for `/shop` query strings — restored per request.
 *
 * `/shop` is a prerendered route (`src/app/shop/page.tsx`), so one cached HTML
 * response serves `/shop`, `/shop?category=…` and `/shop?q=…`. Two rules still
 * have to hold, exactly as they did when this route rendered per request:
 *
 * 1. **Free-text searches must not be indexed.** A `?q=` URL is unique per
 *    visitor; if Google indexed them it would discover and re-crawl thousands.
 *    (The prerendered head says `index,follow`, so an extra
 *    `<meta name="robots" content="noindex, follow">` is ADDED to the body —
 *    Next.js metadata updates appended after a client-side navigation, and every
 *    crawler (Google, Bing) honours in-body `<meta name="robots">`. This is the
 *    same mechanism Next itself uses for streaming 404s, see
 *    `dist/client/components/not-found-boundary.js`.)
 *
 * 2. **One canonical address per shelf**, so `?category=…`, `?author=…` and
 *    `?brand=…` keep pointing at a single URL.
 *
 * The rules live in `shop-seo.ts` (pure, unit-tested) and are only APPLIED
 * here: a response with no query string is returned untouched, so the cached
 * `/shop` document is never modified and the CDN can share it with everyone.
 * Matching is exact (`/shop`) — not a prefix — so a dynamic book route such as
 * `/shop/atomic-habits` never receives these headers.
 */

import { NextResponse, type NextRequest } from "next/server";
import { SHOP_PATH, shopSearchPolicy } from "@/lib/seo/shop-seo";

export function middleware(request: NextRequest) {
  const { nextUrl } = request;
  if (nextUrl.pathname !== SHOP_PATH) return NextResponse.next();

  const policy = shopSearchPolicy(nextUrl.search);
  if (!policy) return NextResponse.next();

  const response = NextResponse.next();
  if (policy.canonicalQuery) {
    // An ABSOLUTE canonical is required for the Link header: a relative value
    // is resolved against the request path, so on `/shop/x` the browser would
    // report `/shop/shop?…`.
    response.headers.set(
      "Link",
      `<${nextUrl.origin}${SHOP_PATH}?${policy.canonicalQuery}>; rel="canonical"`
    );
  }
  if (policy.addNoindexMeta) {
    // Append (do not replace) so nothing Next wrote to the head is lost.
    response.headers.set("x-middleware-append", policy.appendHtml);
  }
  return response;
}

export const config = {
  /**
   * `/shop`, any trailing slash, and the book routes below it. The matcher
   * cannot express "has a query string" (Next.js parses matchers with
   * path-to-regexp, where `?` is not a valid token), so the query check is done
   * in code — `shopSearchPolicy()` returns `null` for `/shop` itself and the
   * pathname guard rejects `/shop/<slug>`, so both are passed through untouched.
   */
  matcher: ["/shop", "/shop/:path*"],
};
