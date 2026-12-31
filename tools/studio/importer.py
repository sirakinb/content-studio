"""Opt-in import from local folders: preview first, then apply exactly what was previewed."""
from __future__ import annotations

import fnmatch
import os
from collections import defaultdict

from .media import ROLES, Media
from .privacy import PERSONAL, scan_text
from .util import StudioError, human, read, read_json, sha256_file, sha256_json, stamp, write, write_json

NEVER = [".env*", "*.pem", "*.key", "*.p12", "id_rsa*", "auth*.json", "credentials*", "*cookie*", "*.sqlite*", "*.db",
         "*session*.jsonl", ".DS_Store", "*.pyc"]
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".cache", "cache", "frames"}
TEXT = {".md", ".txt", ".json", ".jsonl", ".csv", ".srt", ".ass", ".py", ".sh", ".yaml", ".yml", ".html", ".css", ".js", ".ts"}


def preview(records, plan_file):
    """Read only the allowlisted groups. Returns a report and the exact actions."""
    spec = read_json(plan_file)
    known = {m["sha256"]: m["id"] for m in Media(records, store=object()).all()}
    seen, actions, groups = {}, [], []
    for g in spec["groups"]:
        root = os.path.realpath(os.path.expanduser(g["root"]))
        row = {"name": g["name"], "counts": defaultdict(int), "bytes": 0, "notes": defaultdict(int)}
        groups.append(row)
        if not os.path.isdir(root):
            row["counts"]["root not found"] += 1
            continue
        to = g["to"]
        media_role = to[6:] if to.startswith("media:") else None
        if media_role and media_role not in ROLES:
            raise StudioError(f"{g['name']}: unknown media role {media_role}")
        if g.get("piece") and g["piece"] not in {x[1] for x in records.pieces()}:
            raise StudioError(f"{g['name']}: there is no piece called {g['piece']} yet. Create it before importing.")
        for folder, dirs, names in os.walk(root, followlinks=False):
            for d in list(dirs):
                if os.path.islink(os.path.join(folder, d)):
                    row["counts"]["nested link skipped"] += 1
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(folder, d)))
            for n in sorted(names):
                path = os.path.join(folder, n)
                rel = os.path.relpath(path, root)
                if not any(fnmatch.fnmatch(rel, x) or fnmatch.fnmatch(n, x) for x in g.get("include") or []):
                    continue
                if any(fnmatch.fnmatch(rel, x) or fnmatch.fnmatch(n, x) for x in g.get("exclude") or []):
                    row["counts"]["excluded"] += 1
                    continue
                if any(fnmatch.fnmatch(n.lower(), x.lower()) for x in NEVER):
                    row["counts"]["private file type, never imported"] += 1
                    continue
                if os.path.islink(path) and not os.path.realpath(path).startswith(root + os.sep):
                    row["counts"]["nested link skipped"] += 1
                    continue
                if not os.path.exists(path):
                    row["counts"]["broken link"] += 1
                    continue
                size = os.path.getsize(path)
                sha = sha256_file(path)
                act = {"group": g["name"], "rel": rel, "path": os.path.realpath(path), "sha256": sha, "size": size}
                if media_role:
                    act.update(kind="media", role=media_role, licence=g.get("licence"), piece=g.get("piece"))
                    if sha in known:
                        row["counts"]["already stored"] += 1
                        continue
                else:
                    if os.path.splitext(n)[1].lower() not in TEXT:
                        row["counts"]["not a text record"] += 1
                        continue
                    try:
                        text = read(path)
                    except UnicodeDecodeError:
                        row["counts"]["not readable as text, skipped"] += 1
                        continue
                    if scan_text(text):
                        row["counts"]["blocked, looks like a credential or signed link"] += 1
                        continue
                    for kind, _ in scan_text(text, personal=True):
                        if kind in PERSONAL:
                            row["notes"][kind] += 1
                    dest = os.path.normpath(os.path.join(to, rel))
                    if dest.startswith("..") or os.path.isabs(dest):
                        raise StudioError(f"{g['name']}: destination leaves the records folder")
                    act.update(kind="text", dest=dest)
                    there = records.path(dest)
                    if os.path.exists(there):
                        same = sha256_file(there) == sha
                        row["counts"]["already imported" if same else "conflict, both kept"] += 1
                        if same:
                            continue
                        base, ext = os.path.splitext(dest)
                        act["dest"] = f"{base}.import-{sha[:8]}{ext}"
                if sha in seen and media_role:
                    row["counts"]["duplicate content"] += 1
                    continue
                seen[sha] = rel
                row["counts"]["to import"] += 1
                row["bytes"] += size
                actions.append(act)
    code = sha256_json([[a["group"], a["rel"], a["sha256"], a.get("dest") or a.get("role")] for a in actions])[:12]
    detail = records.local(f"import-{code}.json")
    write_json(detail, {"code": code, "made": stamp(), "actions": actions})
    return {"code": code, "groups": groups, "count": len(actions), "bytes": sum(a["size"] for a in actions), "detail": detail}


def apply(records, plan_file, code, media=None, say=print):
    """Import only if the files still match the preview the creator approved."""
    now_ = preview(records, plan_file)
    if now_["code"] != code:
        done = read_json(records.path("imports", f"{code}.json"), default={"none": 1})
        if "files" in done and not now_["count"]:
            return {"done": 0, "failed": [], "already": True}
        raise StudioError(f"The files changed since that preview (it was {code}, now {now_['code']}). Look at the new preview first.", 3)
    media = media or Media(records)
    files, failed = [], []
    for a in read_json(now_["detail"])["actions"]:
        try:
            if sha256_file(a["path"]) != a["sha256"]:
                raise StudioError("changed during import")
            if a["kind"] == "media":
                rec, how = media.add(a["path"], a["role"], piece=a.get("piece"), source=f"import {a['group']}", licence=a["licence"])
                where = rec["id"]
            else:
                write(records.path(a["dest"]), read(a["path"]))
                where = a["dest"]
                if sha256_file(records.path(where)) != a["sha256"]:
                    raise StudioError("the copy doesn't match the original")
            files.append({"group": a["group"], "from": a["rel"], "to": where, "sha256": a["sha256"], "size": a["size"]})
        except (StudioError, OSError, UnicodeDecodeError) as e:
            failed.append({"group": a["group"], "from": a["rel"], "why": str(e)})
    write_json(records.path("imports", f"{code}.json"), {"code": code, "at": stamp(), "files": files, "failed": failed})
    return {"done": len(files), "failed": failed, "already": False}


def show(report):
    out = [f"{report['count']} files, {human(report['bytes'])}. Preview code: {report['code']}", ""]
    for g in report["groups"]:
        out.append(f"{g['name']}: {human(g['bytes'])}")
        out += [f"  {k}: {v}" for k, v in sorted(g["counts"].items())]
        out += [f"  note, contains {k}: {v} lines" for k, v in sorted(g["notes"].items())]
    return "\n".join(out)
