"""Opt-in import from local folders: preview first, then apply exactly what was previewed."""
from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .library import receipts
from .media import ROLES, Media
from .privacy import PERSONAL, scan_text
from .util import StudioError, human, read, read_json, sha256_file, sha256_json, stamp, write_json

NEVER = [".env*", "*.pem", "*.key", "*.p12", "id_rsa*", "auth*.json", "credentials*", "*cookie*", "*.sqlite*", "*.db",
         "*session*.jsonl", ".DS_Store", "*.pyc"]
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".cache", "cache", "frames"}
TEXT = {".md", ".txt", ".json", ".jsonl", ".csv", ".srt", ".ass", ".py", ".sh", ".yaml", ".yml", ".html", ".css", ".js", ".ts"}


def preview(records, plan_file):
    """Read only the allowlisted groups. Returns a report and the exact actions."""
    spec = read_json(plan_file)
    known = {m["sha256"]: m["id"] for m in Media(records, store=object()).all()}
    seen, actions, same, groups = {}, [], [], []
    noted = {(x["group"], x["from"], x["sha256"]) for d in receipts(records) for x in d.get("files", []) + d.get("same", [])}
    for g in spec["groups"]:
        root = os.path.realpath(os.path.expanduser(g["root"]))
        row = {"name": g["name"], "counts": defaultdict(int), "bytes": 0, "notes": defaultdict(int)}
        groups.append(row)
        if not os.path.isdir(root):
            row["counts"]["root not found"] += 1
            continue
        to = g["to"]
        media_role = to[6:] if to.startswith("media:") else None
        private = bool(g.get("private"))
        if private and (not media_role or g.get("piece")):
            raise StudioError(f"{g['name']}: a private group goes to media storage only, for example \"to\": \"media:original\", and can't belong to a piece.")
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
                if private and _looks_secret(path):
                    row["counts"]["blocked, looks like a credential or signed link"] += 1
                    continue
                size = os.path.getsize(path)
                if private and not size:
                    row["counts"]["empty file, skipped"] += 1
                    continue
                sha = sha256_file(path)
                copy = {"group": g["name"], "from": rel, "sha256": sha, "size": size}
                act = {"group": g["name"], "rel": rel, "path": os.path.realpath(path), "sha256": sha, "size": size}
                if private:
                    act["private"] = copy["private"] = True
                if media_role:
                    act.update(kind="media", role=media_role, licence=g.get("licence"), piece=g.get("piece"))
                    if sha in known:
                        row["counts"]["already stored"] += 1
                        same.append(copy)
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
                        if sha256_file(there) == sha:
                            row["counts"]["already imported"] += 1
                            same.append({**copy, "to": dest})
                            continue
                        if _only_line_endings(there, path):
                            row["counts"]["line endings to put right"] += 1
                        else:
                            row["counts"]["conflict, both kept"] += 1
                            base, ext = os.path.splitext(dest)
                            act["dest"] = f"{base}.import-{sha[:8]}{ext}"
                if sha in seen and media_role:
                    row["counts"]["duplicate content"] += 1
                    same.append(copy)
                    continue
                seen[sha] = rel
                row["counts"]["to import"] += 1
                row["bytes"] += size
                actions.append(act)
    # Nothing is sent twice, but where each repeat came from is kept, so its folder can be put back together later.
    same = [x for x in same if (x["group"], x["from"], x["sha256"]) not in noted]
    code = _code(actions, same)
    detail = records.local(f"import-{code}.json")
    write_json(detail, {"code": code, "made": stamp(), "actions": actions, "same": same})
    return {"code": code, "groups": groups, "count": len(actions), "same": len(same), "bytes": sum(a["size"] for a in actions), "detail": detail}


def _looks_secret(path):
    """Only files that are kept as text can be checked. A recording that shows a secret on screen can't be caught here."""
    if os.path.splitext(path)[1].lower() not in TEXT:
        return False
    try:
        return bool(scan_text(read(path)))
    except UnicodeDecodeError:
        return False


