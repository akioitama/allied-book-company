"""Verify the 'only books that still need a cover' switch and resume behaviour.

    python -m scripts.test_cover_import_resume [rows.csv]

1. Uploads rows with the switch ON; the engine marks every book that already
   holds a marketplace cover as Skipped *before* any request is made.
2. Confirms a paused/cancelled job resumes from the first Pending row.

Reads/writes only the cover-import job tables; `books` is untouched.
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

DEFAULT = Path(__file__).resolve().parent / "fixtures" / "cover-import-test-5.csv"
API = "/admin/cover-import"


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not settings.admin_password:
        print("ADMIN_PASSWORD missing in backend/.env")
        return 2
    with TestClient(app) as client:
        token = client.post(f"{API}/auth", json={"password": settings.admin_password}).json()["token"]
        h = {"X-Admin-Token": token}

        created = client.post(
            f"{API}/jobs",
            headers=h,
            files={"file": (path.name, io.BytesIO(path.read_bytes()), "text/csv")},
            data={"label": "resume check", "only_missing_amazon": "true", "request_delay": "1"},
        )
        created.raise_for_status()
        job = created.json()
        print("job", job["id"][:8], job["status"], job["total"], "only_missing =", job["params"].get("only_missing_amazon"))

        started = client.post(f"{API}/jobs/{job['id']}/start", headers=h)
        print("start ->", started.status_code)

        # Let it finish the batch, then pause like an admin would.
        time.sleep(6)
        paused = client.post(f"{API}/jobs/{job['id']}/pause", headers=h)
        print("pause ->", paused.status_code, paused.json().get("status"))
        time.sleep(1)
        mid = client.get(f"{API}/jobs/{job['id']}", headers=h).json()
        print("after pause:", mid["status"], {k: v for k, v in (mid.get("counts") or {}).items() if v})

        resumed = client.post(f"{API}/jobs/{job['id']}/start?resume=true", headers=h)
        print("resume ->", resumed.status_code)
        deadline = time.time() + 240
        while time.time() < deadline:
            cur = client.get(f"{API}/jobs/{job['id']}", headers=h).json()
            if cur["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(4)
        print("final:", cur["status"], {k: v for k, v in (cur.get("counts") or {}).items() if v})

        items = client.get(f"{API}/jobs/{job['id']}/items", headers=h, params={"limit": 20}).json()["items"]
        for item in items:
            print(f"  {item['code']:8s} {item['status']:22s} {(item['stage_detail'] or '')[:70]}")
        client.post(f"{API}/jobs/{job['id']}/cancel", headers=h)

        # Clean up this test job so the dashboard only shows real runs.
        from app.services.cover_import.store import ITEMS_TABLE, JOBS_TABLE

        store = app.state  # noqa: F841 - keep it simple; use the manager's store
        manager = __import__(
            "app.routers.cover_import", fromlist=["get_manager"]
        ).get_manager()
        manager.store.delete(ITEMS_TABLE, {"job_id": f"eq.{job['id']}"})
        manager.store.delete(JOBS_TABLE, {"id": f"eq.{job['id']}"})
        print("test job removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
