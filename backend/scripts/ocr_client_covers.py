"""Phase 1: inspect and OCR every client-supplied cover image.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.ocr_client_covers

Read-only with respect to production, and read-only with respect to the client's
folder (images are opened, never written, moved or renamed).

For every image it records:
  * readability (decodes, format, dimensions, orientation) - corrupted files are
    flagged, not skipped silently;
  * the OCR text with per-line confidence (RapidOCR / PaddleOCR models, offline);
  * ISBN candidates printed in the text.

Output: `docs/.client-image-ocr.json` (checkpointed; `--resume` reuses it).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
INCOMING = ROOT / "client-covers-incoming"
OUT = ROOT / "docs" / ".client-image-ocr.json"
SUPPORTED = {".jpg", ".jpeg", ".png", ".webp"}

# OCR line confidence below this is treated as "unreadable" evidence.
MIN_TEXT_CONFIDENCE = 0.55


def isbn_candidates(lines: list[dict[str, Any]]) -> list[str]:
    """ISBN-10/13 patterns printed anywhere in the OCR text (labels included)."""
    found: list[str] = []
    for line in lines:
        text = line["text"]
        for raw in re.findall(r"(?:97[89][\d\s\-]{10,20}\d)", text):
            digits = re.sub(r"[^0-9]", "", raw)
            if len(digits) == 13:
                found.append(digits)
        for raw in re.findall(r"(?<![\d])([\d][\d\s\-]{8,14}[\dXx])(?![\d])", text):
            digits = re.sub(r"[^0-9Xx]", "", raw).upper()
            if len(digits) == 10:
                found.append(digits)
    seen: list[str] = []
    for value in found:
        if value not in seen:
            seen.append(value)
    return seen


def ocr_image(engine, path: Path) -> dict[str, Any]:
    record: dict[str, Any] = {
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "readable": False,
        "format": "",
        "width": 0,
        "height": 0,
        "orientation": "",
        "lines": [],
        "error": "",
    }
    try:
        with Image.open(path) as probe:
            probe.load()
            fmt = (probe.format or "").upper()
            width, height = probe.size
            try:
                exif_orientation = int((probe.getexif() or {}).get(274, 0) or 0)
            except Exception:  # noqa: BLE001
                exif_orientation = 0
        record.update(readable=True, format=fmt, width=width, height=height)
        record["orientation"] = (
            "portrait" if height > width else ("landscape" if width > height else "square")
        )
        record["exif_orientation"] = exif_orientation
    except Exception as exc:  # noqa: BLE001 - a corrupt file is a finding
        record["error"] = f"{type(exc).__name__}: {exc}"
        return record

    # OCR the pixels; apply EXIF rotation first so sideways photos still read.
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        result, _ = engine(img)
    lines = []
    for box, text, score in result or []:
        clean = str(text).strip()
        if not clean:
            continue
        lines.append(
            {
                "text": clean,
                "confidence": round(float(score), 3),
                "top": round(min(point[1] for point in box), 1),
                "left": round(min(point[0] for point in box), 1),
            }
        )
    lines.sort(key=lambda line: (line["top"], line["left"]))
    record["lines"] = lines
    record["isbn_candidates"] = isbn_candidates(lines)
    record["strong_lines"] = sum(1 for line in lines if line["confidence"] >= MIN_TEXT_CONFIDENCE)
    record["mean_confidence"] = (
        round(sum(line["confidence"] for line in lines) / len(lines), 3) if lines else 0.0
    )
    return record


def main(args: argparse.Namespace) -> int:
    if not INCOMING.exists():
        print(f"folder not found: {INCOMING}")
        return 2
    files = sorted(
        path for path in INCOMING.iterdir() if path.is_file() and path.suffix.lower() in SUPPORTED
    )
    print(f"images found: {len(files)}")

    state: dict[str, Any] = {}
    if OUT.exists() and args.resume:
        state = json.loads(OUT.read_text(encoding="utf-8")).get("images", {})
        print(f"resuming with {len(state)} already processed")

    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()
    started = time.time()
    for index, path in enumerate(files, 1):
        if args.resume and path.name in state:
            continue
        record = ocr_image(engine, path)
        state[path.name] = record
        # OCR text can contain non-Latin script (Urdu/Arabic titles); the Windows
        # console is cp1252, so strip anything it cannot print rather than crash.
        preview = " / ".join(line["text"] for line in record["lines"][:3])
        preview = preview.encode("ascii", "replace").decode("ascii")
        print(
            f"  [{index}/{len(files)}] {path.name[-22:]:22s} {len(record['lines']):2d} lines  {preview[:64]}",
            flush=True,
        )
        if index % args.checkpoint_every == 0 or index == len(files):
            OUT.write_text(json.dumps({"images": state}, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"  checkpoint ({len(state)})", flush=True)

    OUT.write_text(json.dumps({"images": state}, indent=1, ensure_ascii=False), encoding="utf-8")
    readable = sum(1 for r in state.values() if r["readable"])
    with_text = sum(1 for r in state.values() if r.get("strong_lines", 0) > 0)
    by_sha: dict[str, list[str]] = {}
    for name, record in state.items():
        by_sha.setdefault(record["sha256"], []).append(name)
    dupes = {key: names for key, names in by_sha.items() if len(names) > 1}
    print(f"\nelapsed {time.time() - started:.0f}s")
    print(f"readable      : {readable}/{len(state)}")
    print(f"with OCR text : {with_text}")
    print(f"exact duplicate groups (identical bytes): {len(dupes)}")
    for names in dupes.values():
        print("   ", names)
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--checkpoint-every", type=int, default=20)
    raise SystemExit(main(parser.parse_args()))


