"""Local half of a Codex desktop sync. No network client or account credentials."""
import json
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path

import agentvault as av


def begin():
    root = av.VAULT / ".tmp"
    root.mkdir(exist_ok=True)
    run = uuid.uuid4().hex
    (root / run).mkdir(mode=0o700)
    state = av.read_json(av.VAULT / "index/cloud-sync.json", {})
    since = state.get("since", int(time.time()) - 7 * 86400)
    av.write_json(root / run / "start.json", {"since": since})
    return {"run": run, "since": since}


def sid(cid):
    return av.digest("desktop-thread\0chatgpt\0" + cid)[:24]


def plan(folder, limit=16):
    since = av.read_json(folder / "start.json")["since"]
    catalogue = av.load_catalogue()
    waiting = {}
    for cid, stamp in av.read_json(folder / "list.json"):
        if not isinstance(cid, str) or not cid or not isinstance(stamp, (float, int)) or stamp < since:
            continue
        if catalogue.get(sid(cid), {}).get("chat_updated", "") < av.utc(stamp):
            waiting[cid] = max(stamp, waiting.get(cid, 0))
    previous = av.read_json(av.VAULT / "index/cloud-sync.json", {})
    retry = previous.get("failed_ids", [])
    ids = sorted(waiting, key=lambda cid: (sid(cid) in retry, -waiting[cid]))[:limit]
    av.write_json(folder / "plan.json", {"ids": ids, "count": len(waiting)})
    return {"ids": ids, "waiting": len(waiting)}


def finish(folder):
    state = av.VAULT / "index/cloud-sync.json"
    catalogue_path = av.VAULT / "raw/catalogue.json"
    catalogue = av.load_catalogue()
    job = av.read_json(folder / "plan.json")
    since = av.read_json(folder / "start.json")["since"]
    failed, saved, other = {}, [], []
    for n, cid in enumerate(job["ids"]):
        try:
            pages = av.read_json(folder / f"{n}.json")
            if not pages or pages[0]["thread"]["id"] != cid or pages[0]["thread"]["kind"] != "chatgpt":
                raise ValueError("Missing or mismatched thread")
            if not av.utc(pages[0]["thread"].get("updatedAt")):
                raise ValueError("Missing timestamp")
            result = av.import_thread(pages, batch=catalogue)
            saved.append(result["source_id"])
        except (KeyError, ValueError, TypeError, IndexError) as exc:
            failed[sid(cid)] = type(exc).__name__
    if saved:
        av.write_json(catalogue_path, catalogue)
        other = av.collect(auto_backup=False).get("errors", [])
        av.require_indexed(av.read_json(catalogue_path), saved)
    snapshots = [r for r in catalogue.values() if r["tool"] == "desktop-snapshot"]
    summary = {"since": since, "checked_at": av.now(), "saved": len(saved),
               "failed": len(failed), "failed_ids": list(failed),
               "pending": job["count"] - len(job["ids"]), "snapshots": len(snapshots),
               "truncated": sum(r.get("truncated", 0) for r in snapshots)}
    av.write_json(state, summary)
    status = av.read_json(av.VAULT / "index/status.json", {})
    if status:
        av.status_write(status)
    # Trouble with another source: these chats are saved, and STATUS.md has the details.
    return {**{k: v for k, v in summary.items() if k != "failed_ids"}, **({"other_problems": len(other)} if other else {})}


def main():
    os.umask(0o077)
    action = sys.argv[1]
    if action == "begin":
        return begin()
    run = sys.argv[2]
    if not re.fullmatch("[a-f0-9]{32}", run):
        raise ValueError("Invalid run")
    folder = av.VAULT / ".tmp" / run
    if folder.is_symlink() or not (folder / "start.json").is_file():
        raise ValueError("Unknown run")
    if action == "plan":
        return plan(folder)
    if action == "finish":
        with av.lock():
            result = finish(folder)
        shutil.rmtree(folder)
        return result
    raise ValueError("Unknown action")


if __name__ == "__main__":
    print(json.dumps(main()))
