"""Repeatable setup, diagnostics and undo. Nothing changes without --apply."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

from . import ROOT, version
from .media import R2Store, credentials
from .records import Records
from .util import StudioError, read, read_json, run, sha256_file, stamp, write, write_json

STARTER = os.path.join(ROOT, "starter")
GUIDE = "https://github.com/sirakinb/content-studio"


def github(repo):
    """('private'|'public'|'missing or hidden'|'not signed in'|'unreachable', detail). Read-only."""
    if not shutil.which("gh"):
        return "not signed in", "the GitHub command line tool isn't installed here"
    p = subprocess.run(["gh", "api", f"repos/{repo}"], capture_output=True, text=True)
    if p.returncode == 0:
        d = json.loads(p.stdout)
        write_ok = (d.get("permissions") or {}).get("push")
        return ("private" if d["private"] else "public"), "can save" if write_ok else "read only"
    err = (p.stdout + p.stderr).lower()
    if "not enabled for this session" in err or "http 403" in err:
        return "not allowed here", "this tool's GitHub access doesn't include that repository"
    if "404" in err:
        return "missing or hidden", "GitHub says not found: it doesn't exist, or this sign-in can't see it"
    if "auth" in err or "401" in err:
        return "not signed in", "sign in to GitHub first"
    return "unreachable", "GitHub didn't answer"


def _fill(text, v):
    for k, x in v.items():
        text = text.replace("{{" + k + "}}", x)
    return text


def starter_files():
    out = []
    for folder, dirs, names in os.walk(STARTER):
        dirs.sort()
        out += [os.path.relpath(os.path.join(folder, n), STARTER) for n in sorted(names)]
    return out


def plan(dest, creator, time_zone, repo=None, create_remote=False):
    dest = os.path.abspath(os.path.expanduser(dest))
    from zoneinfo import ZoneInfo
    try:
        ZoneInfo(time_zone)
    except Exception:
        raise StudioError(f"{time_zone!r} isn't a time zone name. Use one like America/New_York.")
    if dest == ROOT or dest.startswith(ROOT + os.sep):
        raise StudioError("Keep private records outside the public guide folder.")
    values = {"creator": creator, "time_zone": time_zone, "version": version(), "guide": GUIDE}
    steps, exists = [], os.path.exists(os.path.join(dest, "studio.json"))
    if os.path.isdir(dest) and os.listdir(dest) and not exists and os.listdir(dest) != [".git"]:
        raise StudioError(f"{dest} has other files in it. Choose a new folder.")
    for rel in starter_files():
        target = "/".join([".gitignore" if rel == "gitignore" else rel])
        if not os.path.exists(os.path.join(dest, target)):
            if exists and target.split("/")[0] in ("projects", "pieces", "briefs", "lessons", "media"):
                continue
            steps.append({"do": "create file", "what": target, "from": rel})
    if not os.path.isdir(os.path.join(dest, ".git")):
        steps.append({"do": "start history", "what": dest})
    elif subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=dest, capture_output=True).returncode:
        steps.append({"do": "finish the first save", "what": dest})
    notes = []
    if repo:
        state, detail = github(repo)
        if state == "public":
            raise StudioError(f"Stopped. {repo} is public, so private records can't go there.")
        has = os.path.isdir(os.path.join(dest, ".git")) and subprocess.run(
            ["git", "remote", "get-url", "origin"], cwd=dest, capture_output=True).returncode == 0
        if state == "private":
            notes.append(f"{repo} is private ({detail}).")
            if not has:
                steps.append({"do": "connect", "what": f"https://github.com/{repo}.git"})
        elif state == "missing or hidden" and create_remote:
            steps.append({"do": "create private repository", "what": repo})
            steps.append({"do": "connect", "what": f"https://github.com/{repo}.git"})
        else:
            notes.append(f"{repo}: {state}. {detail[0].upper() + detail[1:]}.")
    return {"dest": dest, "values": values, "steps": steps, "notes": notes, "repo": repo, "cost": "$0"}


def apply(p):
    dest, made = p["dest"], []
    os.makedirs(dest, exist_ok=True)
    for s in p["steps"]:
        if s["do"] == "create file":
            text = _fill(read(os.path.join(STARTER, s["from"])), p["values"])
            write(os.path.join(dest, s["what"]), text)
            made.append(s["what"])
    if any(s["do"] == "start history" for s in p["steps"]):
        run(["git", "init", "--quiet", "-b", "main", dest])
    r = Records(dest)
    r.refresh()
    from .gitio import Git
    g = Git(r)
    if made or any(s["do"] in ("start history", "finish the first save") for s in p["steps"]):
        if not g.ok("rev-parse", "-q", "--verify", "HEAD"):
            made = [n for n in (".gitignore" if x == "gitignore" else x for x in starter_files())
                    if os.path.exists(os.path.join(dest, n))]
            made += ["index.md"] + [f"projects/{x}/current.md" for x in r.projects()]
        g("add", "-A")
        if g.dirty():
            g("commit", "--quiet", "-m", f"Set up Content Studio {version()}")
    for s in p["steps"]:
        if s["do"] == "create private repository":
            owner, name = s["what"].split("/")
            me = json.loads(run(["gh", "api", "user"]).stdout)["login"]
            where = "user/repos" if me.lower() == owner.lower() else f"orgs/{owner}/repos"
            run(["gh", "api", where, "-f", f"name={name}", "-F", "private=true"])
            state, _ = github(s["what"])
            if state != "private":
                raise StudioError(f"I created {s['what']} but couldn't confirm it's private. Nothing was sent to it.")
        if s["do"] == "connect":
            g("remote", "add", "origin", s["what"])
    journal = read_json(r.local("setup.json"), default={"files": {}})
    journal["files"].update({n: sha256_file(os.path.join(dest, n)) for n in made})
    journal.setdefault("first", stamp())
    write_json(r.local("setup.json"), journal)
    return r


def undo(dest, do_it=False):
    """Remove only untouched setup files, and only while nothing else depends on them."""
    r = Records(dest)
    from .gitio import Git
    g = Git(r)
    j = read_json(r.local("setup.json"), default={"files": {}})
    if g.has_remote():
        raise StudioError("These records are connected to a cloud repository, so undo won't touch them. "
                          "Disconnect it yourself first if you really want to start over.")
    if int(g.out("rev-list", "--count", "HEAD")) > 1 or g.dirty():
        raise StudioError("There is work here beyond the setup files, so nothing was removed.")
    changed = [n for n, sha in j["files"].items() if os.path.exists(r.path(n)) and sha256_file(r.path(n)) != sha]
    if changed:
        raise StudioError("These setup files were edited, so nothing was removed: " + ", ".join(changed))
    if do_it:
        for n in j["files"]:
            if os.path.exists(r.path(n)):
                os.unlink(r.path(n))
        shutil.rmtree(r.path(".git"))
        shutil.rmtree(r.path(".studio"))
        for folder, _, _ in os.walk(r.root, topdown=False):
            if not os.listdir(folder):
                os.rmdir(folder)
    return sorted(j["files"])


def doctor(records=None):
    """Rows of (check, state, detail). States: ok, needs setup, problem."""
    rows = [("Python", "ok" if sys.version_info >= (3, 9) else "problem", ".".join(map(str, sys.version_info[:3])))]
    rows.append(("Git", "ok" if shutil.which("git") else "problem", "installed" if shutil.which("git") else "missing"))
    for t in ("ffmpeg", "ffprobe"):
        rows.append((t, "ok" if shutil.which(t) else "needs setup", "installed" if shutil.which(t) else "needed only for rendering"))
    speech = [n for n in ("whisper", "whisper-cli", "faster-whisper") if shutil.which(n)]
    rows.append(("Speech to text", "ok" if speech else "needs setup", speech[0] if speech else "captions must be typed or supplied"))
    if records is None:
        rows.append(("Private records", "needs setup", "run ./studio setup"))
        return rows
    from .gitio import Git
    g = Git(records)
    rows.append(("Private records", "ok" if not records.problems() else "problem", "; ".join(records.problems()) or "all readable"))
    why = g.fetch()
    rows.append(("Cloud copy", "ok" if not why else "needs setup", why or "reachable just now"))
    if g.has_remote():
        url = g.out("remote", "get-url", "origin")
        if "github.com" in url:
            repo = "/".join(url.split("github.com")[-1].strip(":/").replace(".git", "").split("/")[-2:])
            state, detail = github(repo)
            rows.append(("Records are private", "ok" if state == "private" else "problem" if state == "public" else "needs setup",
                         f"{state}, {detail}"))
    cfg = records.config.get("media") or {}
    if cfg.get("kind") == "r2":
        try:
            store = R2Store(cfg)
            store.size("studio-doctor-check")
            rows.append(("Private media", "ok", store.label))
        except StudioError as e:
            rows.append(("Private media", "needs setup" if not all(credentials()) else "problem", str(e)))
    else:
        rows.append(("Private media", "ok" if cfg.get("kind") == "folder" else "needs setup",
                     "practice folder, not the cloud" if cfg.get("kind") == "folder" else "not connected"))
    from .backup import status
    rows.append(("SSD backup", "ok" if "connected," in status() else "needs setup", status()))
    rows.append(("Live publishing", "ok", "off, no code path"))
    return rows
