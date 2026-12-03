"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import Image from "next/image";
import { cn } from "@/lib/utils";

type Props = {
  src?: string | null;
  alt: string;
  title?: string;
  sizes?: string;
  priority?: boolean;
  fallbackSrcs?: Array<string | null | undefined>;
  className?: string;
  imageClassName?: string;
  /** Render the cover as a 3D book (page block, spine seam, drop shadow). */
  book3d?: boolean;
  /** Tilt the book on hover (only inside a `group` or when hovered). */
  tilt?: boolean;
  /**
   * Labels that must sit on the artwork itself (discount, "New", …).
   *
   * They are rendered INSIDE the `<img>` element, so their containing block is
   * the element that actually paints the cover, never the frame around it.
   * See `BookCoverBadge`.
   */
  overlay?: ReactNode;
  /**
   * Called with the element that positions `overlay` (the painted cover) after
   * every fit — used by tests to assert geometry without reading the DOM.
   */
  onFit?: (canvas: HTMLDivElement | null) => void;
};

/**
 * Detect "no cover" responses that arrive as valid images:
 * - Open Library without default=false returns a 1x1 blank gif.
 * - Google Books returns a 128x170 near-white stub (fife upscaling is
 *   ignored for the stub, so its dimensions are stable).
 */
function looksLikeMissingCover(img: HTMLImageElement, src: string) {
  if (img.naturalWidth <= 1 || img.naturalHeight <= 1) return true;
  if (
    src.includes("books.google") &&
    img.naturalWidth === 128 &&
    img.naturalHeight === 170
  ) {
    return true;
  }
  return false;
}

/**
 * The cover sits on a fixed-size box; the image is always scaled to fit
 * entirely (`object-contain`) so nothing is cropped, stretched or zoomed.
 * The box colour comes from `.book-cover` in globals.css.
 *
 * Any `overlay` (discount / status badges) is rendered inside the image
 * element itself, which is the only element whose box equals the painted
 * artwork — see `BookCoverBadge`.
 */
export function BookCover({
  src,
  alt,
  title,
  sizes = "(max-width:768px) 50vw, 25vw",
  priority,
  fallbackSrcs,
  className,
  imageClassName,
  book3d = false,
  tilt = false,
  overlay,
  onFit,
}: Props) {
  // Stabilize identity so parent re-renders don't reset the fallback index.
  const sourceKey = [src, ...(fallbackSrcs ?? [])].filter(Boolean).join("|");

  const sources = useMemo(
    () =>
      sourceKey
        ? sourceKey
            .split("|")
            .filter((value, index, arr) => arr.indexOf(value) === index)
        : [],
    [sourceKey]
  );

  const [sourceIndex, setSourceIndex] = useState(0);
  const advancing = useRef(false);

  const activeSrc = sources[sourceIndex] ?? null;
  const hasCover = Boolean(activeSrc);

  /**
   * Reset the fallback chain when the book changes — but only when it actually
   * changes, not on mount.
   *
   * Previously this ran on mount too, which reset the already-correct state and
   * re-rendered the `<Image>` right after hydration. A reset must only happen
   * when a card slot starts showing a DIFFERENT book.
   */
  const mountedSourceKey = useRef(sourceKey);
  useEffect(() => {
    if (mountedSourceKey.current === sourceKey) return;
    mountedSourceKey.current = sourceKey;
    setSourceIndex(0);
    advancing.current = false;
  }, [sourceKey]);

  function advance(reason: string) {
    if (advancing.current) return;
    advancing.current = true;
    if (process.env.NODE_ENV !== "production") {
      console.debug(
        `[BookCover] source ${sourceIndex + 1}/${sources.length} failed (${reason}): ${activeSrc}`
      );
    }
    setSourceIndex((current) => {
      const next = current + 1;
      // Allow another advance once the next image mounts.
      queueMicrotask(() => {
        advancing.current = false;
      });
      return next;
    });
  }

  return (
    <div
      className={cn(
        "book-cover relative h-full w-full overflow-hidden",
        book3d && "book-3d",
        book3d && tilt && "book-3d-hover",
        className
      )}
    >
      {hasCover ? (
        <CoverCanvas
          /**
           * Keyed on the source so a FAILED cover gets a brand-new `<img>`.
           *
           * Next.js derives the `<img>`'s React key from `src`, so swapping
           * `src` on a committed element reuses the same DOM node: the browser
           * keeps the failed request's state and issues a second request for
           * the next source. A fresh element per source means one request per
           * source — no amplification when an upstream cover is slow or down.
           */
          key={activeSrc as string}
          src={activeSrc as string}
          alt={alt}
          sizes={sizes}
          priority={priority}
          unoptimized={
            Boolean(activeSrc) &&
            (activeSrc!.includes("books.google") ||
              activeSrc!.includes("supabase.co") ||
              activeSrc!.includes("openlibrary.org"))
          }
          imageClassName={imageClassName}
          onError={() => advance("load error")}
          onFit={onFit}
          onLoad={(img) => {
            if (looksLikeMissingCover(img, activeSrc as string)) {
              advance("missing-cover stub");
            }
          }}
        >
          {overlay}
        </CoverCanvas>
      ) : (
        <CoverPlaceholder title={title}>
          {overlay ? (
            <span className="book-badge-placeholder">{overlay}</span>
          ) : null}
        </CoverPlaceholder>
      )}
    </div>
  );
}

