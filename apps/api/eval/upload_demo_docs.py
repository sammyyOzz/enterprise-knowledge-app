"""
Upload the demo documents through the real API and wait until they are indexed.

    uv run --package api python apps/api/eval/upload_demo_docs.py \
        --email admin@example.com --password 'change-me-please-123'

It signs in like a browser would (session cookie), uploads every file in eval/demo_docs, then
polls until each one is Ready or Failed. Because it goes through the whole stack (API, storage,
queue, worker, parsing, chunking, embedding), it is also a good smoke test after any change.
Safe to re-run: files that are already indexed are reported as duplicates.
"""

import argparse
import sys
import time
from pathlib import Path

import httpx

DOCS = Path(__file__).parent / "demo_docs"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--workspace", help="workspace ID (default: your first workspace)")
    parser.add_argument("--timeout", type=int, default=300, help="seconds to wait for indexing")
    args = parser.parse_args()

    files = sorted(p for p in DOCS.iterdir() if p.is_file())
    if not files:
        print(f"No files in {DOCS}. Run generate_demo_docs.py first.")
        return 1

    with httpx.Client(base_url=args.api, timeout=60) as client:
        try:
            login = client.post("/auth/login", json={"email": args.email, "password": args.password})
        except httpx.HTTPError as exc:
            print(f"Can't reach the API at {args.api}: {exc}")
            return 1
        if login.status_code != 200:
            print(f"Sign-in failed ({login.status_code}): {login.json().get('detail', login.text)}")
            return 1
        workspaces = login.json()["workspaces"]
        workspace_id = args.workspace or workspaces[0]["id"]
        if workspace_id not in {w["id"] for w in workspaces}:
            print("That workspace isn't one of yours:", [w["id"] for w in workspaces])
            return 1
        print(f"Signed in. Workspace {workspace_id}\n")

        for path in files:
            response = client.post(
                "/documents/upload",
                data={"workspace_id": workspace_id},
                files={"file": (path.name, path.read_bytes())},
            )
            if response.status_code in (200, 202):
                body = response.json()
                print(f"  {path.name:30} {body['outcome']}")
            else:
                print(f"  {path.name:30} FAILED {response.status_code}: {response.json().get('detail', response.text)}")

        print("\nWaiting for indexing", end="", flush=True)
        deadline = time.time() + args.timeout
        while True:
            docs = client.get("/documents", params={"workspace_id": workspace_id, "limit": 200}).json()
            states = {d["filename"]: d["status"] for d in docs}
            pending = [n for n, s in states.items() if s in ("pending", "processing")]
            if not pending or time.time() > deadline:
                break
            print(".", end="", flush=True)
            time.sleep(3)
        print()

        ours = {p.name for p in files}
        failed = False
        for name in sorted(ours):
            status = states.get(name, "missing")
            failed |= status != "ready"
            print(f"  {name:30} {status}")

        if failed:
            print("\nNot everything is Ready. Check the worker log (docker compose logs worker).")
            return 1
        print(f"\nAll {len(ours)} documents are ready. Next:")
        print(f"  python -m api.evaluation.run retrieval --workspace {workspace_id} --label baseline")
        return 0


if __name__ == "__main__":
    sys.exit(main())