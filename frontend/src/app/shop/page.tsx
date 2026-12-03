import { Suspense } from "react";
import { ShopCatalog } from "@/components/shop/ShopCatalog";

/**
 * The shop shell is prerendered once and served from the CDN.
 *
 * This route used to read `searchParams` (in `generateMetadata`) and declare no
 * `revalidate`. Either one opts a route out of static rendering in Next.js 14,
 * so the build marked it `ƒ`: every navigation, every prefetch and every
 * crawler hit on `/shop` (or `/shop?category=…`) re-rendered it on the origin —
 * a billable CDN request each time, on the most-visited route.
 *
 * The shell never depends on the query string: `ShopCatalog` reads the filters
 * from the URL on the client, and the title is identical for every shelf. The
 * two SEO properties that DID depend on it are still applied per request, by
 * `middleware.ts` — one canonical address per shelf, and `noindex` on
 * free-text (`?q=`) searches — so crawlers see the same policy as before.
 */

export const revalidate = 300;

export default function ShopPage() {
  return (
    <div className="bg-[#F9FAFB] pb-16">
      <Suspense
        fallback={
          <p className="mx-auto max-w-6xl px-5 py-14 font-body text-[#6B7280] md:px-8">
            Loading catalog…
          </p>
        }
      >
        <ShopCatalog />
      </Suspense>
    </div>
  );
}
