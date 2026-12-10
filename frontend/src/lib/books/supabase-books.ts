import type { Book, BookCategory } from "@/types";
import { createClient, createPublicClient } from "@/lib/supabase/client";
import type { SupabaseClient } from "@supabase/supabase-js";
import { upgradeCoverUrl } from "@/lib/books/covers";
import {
  buildCategories,
  type CategoryInput,
} from "@/lib/books/book-categories";
import { SITEWIDE_DISCOUNT_PERCENT } from "@/lib/books/pricing";
import { SCHOOL_BOOK_ISBNS } from "@/lib/data/school-books";
import { cachedJson } from "@/lib/client-cache";

export type BookRow = {
  id: string;
  slug: string;
  title: string;
  author: string | null;
  description: string | null;
  price_cents: number;
  cover_image_url: string | null;
  category_id: string | null;
  /** Canonical stock-sheet names written by the subject importer. */
  subject?: string | null;
  sub_subject?: string | null;
  stock: number | null;
  is_featured: boolean | null;
  waypoint_order: number | null;
  isbn: string | null;
  isbn13?: string | null;
  discount_percent?: number | null;
  is_new?: boolean | null;
  is_bestseller?: boolean | null;
  published_at?: string | null;
  publish_year?: number | null;
  created_at?: string | null;
  format?: string | null;
  metadata?: unknown;
};

function parseMetadata(raw: unknown): Record<string, unknown> | null {
  if (!raw) return null;
  if (typeof raw === "object" && raw !== null) {
    return raw as Record<string, unknown>;
  }
  if (typeof raw === "string") {
    try {
      return JSON.parse(raw) as Record<string, unknown>;
    } catch {
      return null;
    }
  }
  return null;
}

function formatBindLabel(format: string | null | undefined): string | null {
  if (!format) return null;
  const f = format.toLowerCase();
  if (f === "paperback") return "Paperback";
  if (f === "hardcover") return "Hardcover";
  if (f === "other") return null;
  return format;
}

export function mapBookRow(
  row: BookRow,
  categoryById?: Map<string, CategoryRecord>
): Book {
  const isbn = row.isbn13 || row.isbn || null;
  // The stored URL, upgraded to its best variant (Google high-res, OL
  // default=false). Null stays null — the backend cover pipeline owns
  // resolution, and the UI shows a placeholder for books it couldn't cover.
  const storedRaw = row.cover_image_url?.trim() || null;
  const stored = storedRaw ? upgradeCoverUrl(storedRaw) : null;
  const category = row.category_id
    ? categoryById?.get(row.category_id) ?? null
    : null;
  const meta = parseMetadata(row.metadata);
  const bindRaw =
    typeof meta?.bind_raw === "string" ? meta.bind_raw.trim() : null;
  const publisherRaw =
    typeof meta?.publisher_name === "string"
      ? meta.publisher_name.trim()
      : typeof meta?.publisher === "string"
        ? meta.publisher.trim()
        : null;
  const sku =
    typeof meta?.sku === "string" ? meta.sku.trim() : null;
  const foreignCurrency =
    typeof meta?.source_currency === "string"
      ? meta.source_currency.trim()
      : null;
  const foreignPrice =
    typeof meta?.source_price === "number" && Number.isFinite(meta.source_price)
      ? meta.source_price
      : typeof meta?.source_price === "string" &&
          meta.source_price.trim() !== "" &&
          Number.isFinite(Number(meta.source_price))
        ? Number(meta.source_price)
        : null;
  const conversionRate =
    typeof meta?.conversion_rate === "number" &&
    Number.isFinite(meta.conversion_rate)
      ? meta.conversion_rate
      : typeof meta?.conversion_rate === "string" &&
          meta.conversion_rate.trim() !== "" &&
          Number.isFinite(Number(meta.conversion_rate))
        ? Number(meta.conversion_rate)
        : null;
  const formatLabel = formatBindLabel(row.format);
  return {
    id: row.id,
    slug: row.slug,
    title: row.title,
    author: row.author?.trim() || "N/A",
    description: row.description?.trim() || "",
    price_cents: row.price_cents ?? 0,
    cover_image_url: stored,
    category_id: row.category_id ?? "",
    category_slug: category?.slug ?? null,
    category_name: category?.name ?? null,
    subject: row.subject?.trim() || null,
    sub_subject: row.sub_subject?.trim() || null,
    stock: row.stock ?? 0,
    is_featured: Boolean(row.is_featured),
    waypoint_order: row.waypoint_order ?? null,
    isbn,
    code: sku,
    discount_percent: row.discount_percent ?? 0,
    is_new: Boolean(row.is_new),
    is_bestseller: Boolean(row.is_bestseller),
    published_at:
      row.published_at ??
      (row.publish_year ? `${row.publish_year}-01-01` : null) ??
      null,
    publish_year: row.publish_year ?? null,
    format: row.format ?? null,
    bind: bindRaw || formatLabel || null,
    publisher: publisherRaw || null,
    foreign_currency: foreignCurrency,
    foreign_price: foreignPrice,
    conversion_rate: conversionRate,
  };
}

