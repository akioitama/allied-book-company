"""Inspect a stored cover: dimensions, EXIF and colour stats.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.inspect_cover <url-or-book-id>

Read-only. Used to tell a real cover photo apart from a generated placeholder
and to see whether an existing cover is already the right artwork.
"""

from __future__ import annotations

import asyncio
import io
import sys

import httpx
from PIL import Image

from app.core.config import settings


async def main(target: str) -> int:
    url = target
    if not target.startswith("http"):
        url = (
            f"{settings.supabase_url.rstrip('/')}/storage/v1/object/public/"
            f"book-covers/{target}.jpg"
        )
    print(f"url      : {url}")
    async with httpx.AsyncClient(timeout=40) as client:
        res = await client.get(url)
    if res.status_code != 200:
        print(f"HTTP {res.status_code} — cannot inspect")
        return 1

    raw = res.content
    print(f"bytes    : {len(raw)}")
    with Image.open(io.BytesIO(raw)) as img:
        print(f"size     : {img.size[0]}x{img.size[1]}")
        print(f"mode     : {img.mode}")
        try:
            exif = dict(img.getexif())
        except Exception:  # noqa: BLE001
            exif = {}
        print(f"exif     : {exif or 'none'}")

        small = img.convert("RGB").resize((64, 64))
        pixels = list(small.getdata())
        uniq = len(set(pixels))
        avg = tuple(sum(p[i] for p in pixels) // len(pixels) for i in range(3))
        print(f"unique   : {uniq} of {len(pixels)} colours")
        print(f"avg RGB  : {avg}")
        print(
            "\nverdict  : "
            + (
                "looks like a real cover (varied colours, real dimensions)"
                if uniq > 500 and len(raw) > 20000
                else "looks like a placeholder / flat graphic"
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")))