def _code(actions, same=()):
    if not actions and same:
        return sha256_json([[x["group"], x["from"], x["sha256"]] for x in same])[:12]
    return sha256_json([[a["group"], a["rel"], a["sha256"], a.get("dest") or a.get("role")] for a in actions])[:12]


def _only_line_endings(there, original):
    """True for a copy that 0.1.2 or earlier saved with converted line endings. That copy may be put right in place."""
    with open(there, "rb") as f, open(original, "rb") as g:
        saved, source = f.read(), g.read()
    return saved != source and saved == source.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _import_text(records, a, sha):
    """Copy byte for byte, and check the copy before it takes its place."""
    dest = records.path(a["dest"])
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".tmp-")
    os.close(fd)
    try:
        shutil.copyfile(a["path"], tmp)
        if sha256_file(tmp) != sha:
            raise StudioError("the copy doesn't match the original")
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
    return a["dest"]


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
    detail = read_json(now_["detail"])
    if any(x.get("private") for x in detail["actions"] + detail["same"]):
        raise StudioError("This plan has private groups. Run the same command with --unattended added.")
    for a in detail["actions"]:
        try:
            if sha256_file(a["path"]) != a["sha256"]:
                raise StudioError("changed during import")
            if a["kind"] == "media":
                rec, how = media.add(a["path"], a["role"], piece=a.get("piece"), source=f"import {a['group']}", licence=a["licence"])
                where = rec["id"]
            else:
                where = _import_text(records, a, a["sha256"])
            files.append({"group": a["group"], "from": a["rel"], "to": where, "sha256": a["sha256"], "size": a["size"]})
        except (StudioError, OSError, UnicodeDecodeError) as e:
            failed.append({"group": a["group"], "from": a["rel"], "why": str(e)})
    write_json(records.path("imports", f"{code}.json"), {"code": code, "at": stamp(), "files": files, "failed": failed,
                                                         "same": detail["same"]})
    return {"done": len(files), "failed": failed, "already": False, "same": len(detail["same"])}


class _Settled(Exception):
    """This file is finished with, for a reason that belongs in the summary."""


def _one(records, media, a, use_current, lock):
    """Import one approved file. Raises _Settled when trying again would not help."""
    if not os.path.isfile(a["path"]):
        raise _Settled("no longer there")
    sha, changed = sha256_file(a["path"]), False
    if sha != a["sha256"]:
        if not use_current:
            raise _Settled("changed after the preview, left out")
        changed = True
        if a.get("private") and _looks_secret(a["path"]):
            raise _Settled("changed after the preview and no longer passes the safety check, left out")
    if a["kind"] == "media":
        # Uploads run side by side. Only the small record that links a piece is written one at a time.
        hidden = {"name": "private file" + os.path.splitext(a["path"])[1].lower(), "private": True} if a.get("private") else {}
        rec, _ = media.add(a["path"], a["role"], source=f"import {a['group']}", licence=a.get("licence"), **hidden)
        if a.get("piece"):
            with lock:
                media.link(a["piece"], a["role"], rec["id"])
        where, sha, size = rec["id"], rec["sha256"], rec["size"]
    else:
        if changed:
            try:
                bad = scan_text(read(a["path"]))
            except UnicodeDecodeError:
                bad = True
            if bad:
                raise _Settled("changed after the preview and no longer passes the safety check, left out")
        there = records.path(a["dest"])
        if os.path.exists(there) and sha256_file(there) != sha and not _only_line_endings(there, a["path"]):
            raise _Settled("a different file is already saved there, nothing was replaced")
        where, size = _import_text(records, a, sha), os.path.getsize(a["path"])
    return {"group": a["group"], "from": a["rel"], "to": where, "sha256": sha, "size": size, **({"changed": True} if changed else {})}