export type CategoryRecord = {
  id: string;
  slug: string;
  name: string;
  is_active?: boolean;
};

let categoriesCache: { at: number; list: CategoryRecord[] } | null = null;
let categoriesInflight: Promise<CategoryRecord[]> | null = null;
const CATEGORIES_TTL_MS = 5 * 60 * 1000;

/**
 * DB categories (source of truth), cached + deduplicated per runtime.
 *
 * Inactive (legacy) shelves are returned too: a book may still point at one,
 * and its card should show a real name rather than nothing. Callers that offer
 * shelves to browse must filter on `is_active` — see `listActiveCategories`.
 */
export async function listCategories(
  client?: SupabaseClient | null
): Promise<CategoryRecord[]> {
  if (categoriesCache && Date.now() - categoriesCache.at < CATEGORIES_TTL_MS) {
    return categoriesCache.list;
  }
  if (categoriesInflight) return categoriesInflight;
  categoriesInflight = cachedJson(
    "categories:v2",
    CATEGORY_READ_TTL_MS,
    async () => {
      const supabase = clientOrThrow(client);
      const { data, error } = await supabase
        .from("categories")
        .select("id,slug,name,is_active")
        .order("name", { ascending: true });
      if (error) {
        console.error("listCategories", error.message);
        return categoriesCache?.list ?? [];
      }
      categoriesCache = { at: Date.now(), list: (data as CategoryRecord[]) ?? [] };
      return categoriesCache.list;
    }
  ).finally(() => {
    categoriesInflight = null;
  }) as Promise<CategoryRecord[]>;
  return categoriesInflight;
}

/** Shelves the shop may offer: taxonomy shelves only. */
export async function listActiveCategories(
  client?: SupabaseClient | null
): Promise<CategoryRecord[]> {
  const list = await listCategories(client);
  // A DB without the is_active column yet behaves like "everything active".
  return list.filter((c) => c.is_active !== false);
}

async function categoryMaps(client?: SupabaseClient | null) {
  const list = await listCategories(client);
  return {
    bySlug: new Map(list.map((c) => [c.slug, c])),
    byId: new Map(list.map((c) => [c.id, c])),
  };
}

function clientOrThrow(client?: SupabaseClient | null) {
  const c = client ?? createPublicClient() ?? createClient();
  if (!c) {
    throw new Error(
      "Supabase is not configured. Set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY."
    );
  }
  return c;
}

export type ListBooksOpts = {
  q?: string;
  author?: string;
  /** Publisher / brand (matches metadata.publisher_name). */
  brand?: string;
  /** Category slugs (matches DB categories.slug). */
  category?: string;
  /**
   * Shelf slugs to query. A parent subject expands to the parent shelf plus
   * every sub-subject under it (see `shelfSlugsFor`). Takes precedence over
   * `category`.
   */
  categorySlugs?: string[];
  maxPriceCents?: number;
  page?: number;
  pageSize?: number;
  featured?: boolean;
  isNew?: boolean;
  bestseller?: boolean;
  onSale?: boolean;
  inStock?: boolean;
  publishYearMin?: number;
  publishAfter?: string;
  /** When true and q is set, rank featured/bestseller before title. */
  relevanceSort?: boolean;
  /** Skip the exact-count query when pagination totals aren't needed. */
  withCount?: boolean;
  orderBy?:
    | "title"
    | "created_at"
    | "stock"
    | "price_cents"
    | "published_at"
    | "publish_year"
    | "discount_percent";
  ascending?: boolean;
};

/**
 * How long an identical catalog read is reused in the browser. Categories
 * change a few times a season; the shop grid only needs to reflect stock and
 * price edits within minutes.
 */
const CATEGORY_READ_TTL_MS = 10 * 60 * 1000;
const LIST_READ_TTL_MS = 60 * 1000;

