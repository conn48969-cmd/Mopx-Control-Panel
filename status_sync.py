import os
import json
import base64
import sqlite3
import requests
from pathlib import Path
from datetime import datetime, timezone

DB = Path.home() / ".mopx_control_users.db"
OWNER = os.getenv("STATUS_OWNER", "conn48969-cmd")
REPO = os.getenv("STATUS_REPO", "Mopx-Control-Panel")
FILE = os.getenv("STATUS_FILE", "status.json")

def sync_status():
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if not token:
        raise ValueError("GITHUB_TOKEN غير موجود")

    with sqlite3.connect(DB) as db:
        rows = db.execute(
            "SELECT status, COUNT(*) FROM users GROUP BY status"
        ).fetchall()

    counts = dict(rows)
    data = {
        "approved": counts.get("approved", 0),
        "pending": counts.get("pending", 0),
        "blocked": counts.get("blocked", 0),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }

    api = f"https://api.github.com/repos/{OWNER}/{REPO}/contents/{FILE}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }

    old = requests.get(api, headers=headers, timeout=20)
    if old.status_code not in (200, 404):
        raise RuntimeError(f"GitHub GET: {old.status_code}")

    payload = {
        "message": "Update public user statistics",
        "content": base64.b64encode(
            json.dumps(data, ensure_ascii=False, indent=2).encode()
        ).decode()
    }

    if old.status_code == 200:
        payload["sha"] = old.json()["sha"]

    result = requests.put(api, headers=headers, json=payload, timeout=20)
    if not result.ok:
        raise RuntimeError(f"GitHub PUT: {result.status_code} {result.text[:200]}")

    return data