def run_unattended(records, code, use_current=False, media=None, save=None, say=print, workers=4, tries=6,
                   pause=5, longest=300, save_every=900, give_up=48 * 3600, keep_free=400_000_000, free=None):
    """Work through one approved preview until every file is done or listed. Safe to stop and start again.

    It asks nothing. A lost connection means waiting, not failing. It never adds a file that wasn't in the preview."""
    detail = records.local(f"import-{code}.json")
    if not os.path.exists(detail):
        raise StudioError("There's no preview with that code on this computer. Run the preview first.")
    detail = read_json(detail)
    actions, same = detail["actions"], detail.get("same", [])
    if _code(actions, same) != code:
        raise StudioError("The saved preview was edited, so it no longer matches its code. Run the preview again.")
    free = free or (lambda: shutil.disk_usage(records.root).free)
    if free() < keep_free:
        raise StudioError(f"Only {human(free())} is free on this disk. Free up some space, then run the same command.", 6)
    guard = _only_one(records, code)
    media = media or Media(records)
    media.store                                          # a missing key stops here, before anything starts
    journal, name = records.local(f"run-{code}.jsonl"), lambda a: f"{a['group']}\0{a['rel']}"
    settled = {}
    if os.path.exists(journal):
        with open(journal, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue                             # the last line can be cut short by a power loss
                settled[f"{row['group']}\0{row['from']}"] = row
    todo = [a for a in actions if name(a) not in settled]
    total, begun = sum(a["size"] for a in actions), time.monotonic()
    lock, misses, delay = threading.Lock(), defaultdict(int), pause
    awake = subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())]) if sys.platform == "darwin" and shutil.which("caffeinate") else None

    def note(row):
        settled[f"{row['group']}\0{row['from']}"] = row
        with open(journal, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def result():
        rows = [settled[name(a)] for a in actions if name(a) in settled]
        files, failed = [r for r in rows if "to" in r], [r for r in rows if "why" in r]
        return {"done": len(files), "failed": failed, "changed": [r for r in files if r.get("changed")],
                "bytes": sum(r["size"] for r in files), "left": len(actions) - len(rows), "files": files}

    hidden = {name(a) for a in actions if a.get("private")}
    lists = []

    def record():
        """Names of private files stay out of the records. Only their count, size and the list's id are written."""
        got = result()
        shown = lambda rows: [r for r in rows if f"{r['group']}\0{r['from']}" not in hidden]   # noqa: E731
        write_json(records.path("imports", f"{code}.json"), {
            "code": code, "at": stamp(), "files": shown(got["files"]), "failed": shown(got["failed"]), "left": got["left"],
            "same": [x for x in same if not x.get("private")], **({"private": lists} if lists else {}),
            **({"private_left_out": n} if (n := sum(f"{r['group']}\0{r['from']}" in hidden for r in got["failed"])) else {})})
        return got

    def report():
        got = result()
        say(f"{stamp()} {got['done']} of {len(actions)} files, {human(got['bytes'])} of {human(total)}, {len(got['failed'])} left out")

    last_save = last_word = last_good = time.monotonic()
    say(f"Starting: {len(todo)} files to go, {len(settled)} already settled. You can stop this and run it again at any time.")
    try:
        with ThreadPoolExecutor(workers) as pool:
            while todo:
                queue, again, running, down = list(todo), [], {}, False
                while queue or running:
                    due = save and time.monotonic() - last_save > save_every
                    if due and not running:              # nothing is being written, so the records are complete
                        record()
                        _try_save(save, say)
                        last_save, due = time.monotonic(), False
                    if free() < keep_free:              # wait for space instead of filling the disk
                        down = True
                    while queue and len(running) < workers and not down and not due:
                        a = queue.pop(0)
                        running[pool.submit(_one, records, media, a, use_current, lock)] = a
                    if not running:
                        break                            # the connection is down, so wait before the next pass
                    for f in wait(running, timeout=30, return_when=FIRST_COMPLETED).done:
                        a = running.pop(f)
                        base = {"group": a["group"], "from": a["rel"], **({"private": True} if a.get("private") else {})}
                        try:
                            note(f.result())
                            last_good, delay = time.monotonic(), pause
                        except _Settled as e:
                            note(dict(base, why=str(e)))
                        except Exception as e:           # noqa: BLE001 - one odd file must not end a night's work
                            why = str(e) or type(e).__name__
                            if "refused this key" in why:
                                raise StudioError(why + " Everything so far is kept. Fix the key, then run the same command.", 4)
                            if _offline(e, why) and not _reachable(media):
                                down = True
                                again.append(a)
                            else:
                                misses[name(a)] += 1
                                if misses[name(a)] >= tries:
                                    note(dict(base, why=why[:200]))
                                else:
                                    again.append(a)
                    if time.monotonic() - last_word > 60:
                        last_word = time.monotonic()
                        report()
                todo = queue + again
                if todo:
                    if time.monotonic() - last_good > give_up:
                        say("Nothing has got through for a long time, so this stopped. Run the same command to continue.")
                        break
                    if free() < keep_free:
                        say(f"{stamp()} Only {human(free())} is free on this disk, so nothing more is sent until there's space.")
                    say(f"{stamp()} Waiting {delay:g} seconds, then trying {len(todo)} files again.")
                    time.sleep(delay)
                    delay = min(delay * 2, longest)
        if hidden or any(x.get("private") for x in same):
            lists = _private_lists(records, media, [r for r in result()["files"] if f"{r['group']}\0{r['from']}" in hidden],
                                   [x for x in same if x.get("private")], tries, delay)
        got = record()
        if save:
            for _ in range(tries):
                if _try_save(save, say):
                    break
                time.sleep(min(delay, longest))
        got["minutes"] = round((time.monotonic() - begun) / 60)
        return got
    finally:
        if awake:
            awake.terminate()
        guard.close()


def _private_lists(records, media, files, same, tries, delay):
    """Each private group's file list goes to private storage too, so the folder can be put back together from there."""
    out, by = [], defaultdict(list)
    for x in files + same:
        by[x["group"]].append({"path": x["from"], "sha256": x["sha256"], "size": x["size"]})
    for group, rows in sorted(by.items()):
        rows.sort(key=lambda x: x["path"])
        path = records.local("private-list.json")
        write_json(path, {"group": group, "files": rows})
        try:
            for left in range(tries - 1, -1, -1):
                try:
                    rec, _ = media.add(path, "resource", source=f"import {group}", name="private list.json", private=True)
                    break
                except Exception as e:                   # noqa: BLE001
                    if not left:
                        raise StudioError("The files are stored, but the list of a private group isn't yet. Run the same command again.", 4) from e
                    time.sleep(delay)
        finally:
            os.unlink(path)
        out.append({"group": group, "list": rec["id"], "files": len(rows), "size": sum(x["size"] for x in rows)})
    return out


def _offline(e, why):
    low = f"{type(e).__name__} {why}".lower()
    return any(w in low for w in ("can't be reached", "timed out", "timeout", "connection", "cut off", "returned an error: 5",
                                  "slowdown", "incompleteread", "ssl"))


def _reachable(media):
    """One small question to storage. If it answers, the trouble is with the file, not the connection."""
    try:
        media.store.size("studio-doctor-check")
        return True
    except Exception:                                    # noqa: BLE001
        return False


def _try_save(save, say):
    try:
        got = save()
        say(f"{stamp()} Records: {got['state']}" + (f", {got['why']}" if got.get("why") else ""))
        return got["state"] != "pending"
    except StudioError as e:
        say(f"{stamp()} Records not saved yet: {e}")
        return False


def _only_one(records, code):
    f = open(records.local(f"run-{code}.lock"), "w")
    try:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        pass
    except OSError:
        raise StudioError("This import is already running on this computer.", 3)
    return f


def show(report):
    out = [f"{report['count']} files, {human(report['bytes'])}. Preview code: {report['code']}", ""]
    if report.get("same"):
        out[1:1] = [f"{report['same']} repeats to note. They're already stored, so only their folders are recorded."]
    for g in report["groups"]:
        out.append(f"{g['name']}: {human(g['bytes'])}")
        out += [f"  {k}: {v}" for k, v in sorted(g["counts"].items())]
        out += [f"  note, contains {k}: {v} lines" for k, v in sorted(g["notes"].items())]
    return "\n".join(out)
