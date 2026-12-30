"""One-way, dated backups to an external drive, and guided restore from cloud or drive."""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import uuid

from . import ROOT, version
from .media import Media, fetch_verified
from .util import StudioError, human, now, parse_time, read_json, run, sha256_file, stamp, write_json

FOLDER = "ContentStudioBackup"
MARK = ".content-studio-drive.json"
STATE = os.path.join(os.environ.get("STUDIO_STATE") or os.path.expanduser("~/.content-studio"), "drive.json")


# --- the drive -------------------------------------------------------------------

def describe(path):
    """What the operating system says about the volume mounted at `path`."""
    path = os.path.realpath(path)
    d = {"path": path, "mounted": os.path.ismount(path), "volume_id": None, "encrypted": None, "external": None,
         "simulated": False}
    if os.environ.get("STUDIO_SIMULATED_DRIVE") == path and os.path.isdir(path):
        return dict(d, mounted=True, volume_id="simulated", simulated=True, free=_free(path), writable=True)
    if not d["mounted"]:
        return d
    if sys.platform == "darwin":
        p = subprocess.run(["diskutil", "info", "-plist", path], capture_output=True)
        if p.returncode == 0:
            i = plistlib.loads(p.stdout)
            d.update(volume_id=i.get("VolumeUUID"), encrypted=bool(i.get("FileVault") or i.get("Encryption")),
                     external=not i.get("Internal", True))
    else:
        p = subprocess.run(["findmnt", "-no", "UUID,FSTYPE", path], capture_output=True, text=True)
        d["volume_id"] = (p.stdout.split() or [None])[0]
    d.update(free=_free(path), writable=os.access(path, os.W_OK))
    return d


def _free(path):
    fixed = os.environ.get("STUDIO_TEST_FREE_BYTES")
    return int(fixed) if fixed else shutil.disk_usage(path).free


def choose(path):
    """One-time drive selection. Writes only a small marker file."""
    d = describe(path)
    if not d["mounted"]:
        raise StudioError(f"No drive is mounted at {path}. Connect it, then choose it again. Nothing was created.", 6)
    if path in ("/", os.path.expanduser("~")) or d["external"] is False:
        raise StudioError("That is this computer's own disk, so it wouldn't be an independent backup. Nothing was created.", 6)
    if not d["writable"]:
        raise StudioError("That drive is read-only. Nothing was created.", 6)
    marker = os.path.join(d["path"], MARK)
    mark = read_json(marker) if os.path.exists(marker) else {"drive": str(uuid.uuid4()), "chosen": stamp()}
    write_json(marker, mark)
    state = read_json(STATE, default={"new": True})
    state = {"last": state.get("last")} if state.get("drive") == mark["drive"] else {}
    write_json(STATE, dict(state, drive=mark["drive"], path=d["path"], volume_id=d["volume_id"]))
    return d


def drive():
    """The chosen drive, or a plain reason why it can't be used. Never creates a stand-in."""
    s = read_json(STATE, default={"none": True})
    if "drive" not in s:
        raise StudioError("No backup drive has been chosen yet. Connect it and run `./studio drive choose <path>`.", 6)
    last = s.get("last")
    tail = f" Last verified backup: {last['at']}." if last else " No backup has been made yet."
    d = describe(s["path"])
    marker = os.path.join(s["path"], MARK)
    if not d["mounted"] or not os.path.exists(marker):
        raise StudioError("Your backup drive isn't connected, so this backup is paused." + tail, 6)
    if read_json(marker).get("drive") != s["drive"] or d["volume_id"] != s["volume_id"]:
        raise StudioError("A different drive is mounted in that place, so this backup is paused." + tail, 6)
    if not d["writable"]:
        raise StudioError("The backup drive is read-only, so this backup is paused." + tail, 6)
    return d, s


# --- backup ------------------------------------------------------------------------

def repositories(records):
    """Both working repositories. `backup.repositories` in studio.json can add more."""
    out = {}
    for name, folder in (("studio-records", records.root), ("content-studio", ROOT)):
        p = subprocess.run(["git", "remote", "get-url", "origin"], cwd=folder, capture_output=True, text=True)
        if p.returncode == 0:
            out[name] = re.sub(r"//[^/@]*@", "//", p.stdout.strip())
    out.update((records.config.get("backup") or {}).get("repositories") or {})
    return out