/**
 * The painted cover, used as the positioning canvas for `overlay` children.
 *
 * Children are laid out by the canvas, never by the 31:40 frame: the canvas is
 * moved and resized onto the artwork the image actually paints (see
 * `useCanvasHost`), so an absolute child at `top: 0; left: 0` starts on the
 * cover's own top-left corner — for any cover size or aspect ratio.
 */
function CoverCanvas({
  src,
  alt,
  sizes,
  priority,
  unoptimized,
  imageClassName,
  onError,
  onLoad,
  onFit,
  children,
}: {
  src: string;
  alt: string;
  sizes?: string;
  priority?: boolean;
  unoptimized: boolean;
  imageClassName?: string;
  onError: () => void;
  onLoad: (img: HTMLImageElement) => void;
  onFit?: (canvas: HTMLDivElement | null) => void;
  children?: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const imgRef = useRef<HTMLImageElement>(null);
  const fit = useCanvasHost(ref, imgRef, onFit);

  return (
    <div ref={ref} className="book-cover__canvas">
      {children}
      <Image
        ref={imgRef}
        src={src}
        alt={alt}
        fill
        sizes={sizes}
        priority={priority}
        quality={65}
        loading={priority ? undefined : "lazy"}
        // Google query-string URLs and storage objects are already sized;
        // skipping the optimizer avoids intermittent upstream failures that
        // used to cascade into the empty placeholder.
        unoptimized={unoptimized}
        className={cn("book-cover__img", imageClassName)}
        onError={() => onError()}
        // A lazy bitmap may decode after the effect ran (or never, until it
        // scrolls into view): fit again the moment the image reports load.
        onLoad={(event) => {
          fit(event.currentTarget);
          onLoad(event.currentTarget);
        }}
      />
    </div>
  );
}

/**
 * Move the canvas onto the artwork the `<img>` actually paints.
 *
 * The frame is a fixed 31:40 box while the artwork is `object-contain`, so the
 * painted cover is usually SMALLER than the frame (and off-centre on one axis).
 * Badges positioned against the frame therefore drift off the book. Here the
 * canvas is moved and resized onto the `object-contain` result, so:
 *   - `top: 0; left: 0` on a badge is the COVER's top-left corner;
 *   - `%` insets are percentages of the cover, not of the template;
 *   - the badge is clipped by the cover, never by the frame.
 *
 * Runs once the bitmap has decoded, on load, and whenever the frame resizes, so
 * it follows the real rendered cover at every breakpoint.
 */
function useCanvasHost(
  canvasRef: React.RefObject<HTMLDivElement>,
  imgRef: React.RefObject<HTMLImageElement>,
  onFit?: (canvas: HTMLDivElement | null) => void
) {
  /**
   * Move the canvas onto the `object-contain` result for this bitmap. Safe to
   * call from anywhere (no-ops until the bitmap and frame are measurable).
   */
  const fit = useCallback(
    (image?: HTMLImageElement | null) => {
      const canvas = canvasRef.current;
      const frame = canvas?.parentElement;
      const img = image ?? imgRef.current;
      const nw = img?.naturalWidth ?? 0;
      const nh = img?.naturalHeight ?? 0;
      const box = frame?.getBoundingClientRect();
      if (!canvas || !frame || !box || !nw || !nh || !box.width || !box.height) {
        return;
      }
      const scale = Math.min(box.width / nw, box.height / nh);
      const width = `${nw * scale}px`;
      const height = `${nh * scale}px`;
      const left = `${(box.width - nw * scale) / 2}px`;
      const top = `${(box.height - nh * scale) / 2}px`;
      if (
        canvas.style.width !== width ||
        canvas.style.height !== height ||
        canvas.style.left !== left ||
        canvas.style.top !== top
      ) {
        canvas.style.left = left;
        canvas.style.top = top;
        canvas.style.width = width;
        canvas.style.height = height;
      }
      onFit?.(canvas);
    },
    [canvasRef, imgRef, onFit]
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    const frame = canvas?.parentElement;
    if (!canvas || !frame) return;
    let raf = 0;
    const layout = () => fit();

    // The bitmap may not be decoded on the first effect run; `naturalWidth` is
    // 0 until it is, so retry on the next frame.
    const start = () => {
      const img = imgRef.current;
      if (!img || !img.complete || !img.naturalWidth) {
        raf = requestAnimationFrame(start);
        return;
      }
      layout();
    };

    const img = imgRef.current;
    if (img?.complete && img.naturalWidth) layout();
    else raf = requestAnimationFrame(start);

    img?.addEventListener("load", layout);
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(layout) : null;
    observer?.observe(frame);

    return () => {
      cancelAnimationFrame(raf);
      observer?.disconnect();
      img?.removeEventListener("load", layout);
    };
  }, [canvasRef, imgRef, fit]);

  return fit;
}

