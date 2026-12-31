"""Find older imported work by its original folder, and put that folder back together when an edit needs it."""
from __future__ import annotations

import os
import shutil
from concurrent.futures import ThreadPoolExecutor

from .util import StudioError, read_json, sha256_file


def receipts(records):
    folder = records.path("imports")
    names = [n for n in os.listdir(folder) if n.endswith(".json")] if os.path.isdir(folder) else []
    return sorted((read_json(os.path.join(folder, n)) for n in names), key=lambda d: d.get("at") or "")


def groups(records):
    """{group: {original path inside the folder: file}}. A file shared by several folders is listed in each of them."""
    by_sha = {}
    folder = records.path("media")
    for n in os.listdir(folder) if os.path.isdir(folder) else []:
        if n.endswith(".json"):
            m = read_json(os.path.join(folder, n))
            by_sha[m["sha256"]] = m
    latest = {}
    for d in receipts(records):
        for x in d.get("files", []) + d.get("same", []):
            latest[x["group"], x["from"]] = x                    # a later import of the same path replaces the earlier one
    out = {}
    for (group, rel), x in latest.items():
        name, _, label = group.partition(": ")
        rec = by_sha.get(x["sha256"])
        item = {"sha256": x["sha256"], "size": x["size"], "media": rec["id"] if rec else None,
                "role": rec["role"] if rec else "text", "text": None if rec else x.get("to")}
        files = out.setdefault(name, {})
        if rel in files and files[rel]["sha256"] != x["sha256"]:
            rel = os.path.join(label or "other", rel)            # two source folders used the same name for different files
        files[rel] = item
    return out


def find(records, words):
    words = (words or "").lower().split()
    return {g: f for g, f in sorted(groups(records).items()) if all(w in g.lower() for w in words)}


def private_groups(records):
    """{group: [its file lists]}. The records hold no names from these, only where each list is stored."""
    out = {}
    for d in receipts(records):
        for x in d.get("private", []):
            rows = out.setdefault(x["group"], [])
            if x["list"] not in [r["list"] for r in rows]:
                rows.append(x)
    return out


def _private_files(records, media, group):
    """Read a private group's file lists from private storage. A later list replaces the same path in an earlier one."""
    by_sha = {m["sha256"]: m["id"] for m in media.all()}
    files = {}
    for x in private_groups(records).get(group, []):
        for f in read_json(media.get(x["list"]))["files"]:
            files[f["path"]] = {"sha256": f["sha256"], "size": f["size"], "media": by_sha[f["sha256"]]}
    return files


def rebuild(records, media, group, to, say=print, private=False):
    """Copy one group into a folder with its original layout. Never replaces a different file."""
    if group in private_groups(records):
        if not private:
            raise StudioError(f"{group} is private. Open it only when the creator asks for it by name, and add --private.")
        files = _private_files(records, media, group)
    else:
        files = groups(records).get(group)
    if not files:
        near = list(find(records, group))[:8]
        raise StudioError(f"There's no imported folder called {group}." + (f" Did you mean: {', '.join(near)}?" if near else " Run ./studio library to see them."))
    base = os.path.realpath(os.path.expanduser(to))
    if os.path.commonpath([base, os.path.realpath(records.root)]) == os.path.realpath(records.root):
        raise StudioError("Choose a folder outside your records, so the copies aren't saved twice.")
    jobs = []
    for rel, x in files.items():
        path = os.path.realpath(os.path.join(base, rel))
        if os.path.commonpath([base, path]) != base:
            raise StudioError(f"{rel} would land outside the folder you chose.")
        jobs.append((rel, path, x))
    need = sum(x["size"] for _, p, x in jobs if not os.path.exists(p))
    os.makedirs(base, exist_ok=True)
    if shutil.disk_usage(base).free < need:
        raise StudioError("There isn't enough free space in that folder.", 6)
    if any(x["media"] for _, _, x in jobs):
        media.store                                              # ask for the storage key once, before the copies start

    def one(job):
        rel, path, x = job
        try:
            if x["media"]:
                media.get(x["media"], path)
                return rel, "ok"
            source = records.path(x["text"] or "")
            if not x["text"] or not os.path.isfile(source):
                return rel, "missing from the records"
            now = sha256_file(source)
            if os.path.exists(path):
                if sha256_file(path) != now:
                    return rel, "a different file is already there, nothing was replaced"
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                shutil.copyfile(source, path)
            return rel, "ok" if now == x["sha256"] else "edited"
        except (StudioError, OSError) as e:
            return rel, str(e)

    with ThreadPoolExecutor(4) as pool:
        return base, list(pool.map(one, jobs))