def _ls_remote(url):
    p = subprocess.run(["git", "ls-remote", "--heads", "--tags", url], capture_output=True, text=True,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if p.returncode:
        raise StudioError("A repository can't be reached right now, so no new snapshot was made. Earlier ones are unchanged.")
    return {r: c for c, r in (line.split("\t") for line in p.stdout.splitlines()) if not r.endswith("^{}")}


def backup(records, say=print):
    d, state = drive()
    base = os.path.join(d["path"], FOLDER)
    media = Media(records)
    urls = repositories(records)
    if "studio-records" not in urls:
        raise StudioError("These records aren't connected to a cloud repository, so there's nothing to back up from.")
    refs = {name: _ls_remote(url) for name, url in urls.items()}
    for sub in ("snapshots", "media", "repos", "mirrors"):
        os.makedirs(os.path.join(base, sub), exist_ok=True)
    repos, gaps = {}, list((records.config.get("backup") or {}).get("not_captured") or [])
    for name, url in urls.items():
        mirror = os.path.join(base, "mirrors", name + ".git")
        if not os.path.exists(mirror):
            run(["git", "init", "--quiet", "--bare", mirror])
        # No pruning: a branch deleted in the cloud stays available from earlier snapshots.
        run(["git", "fetch", "--quiet", url, "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"], cwd=mirror)
        for ref, commit in refs[name].items():
            run(["git", "cat-file", "-e", commit + "^{commit}"], cwd=mirror)
            run(["git", "update-ref", ref, commit], cwd=mirror)
        tag = hashlib.sha256("\n".join(f"{r} {c}" for r, c in sorted(refs[name].items())).encode()).hexdigest()[:16]
        bundle = os.path.join(base, "repos", f"{name}-{tag}.bundle")
        if not os.path.exists(bundle):
            if not refs[name]:
                gaps.append(f"{name} has no branches yet")
                continue
            run(["git", "bundle", "create", bundle + ".part", *sorted(refs[name])], cwd=mirror)
            run(["git", "bundle", "verify", bundle + ".part"], cwd=mirror)
            os.replace(bundle + ".part", bundle)
        repos[name] = {"url": url, "refs": refs[name], "bundle": os.path.basename(bundle), "size": os.path.getsize(bundle),
                       "sha256": sha256_file(bundle)}
    wanted = _media_in(os.path.join(base, "mirrors", "studio-records.git"), refs["studio-records"])
    todo = [r for r in wanted.values() if not _held(base, r)]
    need = sum(r["size"] for r in todo)
    if d["free"] < need * 1.02 + 1_000_000:
        raise StudioError(f"The drive has {human(d['free'])} free and this backup needs {human(need)}. "
                          "Nothing was removed. Earlier snapshots are unchanged.", 6)
    say(f"Copying {len(todo)} new media files ({human(need)}) straight to the drive.")
    missing = []
    for rec in todo:
        try:
            fetch_verified(media.store, rec, _blob(base, rec))
        except StudioError as e:
            from .media import Interrupted
            if isinstance(e, Interrupted) or "reached" in str(e):
                raise
            missing.append({"id": rec["id"], "name": rec["name"], "why": str(e)})
    at = now()
    name = at.strftime("%Y%m%dT%H%M%SZ")
    snap = {"format": 1, "tool": version(), "name": name, "at": stamp(at), "repositories": repos,
            "media": [dict(r, held=_held(base, r)) for r in wanted.values()], "missing": missing, "not_captured": gaps,
            "media_store": {k: v for k, v in (records.config.get("media") or {}).items() if k in ("kind", "bucket")},
            "reconnect": "Sign in to GitHub and private storage again. No passwords, keys or sessions are in this backup."}
    folder = os.path.join(base, "snapshots", name)
    if os.path.exists(folder):
        raise StudioError("A snapshot with this time already exists. Try again in a moment.")
    write_json(os.path.join(folder + ".partial", "manifest.json"), snap)
    bad = check_snapshot(base, snap)
    if bad:
        raise StudioError("The new snapshot did not verify and is marked partial:\n  " + "\n  ".join(bad), 5)
    os.replace(folder + ".partial", folder)
    write_json(STATE, dict(state, last={"name": name, "at": stamp(at), "media": len(wanted) - len(missing),
                                        "missing": len(missing), "simulated": d["simulated"]}))
    return snap, d


def _media_in(mirror, refs):
    """Every media record on any saved branch, so active drafts are covered too."""
    out = {}
    for ref, commit in refs.items():
        p = run(["git", "ls-tree", "-r", "--name-only", commit, "media/"], cwd=mirror, check=False)
        for n in p.stdout.splitlines():
            if re.fullmatch(r"media/a-[0-9a-f]+\.json", n):
                rec = json.loads(run(["git", "show", f"{commit}:{n}"], cwd=mirror).stdout)
                out[rec["id"]] = {k: rec[k] for k in ("id", "sha256", "size", "name", "role", "key")}
    return out


def _blob(base, rec):
    return os.path.join(base, "media", rec["sha256"][:2], rec["sha256"] + os.path.splitext(rec["key"])[1])


def _held(base, rec):
    p = _blob(base, rec)
    return os.path.exists(p) and os.path.getsize(p) == rec["size"]


def check_snapshot(base, snap, deep=False):
    bad = []
    for name, r in snap["repositories"].items():
        p = os.path.join(base, "repos", r["bundle"])
        if not os.path.exists(p) or sha256_file(p) != r["sha256"]:
            bad.append(f"{name}: the saved repository file is missing or changed")
    gone = {m["id"] for m in snap["missing"]}
    for rec in snap["media"]:
        if rec["id"] in gone:
            continue
        if not _held(base, rec):
            bad.append(f"{rec['name']} is missing from the drive")
        elif deep and sha256_file(_blob(base, rec)) != rec["sha256"]:
            bad.append(f"{rec['name']} no longer matches its fingerprint")
    return bad


def snapshots(drive_path):
    base = os.path.join(drive_path, FOLDER)
    folder = os.path.join(base, "snapshots")
    names = sorted(n for n in os.listdir(folder) if re.fullmatch(r"\d{8}T\d{6}Z", n)) if os.path.isdir(folder) else []
    return base, names


def status():
    s = read_json(STATE, default={"none": True})
    last = s.get("last")
    try:
        d, _ = drive()
        text = f"Backup drive connected, {human(d['free'])} free."
    except StudioError as e:
        text = str(e)
    if last:
        days = (now() - parse_time(last["at"])).total_seconds() / 86400
        text += f" It's been {days:.1f} days. {last['media']} media files held, {last['missing']} missing."
    return text


# --- restore -------------------------------------------------------------------------

def plan_restore(records, source, dest, project=None, snapshot=None):
    """Work out exactly what a restore would do. Downloads and writes nothing."""
    dest = os.path.abspath(os.path.expanduser(dest))
    if os.path.exists(dest) and os.listdir(dest):
        raise StudioError(f"{dest} already has files in it. Choose a new, empty folder.", 6)
    if source == "cloud":
        urls = repositories(records)
        refs = {n: _ls_remote(u) for n, u in urls.items()}
        plan = {"source": "cloud", "snapshot": "cloud-" + stamp(), "at": stamp(), "base": None,
                "repositories": {n: {"url": u, "refs": refs[n]} for n, u in urls.items()}}
        g = _git_of(records)
        g.fetch()
        media = _media_in(records.root, {r: c for r, c in refs["studio-records"].items() if r.startswith("refs/heads/")})
        plan["missing"], plan["not_captured"] = [], []
        repo_bytes = 0
        reader = ("git", records.root)
    else:
        base, names = snapshots(source)
        if not names:
            raise StudioError(f"No finished snapshots at {source}.", 6)
        name = snapshot or names[-1]
        if name not in names:
            raise StudioError(f"No snapshot {name}. Available: {', '.join(names)}", 6)
        if dest.startswith(os.path.realpath(source) + os.sep) or os.path.realpath(dest).startswith(os.path.realpath(base)):
            raise StudioError("Restore to a folder outside the backup drive, so the backup is never edited.", 6)
        snap = read_json(os.path.join(base, "snapshots", name, "manifest.json"))
        bad = check_snapshot(base, snap, deep=False)
        if bad:
            raise StudioError("This snapshot is damaged. Choose an earlier one.\n  " + "\n  ".join(bad), 5)
        plan = {"source": source, "snapshot": name, "at": snap["at"], "base": base, "repositories": snap["repositories"],
                "missing": snap["missing"], "not_captured": snap["not_captured"]}
        media = {m["id"]: m for m in snap["media"]}
        repo_bytes = sum(r["size"] for r in snap["repositories"].values())
        reader = ("bundle", os.path.join(base, "mirrors", "studio-records.git"))
    refs = plan["repositories"]["studio-records"]["refs"]
    if project:
        used = _project_media(reader[1], refs, project)
        media = {k: v for k, v in media.items() if k in used}
    need = sum(m["size"] for m in media.values()) + repo_bytes * 3
    probe = dest
    while not os.path.exists(probe):
        probe = os.path.dirname(probe)
    plan.update(dest=dest, project=project, media=list(media.values()), need=need, free=_free(probe),
                tools={t: bool(shutil.which(t)) for t in ("git", "ffmpeg", "ffprobe")})
    return plan


def _git_of(records):
    from .gitio import Git
    return Git(records)


def _project_media(repo, refs, pid):
    ids = set()
    seen = False
    for commit in set(refs.values()):
        p = run(["git", "ls-tree", "-r", "--name-only", commit, f"pieces/{pid}/", f"projects/{pid}/"], cwd=repo, check=False)
        for n in p.stdout.splitlines():
            seen = True
            if n.endswith((".md", ".json")):
                ids |= set(re.findall(r"a-[0-9a-f]{16}\b", run(["git", "show", f"{commit}:{n}"], cwd=repo).stdout))
    if not seen:
        raise StudioError(f"No project called {pid} in that source.")
    return ids


def restore(records, plan, say=print):
    if plan["free"] < plan["need"]:
        raise StudioError(f"That folder's disk has {human(plan['free'])} free and the restore needs {human(plan['need'])}. "
                          "Nothing was written.", 6)
    dest = plan["dest"]
    os.makedirs(dest, exist_ok=True)
    for name, r in plan["repositories"].items():
        target = os.path.join(dest, name)
        src = os.path.join(plan["base"], "repos", r["bundle"]) if plan["base"] else r["url"]
        run(["git", "init", "--quiet", "-b", "main", target])
        run(["git", "fetch", "--quiet", src, "+refs/heads/*:refs/remotes/origin/*", "+refs/tags/*:refs/tags/*"], cwd=target)
        run(["git", "remote", "add", "origin", r["url"]], cwd=target)
        heads = {k[len("refs/heads/"):]: v for k, v in r["refs"].items() if k.startswith("refs/heads/")}
        for branch, commit in heads.items():
            if branch != "main":
                run(["git", "branch", "--quiet", "--no-track", branch, commit], cwd=target)
        first = heads.get("main") or next(iter(heads.values()), None)
        if first:
            run(["git", "reset", "--quiet", "--hard", first], cwd=target)
    from .records import Records
    home = Records(os.path.join(dest, "studio-records"))
    # Restored copies never publish, message or run schedules.
    write_json(home.local("restored.json"), {"snapshot": plan["snapshot"], "taken": plan["at"], "restored": stamp(),
                                             "project": plan["project"], "actions": "off",
                                             "started_from": {n: r["refs"] for n, r in plan["repositories"].items()}})
    store = None if plan["base"] else Media(records).store
    lost, m = [], Media(home, store=object())
    for rec in plan["media"]:
        target = m.cached(rec)
        try:
            if plan["base"]:
                fetch_verified(_Drive(plan["base"]), rec, target)
            else:
                fetch_verified(store, rec, target)
        except StudioError as e:
            lost.append(f"{rec['name']}: {e}")
    return home, lost, readiness(home, plan["project"])


class _Drive:
    """Reads media from the backup without opening it for writing."""

    def __init__(self, base):
        self.base = base

    def stream(self, key, start=0):
        sha, ext = os.path.splitext(os.path.basename(key))
        path = os.path.join(self.base, "media", sha[:2], sha + ext)
        if not os.path.exists(path):
            raise StudioError("not in this snapshot")
        with open(path, "rb") as f:
            f.seek(start)
            yield from iter(lambda: f.read(1 << 20), b"")


def readiness(home, project=None):
    """Open a real brief, an editable project and its original media from the restored folder."""
    from .render import probe
    from .util import parse_md, read
    rows, brief = [], None
    for folder, _, names in os.walk(home.path("briefs")):
        for n in names:
            if n.endswith(".md") and not n.endswith(".sources.md") and (not project or os.path.basename(folder) == project):
                brief = os.path.join(folder, n)
    rows.append(("Open a brief", bool(brief and parse_md(read(brief))[0].get("project")),
                 os.path.relpath(brief, home.root) if brief else "no brief in this source"))
    git, edits = _git_of(home), None
    refs = ["HEAD"] + git.out("for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()
    for ref in refs:
        for n in git.out("ls-tree", "-r", "--name-only", ref, "pieces/").splitlines():
            if n.endswith("/edit.json") and (not project or n.split("/")[1] == project):
                edits = edits or (n, json.loads(git.out("show", f"{ref}:{n}")))
    rows.append(("Open an editable project", bool(edits), edits[0] if edits else "no edit in this source"))
    m = Media(home, store=object())
    if edits:
        rec = None
        for ref in refs:
            shown = git("show", f"{ref}:media/{edits[1]['clips'][0]['asset']}.json", check=False)
            if shown.returncode == 0:
                rec = json.loads(shown.stdout)
                break
        path = rec and m.cached(rec)
        ok = bool(path and os.path.exists(path) and sha256_file(path) == rec["sha256"])
        rows.append(("Original media matches its fingerprint", ok, rec["name"] if rec else "no record"))
        if ok and shutil.which("ffprobe"):
            rows.append(("Original media opens", probe(path)["duration"] > 0, f"{probe(path)['duration']:.1f}s"))
    rows.append(("Publishing and schedules are off", bool(home.restored), "restored copy"))
    return rows
