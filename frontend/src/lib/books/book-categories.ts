/**
 * Turn `book_categories` rows into the category list a book detail page shows.
 *
 * The taxonomy is FLAT: every row in `categories` is a leaf that encodes its
 * parent inside the slug — `"science-and-technology--veterinary-science"`, and
 * `categories.name` is already the full display label
 * (`"Science & Technology · Veterinary Science"`). There is no `parent_id`.
 *
 * Two things therefore have to be derived from the slug rather than guessed:
 *
 *  - `parent` — the human label of the parent shelf. Rebuilding it by
 *    title-casing the slug fragment produced "Science And Technology" (wrong:
 *    "And" instead of "&") while the storefront elsewhere says
 *    "Science & Technology". We look the parent's OWN category row up instead,
 *    so the label always matches the real taxonomy.
 *  - `leaf`   — the part after the parent, so a page can show
 *    "Science & Technology — Veterinary Science" without repeating the parent
 *    twice in one line.
 *
 * Pure functions only: no I/O, so these are directly testable.
 */

export type CategoryInput = {
  id: string;
  /** Full display label from `categories.name`, e.g. "Science & Technology · Veterinary Science". */
  name: string;
  /** `categories.slug`, e.g. "science-and-technology--veterinary-science". */
  slug: string;
};

export type CategoryOutput = {
  id: string;
  name: string;
  slug: string;
  /** Parent shelf label, e.g. "Science & Technology". Null for root shelves. */
  parent: string | null;
  /** Leaf label without the parent, e.g. "Veterinary Science". */
  leaf: string;
  /** Parent shelf slug, e.g. "science-and-technology". Null for root shelves. */
  parentSlug: string | null;
  /** True for a top-level shelf that has no parent. */
  isRoot: boolean;
};

/** `"a--b"` -> `"a"`; a slug without `--` is itself its own root. */
export function parentSlugOf(slug: string): string {
  const i = slug.indexOf("--");
  return i === -1 ? slug : slug.slice(0, i);
}

const SEPARATOR = " · ";

/**
 * Split a full label into parent + leaf.
 *
 * `categories.name` uses " · " between parent and leaf. We never split on "&"
 * or "-", so "Business & Management Sciences · Business Studies" stays intact.
 */
export function splitLabel(name: string): { parent: string | null; leaf: string } {
  const at = name.indexOf(SEPARATOR);
  if (at === -1) return { parent: null, leaf: name.trim() };
  return {
    parent: name.slice(0, at).trim(),
    leaf: name.slice(at + SEPARATOR.length).trim(),
  };
}

/**
 * Build the display list for one book.
 *
 * - Deduplicates by category id (then by slug), so a duplicate join row can
 *   never render the same category twice.
 * - Sorts parent, then leaf, so output is stable between renders.
 * - `parent` comes from `bySlug` when the parent's own category row exists,
 *   falling back to the label prefix, and only then to a title-cased slug.
 */
export function buildCategories(
  rows: readonly CategoryInput[] | null | undefined,
  bySlug?: ReadonlyMap<string, CategoryInput> | null
): CategoryOutput[] {
  if (!rows?.length) return [];

  const seenIds = new Set<string>();
  const seenSlugs = new Set<string>();
  const out: CategoryOutput[] = [];

  for (const row of rows) {
    if (!row || typeof row.slug !== "string" || !row.slug) continue;
    const id = row.id ?? row.slug;
    if (seenIds.has(id) || seenSlugs.has(row.slug)) continue;
    seenIds.add(id);
    seenSlugs.add(row.slug);

    const parentSlug = parentSlugOf(row.slug);
    const isRoot = parentSlug === row.slug;
    const split = splitLabel(row.name ?? "");

    // The parent's own category row is the authoritative label ("&" not "and").
    const parentRow = isRoot ? null : bySlug?.get(parentSlug) ?? null;
    const parent = isRoot
      ? null
      : parentRow?.name?.trim() ||
        split.parent ||
        parentSlug
          .split("-")
          .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
          .join(" ");

    // The leaf is the label minus the parent; for root shelves it is the label.
    const leaf = isRoot ? (row.name ?? "").trim() : split.leaf || (row.name ?? "").trim();

    out.push({
      id,
      name: row.name,
      slug: row.slug,
      parent,
      leaf,
      parentSlug: isRoot ? null : parentSlug,
      isRoot,
    });
  }

  return out.sort(
    (a, b) =>
      (a.parent ?? "").localeCompare(b.parent ?? "") ||
      a.leaf.localeCompare(b.leaf) ||
      a.slug.localeCompare(b.slug)
  );
}

/**
 * Fallback when a book has no `book_categories` rows: render its single legacy
 * `books.category_id` shelf so the page never shows "—" for a categorised book.
 *
 * Deliberately returns the legacy shelf ONLY when there are no relationships —
 * never merged into the relationship list, which would duplicate the primary
 * shelf on every book whose primary is also an assignment (all 7,337 of them).
 */
export function legacyFallbackCategories(
  categoryId: string | null | undefined,
  categoryName: string | null | undefined,
  categorySlug: string | null | undefined,
  bySlug?: ReadonlyMap<string, CategoryInput> | null
): CategoryOutput[] {
  if (!categoryId || !categoryName || !categorySlug) return [];
  return buildCategories([{ id: categoryId, name: categoryName, slug: categorySlug }], bySlug);
}
