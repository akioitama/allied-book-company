"""API-level test of the cover-import dashboard (no real books are touched).

Exercises the HTTP surface against the real Supabase project:

    python -m scripts.test_cover_import_api

* wrong password -> 401, correct password -> signed token
* upload of the client's real CSV is parsed and stored as a *preview* job
* explicit start runs the job through the real amazon.com lookups
* progress, items, review action validation and the CSV report all answer

Two modes:

    python -m scripts.test_cover_import_api                       # safe: no book is written
    python -m scripts.test_cover_import_api path/to/rows.csv      # end-to-end on those rows

Without a file, every CODE is prefixed with `ZTEST-` so the runner reports "No
inventory record carries CODE ..." (Failed) while upload → start → progress →
review → report are still exercised for real. With a file of real inventory
rows, the verified ones really update `books.cover_image_url` — that is the
5–10 book test the runbook asks for.
"""

from __future__ import annotations

import io
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services.cover_import.sheet import parse_upload  # noqa: E402

CSV = Path(
    r"c:\Users\LENOVO\Downloads\WEBSITE LIST 04-11-2026-Sheet1,WEBSITE LIST 04-11-2026-Sheet2"
    r"\WEBSITE LIST 04-11-2026-Sheet1.csv"
)


def build_test_csv(limit: int) -> bytes:
    """First `limit` usable rows, with CODE and the job's writes neutralised."""
    sheet = parse_upload(CSV.name, CSV.read_bytes())
    header = (
        "CATEGORY,SUBJECT,CODE,ISBN,AUTHOR,TITLE,BINDING,YEAR,PUBLISHERS,CUR,"
        "LIST PRICE,CONVERSION,QTY,WEB LINK"
    )
    lines = [header]
    for row in sheet.rows:
        if len(lines) > limit:
            break
        v = row.values
        if not v.get("ISBN") or not v.get("TITLE") or "amazon.com" not in v.get("WEB LINK", ""):
            continue
        cells = [
            v.get("CATEGORY", ""),
            v.get("SUBJECT", ""),
            f"ZTEST-{v.get('CODE', '')}",  # never matches a real book
            v.get("ISBN", ""),
            v.get("AUTHOR", ""),
            v.get("TITLE", ""),
            v.get("BINDING", ""),
            v.get("YEAR", ""),
            v.get("PUBLISHERS", ""),
            v.get("CUR", ""),
            v.get("LIST PRICE", ""),
            v.get("CONVERSION", ""),
            v.get("QTY", ""),
            "https://www.amazon.com/",
        ]
        quoted = ['"' + c.replace('"', '""') + '"' for c in cells]
        lines.append(",".join(quoted))
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def main() -> int:
    if not settings.admin_password:
        print("Set ADMIN_PASSWORD in backend/.env first")
        return 2
    # Optional first argument: a small CSV of REAL inventory rows. With it the
    # run really updates those books (that is the end-to-end test); without it
    # the codes are prefixed with ZTEST- so no real row is touched.
    real_file = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    api = f"/admin/cover-import"
    with TestClient(app) as client:
        bad = client.post(f"{api}/auth", json={"password": "definitely-wrong"})
        print("wrong password ->", bad.status_code)
        auth = client.post(f"{api}/auth", json={"password": settings.admin_password})
        print("login ->", auth.status_code)
        token = auth.json()["token"]
        headers = {"X-Admin-Token": token}

        no_token = client.get(f"{api}/jobs")
        print("no token ->", no_token.status_code)

        payload = real_file.read_bytes() if real_file else build_test_csv(limit=4)
        created = client.post(
            f"{api}/jobs",
            headers=headers,
            files={"file": ("test-rows.csv", io.BytesIO(payload), "text/csv")},
            data={"label": "API smoke test"},
        )
        print("upload ->", created.status_code, created.json().get("detail", ""))
        created.raise_for_status()
        job = created.json()
        job_id = job["id"]
        print("job", job_id, "status", job["status"], "rows", job["total"])

        preview = client.get(f"{api}/jobs/{job_id}/items", headers=headers, params={"limit": 4})
        for item in preview.json()["items"]:
            print(
                " preview:",
                item["code"],
                item["isbn"],
                (item["title"] or "")[:40],
                "|",
                item["status"],
                "|",
                (item["stage_detail"] or "")[:60],
            )

        started = client.post(f"{api}/jobs/{job_id}/start", headers=headers)
        print("start ->", started.status_code)

        deadline = time.time() + 240
        while time.time() < deadline:
            current = client.get(f"{api}/jobs/{job_id}", headers=headers).json()
            if current["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(5)
        print("final job:", current["status"], current.get("counts"))
    if current.get("counts", {}).get("Database Updated"):
        for row in items.get("items", []):
            if row.get("status") == "Database Updated":
                print(" updated cover URL:", row.get("new_cover_url"))

        items = client.get(
            f"{api}/jobs/{job_id}/items", headers=headers, params={"limit": 10}
        ).json()
        for item in items["items"]:
            print(
                " item:",
                item["status"],
                "|",
                (item["product_title"] or "")[:40],
                "| isbn",
                item["product_isbn"],
                "|",
                (item["error_message"] or item["review_reason"] or "")[:90],
            )
            review = client.post(
                f"{api}/items/{item['id']}/review", headers=headers, json={"action": "skip"}
            )
            print("   skip ->", review.status_code, review.json().get("status"))

        report = client.get(f"{api}/jobs/{job_id}/report.csv", headers=headers)
        print("report ->", report.status_code, len(report.content), "bytes")
        first_lines = report.content.decode("utf-8-sig").splitlines()[:3]
        for line in first_lines:
            print("  ", line[:150])
        return 0


if __name__ == "__main__":
    sys.exit(main())