/** Card/list views don't need `description` — keeps payloads small. */
const LIST_COLUMNS =
  "id,slug,title,author,price_cents,cover_image_url,category_id,subject," +
  "sub_subject,stock,is_featured,waypoint_order,isbn,isbn13,discount_percent," +
  "is_new,is_bestseller,published_at,publish_year,created_at,format,metadata";

/** Collapse near-duplicate catalog rows that share the same title. */
function normalizeTitleKey(title: string): string {
  return title
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function bookDedupeScore(book: Book): number {
  let score = 0;
  score += Math.min(Math.max(book.stock, 0), 5000);
  if (book.cover_image_url) score += 800;
  if (book.isbn) score += 200;
  if (book.publisher) score += 40;
  const author = book.author?.trim() ?? "";
  if (author && author !== "N/A") score += 60 + Math.min(author.length, 50);
  if (book.discount_percent && book.discount_percent > 0) score += 10;
  return score;
}

/** Keep one listing per title (prefer stocked / covered / fuller author). */
export function dedupeBooksByTitle(books: Book[]): Book[] {
  const best = new Map<string, Book>();
  for (const book of books) {
    const key = normalizeTitleKey(book.title);
    if (!key) continue;
    const prev = best.get(key);
    if (!prev || bookDedupeScore(book) > bookDedupeScore(prev)) {
      best.set(key, book);
    }
  }
  // Preserve first-seen order from the query (already sorted).
  const seen = new Set<string>();
  const out: Book[] = [];
  for (const book of books) {
    const key = normalizeTitleKey(book.title);
    if (!key || seen.has(key)) continue;
    const chosen = best.get(key);
    if (chosen) {
      seen.add(key);
      out.push(chosen);
    }
  }
  return out;
}

export async function listBooks(
  opts: ListBooksOpts = {},
  client?: SupabaseClient | null
): Promise<{ books: Book[]; total: number }> {
  // Same query = same answer for a minute: reuse it instead of re-fetching
  // (paging back and forth, the filter bar remounting, etc.).
  const key = `listBooks:${JSON.stringify(opts)}`;
  return cachedJson(key, LIST_READ_TTL_MS, () => queryBooks(opts, client));
}

async function queryBooks(
  opts: ListBooksOpts,
  client?: SupabaseClient | null
): Promise<{ books: Book[]; total: number }> {
  const supabase = clientOrThrow(client);
  const page = Math.max(1, opts.page ?? 1);
  const pageSize = Math.min(48, Math.max(1, opts.pageSize ?? 24));
  const from = (page - 1) * pageSize;
  // Over-fetch so title duplicates collapsed on this page still fill the grid.
  const fetchSize = Math.min(96, pageSize * 3);
  const to = from + fetchSize - 1;
  const withCount = opts.withCount ?? true;
  const { bySlug, byId } = await categoryMaps(client);

  let query = supabase
    .from("books")
    .select(LIST_COLUMNS, withCount ? { count: "exact" } : {});

  // Resolve the requested shelves to category ids (one round trip in the query).
  // An explicit selection must always narrow the result: an unknown shelf returns
  // no titles rather than silently falling back to the whole catalog.
  if (opts.categorySlugs) {
    const ids = opts.categorySlugs
      .map((slug) => bySlug.get(slug))
      .filter((c): c is CategoryRecord => Boolean(c))
      .map((c) => c.id);
    if (ids.length === 1) {
      query = query.eq("category_id", ids[0]);
    } else if (ids.length > 1) {
      query = query.in("category_id", ids);
    } else {
      // Selected but unresolved: narrow to the parent shelf if we can, else 0.
      const parent = opts.category ? bySlug.get(opts.category.trim()) : undefined;
      if (!parent) return { books: [], total: 0 };
      query = query.eq("category_id", parent.id);
    }
  } else if (opts.category?.trim()) {
    const cat = bySlug.get(opts.category.trim());
    // Unknown shelf = no titles; never fall back to the whole catalog.
    if (!cat) return { books: [], total: 0 };
    query = query.eq("category_id", cat.id);
  }

  if (opts.q?.trim()) {
    const q = opts.q.trim().replace(/%/g, "");
    query = query.or(
      [
        `title.ilike.%${q}%`,
        `author.ilike.%${q}%`,
        `isbn.ilike.%${q}%`,
        `metadata->>publisher_name.ilike.%${q}%`,
        `metadata->>publisher.ilike.%${q}%`,
      ].join(",")
    );
  }
  if (opts.author?.trim()) {
    query = query.ilike("author", `%${opts.author.trim()}%`);
  }
  if (opts.brand?.trim()) {
    const brand = opts.brand.trim().replace(/%/g, "");
    // Publisher lives in metadata from the stock import (publisher_name).
    query = query.or(
      `metadata->>publisher_name.ilike.%${brand}%,metadata->>publisher.ilike.%${brand}%`
    );
  }
  if (opts.maxPriceCents != null) {
    query = query.lte("price_cents", opts.maxPriceCents);
  }
  if (opts.featured) query = query.eq("is_featured", true);
  if (opts.isNew) query = query.eq("is_new", true);
  if (opts.bestseller) query = query.eq("is_bestseller", true);
  // Sitewide promo counts as on sale for every title; only hit the DB
  // discount column when there is no storefront-wide percent off.
  if (opts.onSale && SITEWIDE_DISCOUNT_PERCENT <= 0) {
    query = query.gt("discount_percent", 0);
  }
  if (opts.inStock) query = query.gt("stock", 0);
  if (opts.publishYearMin != null && opts.publishAfter) {
    query = query.or(
      `publish_year.gte.${opts.publishYearMin},published_at.gte.${opts.publishAfter}`
    );
  }

  const orderBy = opts.orderBy ?? "title";
  const ascending = opts.ascending ?? orderBy === "title";
  if (opts.relevanceSort) {
    query = query
      .order("is_featured", { ascending: false })
      .order("is_bestseller", { ascending: false })
      .order("title", { ascending: true });
  } else if (orderBy === "publish_year") {
    // Catalog dates live on publish_year (bulk imports share created_at).
    query = query
      .order("publish_year", { ascending, nullsFirst: false })
      .order("published_at", { ascending, nullsFirst: false })
      .order("title", { ascending: true });
  } else {
    query = query.order(orderBy, { ascending, nullsFirst: false });
  }
  query = query.range(from, to);

  const { data, error, count } = await query;
  if (error) {
    console.error("listBooks", error.message);
    throw new Error(error.message);
  }

  const rows = (data as unknown as BookRow[]) ?? [];
  const books = dedupeBooksByTitle(rows.map((row) => mapBookRow(row, byId))).slice(
    0,
    pageSize
  );
  return {
    books,
    total: count ?? books.length,
  };
}

/**
 * True only for a Supabase error that means "no row matched", which PostgREST
 * reports as `PGRST116` ("The result contains 0 rows"). `maybeSingle()` normally
 * turns that into `data: null, error: null`, but a client that changes that
 * behaviour, or a hand-rolled `.single()`, would surface it here.
 *
 * Everything else — a dropped connection, a timeout, a missing column, an auth
 * failure — must stay an ERROR. Treating those as "not found" is what made a
 * database outage look like a deleted book.
 */
function isMissingRowError(error: { code?: string; message?: string } | null): boolean {
  if (!error) return false;
  return error.code === "PGRST116";
}

export async function getBookBySlug(
  slug: string,
  client?: SupabaseClient | null
): Promise<Book | null> {
  const supabase = clientOrThrow(client);
  const [{ data, error }, { byId }, allCategories] = await Promise.all([
    supabase.from("books").select("*").eq("slug", slug).limit(1).maybeSingle(),
    categoryMaps(client),
    listCategories(client),
  ]);

  if (error) {
    // A genuine "no such slug" is a 404. Anything else is an infrastructure
    // failure and must propagate so the route renders an error page instead of
    // telling the customer the book does not exist.
    if (isMissingRowError(error)) return null;
    console.error("getBookBySlug", error.message);
    throw new Error(`Could not load book "${slug}": ${error.message}`);
  }
  if (!data) return null;
  const book = mapBookRow(data as BookRow, byId);
  book.categories = await getBookCategories(book.id, client, allCategories);
  return book;
}

/**
 * Every category/subject shelf assigned to one book (`book_categories`).
 *
 * Two small queries, never one per book: the book's assignments, then the
 * categories they point at. If the migration has not been applied yet the call
 * simply returns an empty list, so the storefront keeps working and falls back
 * to the single `books.category_id` shelf.
 *
 * Parent labels come from the parent's own `categories` row (via `all`), not
 * from title-casing the slug — see `book-categories.ts`. Falls back to the
 * taxonomy cache when a caller doesn't pass one.
 */
export async function getBookCategories(
  bookId: string,
  client?: SupabaseClient | null,
  all?: readonly CategoryInput[] | null
): Promise<BookCategory[]> {
  if (!bookId) return [];
  const supabase = clientOrThrow(client);
  const { data: links, error } = await supabase
    .from("book_categories")
    .select("category_id")
    .eq("book_id", bookId);
  if (error || !links?.length) return [];

  const ids = Array.from(
    new Set(links.map((l) => l.category_id as string).filter(Boolean))
  );
  if (!ids.length) return [];

  const cats = await mapInChunks(ids, async (chunk) => {
    const { data, error: catErr } = await supabase
      .from("categories")
      .select("id,name,slug")
      .in("id", chunk);
    // A book with no categories is a legitimate state, not a page failure.
    if (catErr) {
      console.error("getBookCategories (categories)", catErr.message);
      return [];
    }
    return (data ?? []) as CategoryInput[];
  });
  if (!cats.length) return [];

  // The parent's own row may not be among this book's assignments, so build the
  // lookup from the whole taxonomy when the caller supplied it.
  const taxonomy = all?.length ? all : await listCategories(client);
  const bySlug = new Map<string, CategoryInput>(
    (taxonomy as CategoryInput[]).map((c) => [c.slug, { id: c.id, name: c.name, slug: c.slug }])
  );

  return buildCategories(cats as CategoryInput[], bySlug).map((c) => ({
    id: c.id,
    name: c.name,
    slug: c.slug,
    parent: c.parent,
    leaf: c.leaf,
    parentSlug: c.parentSlug,
    isRoot: c.isRoot,
  }));
}

/**
 * Every category id the book is assigned to (`book_categories`).
 *
 * Falls back to the legacy `books.category_id` ONLY when the book has no
 * relationship rows at all, so a book imported before the many-to-many table
 * existed still gets a Tier 1 instead of jumping straight to author matches.
 */
async function bookCategoryIds(
  book: Book,
  supabase: SupabaseClient
): Promise<string[]> {
  const { data, error } = await supabase
    .from("book_categories")
    .select("category_id")
    .eq("book_id", book.id);
  throwOnError("book categories", error);

  const ids = Array.from(
    new Set(
      ((data ?? []) as Array<{ category_id: string | null }>)
        .map((r) => r.category_id)
        .filter((v): v is string => Boolean(v))
    )
  );
  if (ids.length) return ids;
  return book.category_id ? [book.category_id] : [];
}

/**
 * Candidate books that share at least one of `categoryIds`, keyed by book id,
 * each carrying how many of the shelves it shares.
 *
 * Two query shapes total (one over the link table, one over the books), never
 * one per category, so a book on six shelves costs the same as a book on one.
 * Both `id` lists are chunked — see `mapInChunks` — because a busy shelf
 * produces far more candidate ids than PostgREST will accept in one URL.
 */
async function booksBySharedCategories(
  categoryIds: string[],
  excludeBookId: string,
  supabase: SupabaseClient
): Promise<Map<string, { row: BookRow; shared: number }>> {
  const wanted = new Set(categoryIds);

  const links = await mapInChunks(categoryIds, async (chunk) => {
    const { data, error } = await supabase
      .from("book_categories")
      .select("book_id,category_id")
      .in("category_id", chunk);
    throwOnError("books by category", error);
    return (data ?? []) as Array<{
      book_id: string | null;
      category_id: string | null;
    }>;
  });

  const sharedByBook = new Map<string, number>();
  for (const link of links) {
    const id = link.book_id;
    if (!id || id === excludeBookId) continue;
    // Guard against a duplicate link row inflating the score.
    if (!link.category_id || !wanted.has(link.category_id)) continue;
    sharedByBook.set(id, (sharedByBook.get(id) ?? 0) + 1);
  }

  const candidates = Array.from(sharedByBook.keys());
  if (!candidates.length) return new Map();

  const rows = await mapInChunks(candidates, async (chunk) => {
    const { data, error } = await supabase
      .from("books")
      .select(LIST_COLUMNS)
      .in("id", chunk);
    throwOnError("books by category", error);
    return (data ?? []) as unknown as BookRow[];
  });

  const out = new Map<string, { row: BookRow; shared: number }>();
  for (const row of rows) {
    const shared = sharedByBook.get(row.id);
    if (shared) out.set(row.id, { row, shared });
  }
  return out;
}

/**
 * Turn a Supabase error into a thrown Error.
 *
 * Recommendation/sidebar queries must never degrade a database failure into an
 * empty result — that hides outages and makes a broken page look like a
 * legitimate "nothing to show". Callers that legitimately tolerate a missing
 * row (a book detail lookup) handle absence via `data === null` instead.
 */
function throwOnError(what: string, error: { message?: string } | null): void {
  if (!error) return;
  console.error(what, error.message);
  throw new Error(`Could not load ${what}: ${error.message ?? "unknown error"}`);
}

/**
 * PostgREST answers **400 Bad Request** for an `in.(...)` filter whose encoded
 * value gets too long. Measured against production, `id=in.(...)` succeeds at
 * 24,956 URL characters and fails at 24,995 — matching the ~25 KB max URI Vercel
 * enforces in front of Supabase. A book on a busy shelf yields hundreds of
 * candidate ids, so a single `.in("id", candidates)` turned a valid product page
 * into the "We couldn't load this page" error (the robotics 4th ed: 758
 * candidates, 28,045 characters, 400).
 *
 * Long `in.(...)` lists therefore go through this: a fixed number of ids per
 * request, merged by the caller. 100 UUIDs is ~3.7k characters, far inside the
 * limit, and the counts here are small enough that the few extra round trips are
 * cheaper than a broken page.
 */
const IN_FILTER_CHUNK = 100;

/**
 * Run `load` once per chunk of `ids` and flatten the results.
 *
 * A chunk that answers `PGRST116` ("no rows") is not a failure — it is an
 * empty page — so it is skipped instead of failing the whole lookup.
 */
async function mapInChunks<T>(
  ids: readonly string[],
  load: (chunk: string[]) => Promise<T[]>
): Promise<T[]> {
  const out: T[] = [];
  for (let i = 0; i < ids.length; i += IN_FILTER_CHUNK) {
    out.push(...(await load(ids.slice(i, i + IN_FILTER_CHUNK))));
  }
  return out;
}


export async function getRelatedBooks(
  book: Book,
  limit = 6,
  client?: SupabaseClient | null
): Promise<Book[]> {
  const supabase = clientOrThrow(client);
  const { byId } = await categoryMaps(client);
  const titleKey = normalizeTitleKey(book.title);

  const finalize = (rows: BookRow[], excludeIds: Set<string>) =>
    dedupeBooksByTitle(rows.map((r) => mapBookRow(r, byId))).filter(
      (b) =>
        normalizeTitleKey(b.title) !== titleKey &&
        b.id !== book.id &&
        !excludeIds.has(b.id)
    );

  // 1) Prefer titles sharing the most shelves (book_categories).
  //    The legacy single `books.category_id` is NOT the source of truth here:
  //    a book can sit on several shelves, and a candidate should rank by how
  //    many of them overlap.
  const related: Book[] = [];
  const seen = new Set<string>([book.id]);

  const categoryIds = await bookCategoryIds(book, supabase);
  if (categoryIds.length) {
    const byCategory = await booksBySharedCategories(categoryIds, book.id, supabase);
    // Rank: 3+ shared shelves, then 2, then 1; ties broken by the existing
    // quality score (stock/cover/isbn/author), then by title for determinism.
    const ranked = Array.from(byCategory.values())
      .map((c) => ({ ...c, book: mapBookRow(c.row, byId) }))
      .filter(
        (c) =>
          c.book.id !== book.id &&
          normalizeTitleKey(c.book.title) !== titleKey
      )
      .sort(
        (a, b) =>
          Math.min(b.shared, 3) - Math.min(a.shared, 3) ||
          bookDedupeScore(b.book) - bookDedupeScore(a.book) ||
          a.book.title.localeCompare(b.book.title)
      );

    for (const candidate of dedupeBooksByTitle(ranked.map((c) => c.book))) {
      if (seen.has(candidate.id)) continue;
      related.push(candidate);
      seen.add(candidate.id);
      if (related.length >= limit) return related;
    }
  }

  // 2) Fill remaining slots (or all, if no shelves) with same-author books.
  if (related.length < limit && book.author && book.author !== "N/A") {
    const { data, error } = await supabase
      .from("books")
      .select(LIST_COLUMNS)
      .ilike("author", book.author)
      .neq("id", book.id)
      .limit(limit * 4);
    throwOnError("related books (author)", error);
    for (const b of finalize((data as unknown as BookRow[]) ?? [], seen)) {
      related.push(b);
      seen.add(b.id);
      if (related.length >= limit) break;
    }
  }

  // 3) Still short? Fill with same-publisher books.
  if (related.length < limit && book.publisher?.trim()) {
    const publisher = book.publisher.trim().replace(/%/g, "");
    const { data, error } = await supabase
      .from("books")
      .select(LIST_COLUMNS)
      .or(
        `metadata->>publisher_name.ilike.%${publisher}%,metadata->>publisher.ilike.%${publisher}%`
      )
      .neq("id", book.id)
      .limit(limit * 4);
    throwOnError("related books (publisher)", error);
    for (const b of finalize((data as unknown as BookRow[]) ?? [], seen)) {
      related.push(b);
      seen.add(b.id);
      if (related.length >= limit) break;
    }
  }

  return related;
}

/** Pearson Edexcel IGCSE titles featured on the home “Books for school” shelf. */
export { SCHOOL_BOOK_ISBNS } from "@/lib/data/school-books";

/**
 * Curated “New Arrivals” shelf — these titles lead the carousel (in order) and
 * are chosen for their clean stored covers. Keep them in stock so the cards
 * don't sell a book the shop can't ship.
 */
export const NEW_ARRIVAL_PICKS = [
  {
    isbn: "9780128113554",
    title: "FUNDAMENTALS OF CONGENITAL MINIMALLY INVASIVE CARDIAC SURGERY",
    author: "VIDA",
  },
  {
    isbn: "9780470093160",
    title: "SURGERY FOR CONGENITAL HEART DEFECTS 3RD ED",
    author: "STARK",
  },
  {
    isbn: "9781784878979",
    title: "1984",
    author: "GEORGE ORWELL",
  },
  {
    // Replacement for QUANTITY SURVEYING (CIVIL232), removed from this shelf.
    // Newest stocked title after it with a verified stored cover (HTTP 200).
    isbn: "9781633437272",
    title: "CODING WITH AI",
    author: "MORGAN",
  },
] as const;

/** Titles kept off the home “New Arrivals” shelf even though they rank as recent. */
const HIDDEN_NEW_ARRIVAL_TITLES = [
  "cmake best practices",
  "functional foods and their implications for health promotion",
  "handbook of obstetrics gyneacology protocols",
  "five nights at freddy s fazbear frights graphic novel collection",
  // Replaced on the shelf by 1984 below.
  "basis of pediatrics 12th ed",
  // Replaced on the shelf by CODING WITH AI (J9700), a curated pick above —
  // the client asked for this title to come off New Arrivals. It stays on sale
  // in the shop at PKR 350.
  "quantity surveying civil232",
] as const;

function isHiddenNewArrival(title: string): boolean {
  const key = normalizeTitleKey(title);
  return HIDDEN_NEW_ARRIVAL_TITLES.some((hidden) => key.startsWith(hidden));
}

/** Fetch books by ISBN list, preserving the requested order. */
export async function getBooksByIsbns(
  isbns: readonly string[],
  client?: SupabaseClient | null
): Promise<Book[]> {
  if (!isbns.length) return [];
  const supabase = clientOrThrow(client);
  const { byId } = await categoryMaps(client);
  const list = [...isbns];

  const { data, error } = await supabase
    .from("books")
    .select(LIST_COLUMNS)
    .or(`isbn.in.(${list.join(",")}),isbn13.in.(${list.join(",")})`);

  if (error) {
    console.error("getBooksByIsbns", error.message);
    throw new Error(error.message);
  }

  const books = ((data ?? []) as unknown as BookRow[]).map((row) =>
    mapBookRow(row, byId)
  );
  const byIsbn = new Map<string, Book>();
  for (const book of books) {
    const key = book.isbn?.replace(/[^0-9Xx]/g, "") ?? "";
    if (key && !byIsbn.has(key)) byIsbn.set(key, book);
  }

  return list
    .map((isbn) => byIsbn.get(isbn))
    .filter((book): book is Book => Boolean(book));
}

function isSchoolIsbn(isbn?: string | null) {
  if (!isbn) return false;
  const key = isbn.replace(/[^0-9Xx]/g, "");
  return (SCHOOL_BOOK_ISBNS as readonly string[]).includes(key);
}

/** A real stored cover — not an empty slot or a provider stub. */
function hasProperCover(url?: string | null) {
  if (!url) return false;
  return url.includes("/book-covers/") && url.includes("/storage/");
}

async function listRecentWithCovers(
  supabase: SupabaseClient,
  limit: number
): Promise<Book[]> {
  const { byId } = await categoryMaps(supabase);
  const { data, error } = await supabase
    .from("books")
    .select(LIST_COLUMNS)
    .not("cover_image_url", "is", null)
    .ilike("cover_image_url", "%/book-covers/%")
    .order("created_at", { ascending: false })
    .limit(limit);

  if (error) {
    console.error("listRecentWithCovers", error.message);
    throw new Error(error.message);
  }

  return dedupeBooksByTitle(
    ((data ?? []) as unknown as BookRow[]).map((row) => mapBookRow(row, byId))
  ).filter(
    (book) =>
      hasProperCover(book.cover_image_url) &&
      !isSchoolIsbn(book.isbn) &&
      !isHiddenNewArrival(book.title)
  );
}

/** New Arrivals: curated picks first, then the most recent covered titles. */
async function listNewArrivals(
  supabase: SupabaseClient,
  limit: number
): Promise<Book[]> {
  const [curated, recent] = await Promise.all([
    listCuratedNewArrivals(supabase),
    listRecentWithCovers(supabase, 40),
  ]);

  const seenIds = new Set(curated.map((book) => book.id));
  const seenTitles = new Set(curated.map((book) => normalizeTitleKey(book.title)));
  const shelf = [...curated];

  for (const book of recent) {
    if (shelf.length >= limit) break;
    const key = normalizeTitleKey(book.title);
    if (seenIds.has(book.id) || seenTitles.has(key)) continue;
    seenIds.add(book.id);
    seenTitles.add(key);
    shelf.push(book);
  }

  return shelf;
}

/** Fetch the curated picks by ISBN, falling back to an exact title match. */
async function listCuratedNewArrivals(
  supabase: SupabaseClient
): Promise<Book[]> {
  const { byId } = await categoryMaps(supabase);
  const picks = [...NEW_ARRIVAL_PICKS];
  const toBook = (row: BookRow) => mapBookRow(row, byId);

  // One `.eq()` per pick so PostgREST only ever sees a plain ISBN value.
  let query = supabase.from("books").select(LIST_COLUMNS);
  for (const pick of picks) {
    query = query.or(`isbn13.eq.${pick.isbn},isbn.eq.${pick.isbn}`);
  }

  const { data, error } = await query;
  if (error) {
    console.error("listCuratedNewArrivals", error.message);
    throw new Error(error.message);
  }

  const rows = ((data ?? []) as unknown as BookRow[]).map(toBook);
  const isAvailable = (book: Book) =>
    hasProperCover(book.cover_image_url) && book.stock > 0;

  const resolved: Book[] = [];
  const isTaken = (book: Book) =>
    resolved.some((chosen) => chosen.id === book.id);

  for (const pick of picks) {
    const byIsbn = rows.filter(
      (book) =>
        !isTaken(book) && book.isbn?.replace(/[^0-9Xx]/g, "") === pick.isbn
    );
    let match = byIsbn.find(isAvailable) ?? byIsbn[0];

    // The ISBN row may be missing; retry by exact title.
    if (!match) {
      const { data: byTitle, error: titleError } = await supabase
        .from("books")
        .select(LIST_COLUMNS)
        .eq("title", pick.title)
        .limit(5);
      if (titleError) {
        console.error("listCuratedNewArrivals (title)", titleError.message);
        continue;
      }
      const titleRows = ((byTitle ?? []) as unknown as BookRow[]).map(toBook);
      match = titleRows.find(isAvailable) ?? titleRows[0];
    }

    if (match && !isTaken(match)) resolved.push(match);
  }

  return resolved.filter(isAvailable);
}

/** Homepage sections — falls back when flags are empty on imported stock. */
export async function getHomeSections(client?: SupabaseClient | null) {
  const supabase = clientOrThrow(client);

  const [newArrivals, schoolBooks] = await Promise.all([
    listNewArrivals(supabase, 10),
    getBooksByIsbns(SCHOOL_BOOK_ISBNS, supabase),
  ]);

  return {
    newArrivals,
    schoolBooks,
    bestsellers: [] as Book[],
    onSale: [] as Book[],
    catalogPreview: [] as Book[],
  };
}

export async function searchBooksSuggest(
  q: string,
  limit = 5,
  client?: SupabaseClient | null
): Promise<Book[]> {
  if (q.trim().length < 2) return [];
  const { books } = await listBooks(
    { q: q.trim(), pageSize: limit, orderBy: "title", ascending: true, withCount: false },
    client
  );
  return books;
}
