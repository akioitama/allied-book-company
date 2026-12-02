"""Validate a downloaded cover before it can be uploaded.

Reuses `cover_pipeline.validate_image` (magic bytes, provider stubs, minimum
size) and adds the checks a marketplace cover needs:

* it must decode as an image (Pillow) and be at least 150x200 px — covers are
  portrait; thin banners, logos and screenshots are rejected;
* the aspect ratio must look like a book cover (0.45–1.05), so stretched or
  cropped thumbnails are refused rather than uploaded;
* the average brightness must not be near-white/near-black — Amazon's
  "no image" tile and blocking graphics are flat placeholders.

Returns a `CoverImage` with the exact bytes to upload (never re-encoded, so the
original aspect ratio and artwork are preserved), plus the metadata the review
screen shows.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageStat

from app.services.cover_pipeline import validate_image

logger = logging.getLogger(__name__)

MIN_WIDTH = 150
MIN_HEIGHT = 200
MAX_WIDTH = 4000
MAX_HEIGHT = 6000
MIN_ASPECT = 0.45   # width / height — very wide images are banners
MAX_ASPECT = 1.05   # width / height — very tall images are strips
MIN_TEMPERATURE = 0.06
MAX_TEMPERATURE = 0.985


class ImageRejected(ValueError):
    """The downloaded file is not a usable cover."""


@dataclass
class CoverImage:
    data: bytes
    content_type: str
    width: int
    height: int
    temperature: float

    @property
    def aspect(self) -> float:
        return round(self.width / self.height, 3) if self.height else 0.0

    @property
    def bytes(self) -> int:
        return len(self.data)


def _temperature(img: Image.Image) -> float:
    """Average brightness in 0..1 (a flat white tile is ~1.0)."""
    stats = ImageStat.Stat(img.convert("L"))
    return round(stats.mean[0] / 255.0, 4) if stats.mean else 0.0


def validate_cover(data: bytes, source_url: str = "") -> CoverImage:
    """Return a `CoverImage` or raise `ImageRejected` with a human reason."""
    if not data:
        raise ImageRejected("The image download was empty")
    content_type = validate_image(data, source_url)
    if not content_type:
        raise ImageRejected(
            "The downloaded file is not a usable image (tiny file, unsupported "
            "format, or a marketplace placeholder)"
        )

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            width, height = img.size
            temperature = _temperature(img)
            fmt = (img.format or "").upper()
    except Exception as exc:  # noqa: BLE001 — any decoder error means reject
        raise ImageRejected(f"The image could not be decoded ({exc.__class__.__name__})") from exc

    if fmt not in {"JPEG", "PNG", "WEBP"}:
        raise ImageRejected(f"Unsupported image format {fmt or 'unknown'} (need JPG, PNG or WebP)")
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        raise ImageRejected(
            f"The image is too small ({width}x{height}px — need at least "
            f"{MIN_WIDTH}x{MIN_HEIGHT}px)"
        )
    if width > MAX_WIDTH or height > MAX_HEIGHT:
        raise ImageRejected(f"The image is unexpectedly large ({width}x{height}px)")
    aspect = width / height
    if not (MIN_ASPECT <= aspect <= MAX_ASPECT):
        raise ImageRejected(
            f"The image is not cover-shaped ({width}x{height}px, ratio {aspect:.2f})"
        )
    if temperature <= MIN_TEMPERATURE or temperature >= MAX_TEMPERATURE:
        raise ImageRejected(
            "The image looks like a blank placeholder (no artwork detected)"
        )

    return CoverImage(
        data=data,
        content_type=content_type,
        width=width,
        height=height,
        temperature=temperature,
    )


def image_average_temperature(data: bytes) -> Optional[float]:
    """Brightness of already-stored bytes (used by tests and diagnostics)."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            return _temperature(img)
    except Exception:  # noqa: BLE001
        return None
