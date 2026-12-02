"""Upload the stock sheet and run a cover-import job in this process (bulk runs).

    python -m scripts.run_cover_import_job C:/path/to/list.csv \\
        --label "Catalogue cover update" --delay 2.5 \\
        --skip-domains amazon.co.uk --only-missing

The file is sent byte-for-byte unchanged. The job runs inside this script's
FastAPI app (the same code the dashboard uses), so it keeps going until the
job completes or the script is stopped with Ctrl+C — stopping marks the job
`interrupted`, and `--resume <job id>` (or the dashboard's Resume button)
continues from the first Pending row.

    python -m scripts.run_cover_import_job --resume <job id> --delay 2.5
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402

API = "/admin/cover-import"


def _password(explicit: str) -> str:
    if explicit:
        return explicit
    env = Path(__file__).resolve().parents[1] / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("ADMIN_PASSWORD="):
                return line.split("=", 1)[1].strip()
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", nargs="?", type=Path)
    parser.add_argument("--resume", default="", help="job id to continue")
    parser.add_argument("--api", action="store_true", help="talk to the running API instead")
    parser.add_argument("--password", default="")
    parser.add_argument("--label", default="")
    parser.add_argument("--delay", type=float, default=2.5, help="seconds between requests")
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--skip-domains", default="", help="comma-separated, e.g. amazon.co.uk")
    parser.add_argument("--only-missing", action="store_true", default=True)
    parser.add_argument("--all-rows", dest="only_missing", action="store_false")
    parser.add_argument("--preview", action="store_true", help="upload but do not start")
    args = parser.parse_args()

    password = _password(args.password)
    if not password:
        print("ADMIN_PASSWORD missing (pass --password or set it in backend/.env)")
        return 2
    if not args.csv and not args.resume:
        parser.error("give a CSV to upload, or --resume <job id>")

    with TestClient(app) as client:
        token = client.post(f"{API}/auth", json={"password": password}).json()["token"]
        headers = {"X-Admin-Token": token}

        if args.resume:
            job_id = args.resume
            job = client.get(f"{API}/jobs/{job_id}", headers=headers).json()
            print(f"resuming {job_id[:8]} ({job['status']}, {job.get('counts', {}).get('done', 0)}/{job['total']} done)")
            started = client.post(f"{API}/jobs/{job_id}/start?resume=true", headers=headers)
        else:
            created = client.post(
                f"{API}/jobs",
                headers=headers,
                files={"file": (args.csv.name, args.csv.read_bytes(), "text/csv")},
                data={
                    "label": args.label or args.csv.name,
                    "batch_size": str(args.batch_size),
                    "request_delay": str(args.delay),
                    "only_missing_amazon": "true" if args.only_missing else "false",
                    "skipped_domains": args.skip_domains,
                },
            )
            if created.status_code != 200:
                print("upload failed:", created.status_code, created.text[:400])
                return 1
            job = created.json()
            job_id = job["id"]
            print(f"job {job_id}  ({job['status']}, {job['total']} rows)")
            print(f"  params: {job['params']}")
            if args.preview:
                print("preview only — press Start processing in /admin/cover-import")
                return 0
            started = client.post(f"{API}/jobs/{job_id}/start", headers=headers)

        if started.status_code != 200:
            print("start failed:", started.status_code, started.text[:300])
            return 1
        print(f"running {job_id[:8]} — follow it at /admin/cover-import\n", flush=True)

        time.sleep(20)  # let the first batch make progress
        try:
            while True:
                state = client.get(f"{API}/jobs/{job_id}", headers=headers).json()
                counts = state.get("counts") or {}
                print(
                    f"  {state['status']:11s} done {counts.get('done', 0)}/{state['total']}"
                    f" | updated {counts.get('Database Updated', 0)}"
                    f" | review {counts.get('Needs Manual Review', 0)}"
                    f" | not-found {counts.get('Not Found', 0)}"
                    f" | skipped {counts.get('Skipped', 0)}"
                    f" | failed {counts.get('Failed', 0)}",
                    flush=True,
                )
                if state["status"] in {"completed", "failed", "cancelled"}:
                    print("finished:", state["status"])
                    return 0
                time.sleep(60)
        except KeyboardInterrupt:
            client.post(f"{API}/jobs/{job_id}/pause", headers=headers)
            print("\ninterrupted — resume later from /admin/cover-import")
            return 130


if __name__ == "__main__":
    sys.exit(main())