function CoverPlaceholder({
  title,
  children,
}: {
  title?: string;
  children?: ReactNode;
}) {
  return (
    <div
      className="book-cover__placeholder absolute inset-0 flex flex-col items-center justify-center gap-3 px-4"
      style={{
        background:
          "radial-gradient(ellipse at 30% 20%, rgba(37,99,235,0.2), transparent 55%), linear-gradient(180deg, #FFFFFF, #EFF6FF)",
      }}
      aria-hidden={!title}
    >
      {children}
      <svg viewBox="0 0 64 64" className="relative z-10 h-14 w-14" aria-hidden>
        <circle cx="32" cy="32" r="28" fill="none" stroke="#2563EB" strokeWidth="1.5" />
        <circle cx="32" cy="32" r="18" fill="none" stroke="#93C5FD" strokeWidth="1.25" />
        <path d="M32 8v48M8 32h48" stroke="#1E3A8A" strokeWidth="1" opacity="0.7" />
        <polygon points="32,12 34.5,32 32,36 29.5,32" fill="#2563EB" />
        <circle cx="32" cy="32" r="3" fill="#93C5FD" />
      </svg>
      <span className="relative z-10 font-label text-[0.58rem] uppercase tracking-[0.22em] text-[#2563EB]">
        Cover uncharted
      </span>
      {title && (
        <span className="relative z-10 line-clamp-3 max-w-[12rem] text-center font-display text-sm italic text-[#334155]">
          {title}
        </span>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------------- */
/* Badges pinned to the painted cover                                         */
/* ------------------------------------------------------------------------- */

/**
 * A label that starts at the top-left corner of the ACTUAL book cover.
 *
 * `BookCover` renders this inside its image element, so the absolute box is
 * measured against the artwork, never the outer frame / template. All insets
 * are PERCENTAGES OF THE COVER, so the badge keeps its proportional inset at
 * any cover size. Place it as `<BookCover overlay={<BookCoverBadge>…</BookCoverBadge>} />`.
 */
export function BookCoverBadge({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return <span className={cn("book-badge", className)}>{children}</span>;
}
