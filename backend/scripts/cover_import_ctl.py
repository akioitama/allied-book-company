"""Small HTTP helper for the running API (upload / start / status / report).

    python -m scripts.cover_import_ctl upload <csv> [--delay 4] [--skip-domains amazon.co.uk] [--all]
    python -m scripts.cover_import_ctl start <job> [--resume]
    python -m scripts.cover_import_ctl status <job>
    python -m scripts.cover_import_ctl report <job>  (> report.csv)
    python -m scripts.cover_import_ctl list
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

API = "http://127.0.0.1:8000/admin/cover-import"


def password() -> str:
    env = Path(__file__).resolve().parents[1] / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
        if line.strip().startswith("ADMIN_PASSWORD="):
            return line.split("=", 1)[1].strip()
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["upload", "start", "status", "report", "list", "pause"])
    parser.add_argument("target", nargs="?", default="")
    parser.add_argument("--delay", type=float, default=4.0)
    parser.add_argument("--skip-domains", default="amazon.co.uk")
    parser.add_argument("--all-rows", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--label", default="")
    args = parser.parse_args()

    with httpx.Client(timeout=300) as client:
        token = client.post(f"{API}/auth", json={"password": password()}).json()["token"]
        h = {"X-Admin-Token": token}

        if args.action == "upload":
            path = Path(args.target)
            res = client.post(
                f"{API}/jobs",
                headers=h,
                files={"file": (path.name, path.read_bytes(), "text/csv")},
                data={
                    "label": args.label or path.name,
                    "request_delay": str(args.delay),
                    "only_missing_amazon": "false" if args.all_rows else "true",
                    "skipped_domains": args.skip_domains,
                },
            )
            print(res.status_code, res.text[:400] if res.status_code != 200 else "")
            if res.status_code == 200:
                job = res.json()
                print("job", job["id"], job["status"], job["total"], "rows", job["params"])
        elif args.action == "start":
            q = "?resume=true" if args.resume else ""
            res = client.post(f"{API}/jobs/{args.target}/start{q}", headers=h)
            print(res.status_code, res.json().get("status") if res.status_code == 200 else res.text[:300])
        elif args.action == "pause":
            res = client.post(f"{API}/jobs/{args.target}/pause", headers=h)
            print(res.status_code, res.json().get("status") if res.status_code == 200 else res.text[:300])
        elif args.action == "status":
            job = client.get(f"{API}/jobs/{args.target}", headers=h).json()
            counts = job.get("counts") or {}
            print(job["status"], f"{counts.get('done', 0)}/{job['total']}", {k: v for k, v in counts.items() if v})
            items = client.get(f"{API}/jobs/{args.target}/items", headers=h, params={"limit": 20}).json()["items"]
            for item in items:
                print(f"  {item['code']:8s} {item['status']:22s} {(item['stage_detail'] or '')[:70]}")
        elif args.action == "report":
            res = client.get(f"{API}/jobs/{args.target}/report.csv", headers=h)
            sys.stdout.buffer.write(res.content)
        elif args.action == "list":
            for job in client.get(f"{API}/jobs", headers=h, params={"limit": 10}).json()["jobs"]:
                print(job["id"][:8], job["status"], job["processed"], "/", job["total"], job["label"][:40])
    return 0


if __name__ == "__main__":
    sys.exit(main())
