"""Save, resume and compare private records through Git, without overwriting anyone."""
from __future__ import annotations

import os
import subprocess

from .privacy import require_clean
from .records import TEXT_PARTS
from .util import StudioError, human, now, parse_md, parse_time, read, run, sections, sha256_json, stamp

MAX_GIT_FILE = 5_000_000


class Git:
    def __init__(self, records):
        self.r = records
        self.root = records.root

    def __call__(self, *args, check=True, timeout=120):
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        if args and args[0] in ("commit", "merge"):
            for role in ("AUTHOR", "COMMITTER"):
                if subprocess.run(["git", "var", f"GIT_{role}_IDENT"], cwd=self.root, env=env, capture_output=True).returncode:
                    # A new computer or cloud session may have no Git name. Saving must still work.
                    env[f"GIT_{role}_NAME"] = self.r.config.get("creator") or "Content Studio"
                    env[f"GIT_{role}_EMAIL"] = "content-studio@example.com"
        return run(["git", *args], cwd=self.root, check=check, timeout=timeout, env=env)

    def out(self, *args):
        return self(*args).stdout.strip()

    def ok(self, *args):
        return self(*args, check=False).returncode == 0

    # facts --------------------------------------------------------------------
    @property
    def branch(self):
        return self.out("symbolic-ref", "--short", "-q", "HEAD") if self.ok("symbolic-ref", "-q", "HEAD") else None

    @property
    def main(self):
        return self.r.config.get("main_branch", "main")

    def has_remote(self):
        return "origin" in self.out("remote").split()

    def dirty(self):
        return [line[3:] for line in self("status", "--porcelain", "-uall").stdout.splitlines()]

    def fetch(self):
        """Returns None when up to date with the cloud, or the reason it is not."""
        if not self.has_remote():
            return "this copy has no cloud repository connected"
        p = self("fetch", "--quiet", "origin", "+refs/heads/*:refs/remotes/origin/*", check=False)
        if p.returncode:
            return _reason(p.stderr)
        run(["git", "config", "studio.lastfetch", stamp()], cwd=self.root)
        return None

    def last_fetch(self):
        p = self("config", "studio.lastfetch", check=False)
        return p.stdout.strip() or None

    def remote_head(self, branch):
        """Ask the cloud directly. Raises when it can't be reached."""
        p = self("ls-remote", "--heads", "origin", f"refs/heads/{branch}", check=False)
        if p.returncode:
            raise StudioError(_reason(p.stderr))
        return p.stdout.split("\t")[0] if p.stdout.strip() else None

    def main_ref(self):
        for ref in (f"origin/{self.main}", self.main):
            if self.ok("rev-parse", "-q", "--verify", ref + "^{commit}"):
                return ref
        return None

    def is_ancestor(self, a, b):
        return self.ok("merge-base", "--is-ancestor", a, b)

    # drafts ---------------------------------------------------------------------
    def draft_refs(self):
        """Every branch with work that main doesn't have yet, whatever it is called."""
        main = self.main_ref()
        refs = self.out("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin").splitlines()
        refs = [r for r in refs if r not in ("origin", "origin/HEAD", f"origin/{self.main}")]
        local = self.branch
        if local and local != self.main and f"origin/{local}" not in refs:
            refs.append(local)
        elif local and main and not self.is_ancestor(local, f"origin/{local}" if f"origin/{local}" in refs else main):
            refs.append(local)
        return [r for r in refs if not (main and self.is_ancestor(r, main))]

    def draft_projects(self):
        """Projects that exist on a saved draft, newest first: {id: {title, status, next_action, ref}}."""
        refs = sorted(self.draft_refs(), key=lambda r: int(self.out("log", "-1", "--format=%ct", r)), reverse=True)
        found = {}
        for ref in refs:
            for n in self.out("ls-tree", "-r", "--name-only", ref, "--", "projects").splitlines():
                parts = n.split("/")
                if len(parts) == 3 and parts[2] == "project.md" and parts[1] not in found:
                    found[parts[1]] = dict(parse_md(self("show", f"{ref}:{n}").stdout)[0], ref=ref)
        return found

    def drafts(self):
        """Pieces that differ from main on any branch."""
        main = self.main_ref()
        found = []
        for ref in self.draft_refs():
            spec = f"{main}...{ref}" if main else ref
            cmd = ["diff", "--name-only", spec] if main else ["ls-tree", "-r", "--name-only", ref]
            pieces = {tuple(n.split("/")[1:3]) for n in self.out(*cmd).splitlines()
                      if n.startswith("pieces/") and n.count("/") >= 3}
            for pid, piece in sorted(pieces):
                shown = self("show", f"{ref}:pieces/{pid}/{piece}/piece.md", check=False)
                if shown.returncode:
                    continue
                meta, body = parse_md(shown.stdout)
                edit = self("show", f"{ref}:pieces/{pid}/{piece}/edit.json", check=False).stdout
                found.append({"ref": ref, "project": pid, "piece": piece, "meta": meta,
                              "commit": self.out("rev-parse", "--short", ref),
                              "saved": self.out("log", "-1", "--format=%cI", ref),
                              "mark": sha256_json([{k: sections(body).get(k, "") for k in TEXT_PARTS},
                                                   meta.get("media") or {}, edit])})
        # A branch that already contains another branch's work replaces it.
        keep = []
        for d in found:
            newer = [o for o in found if o is not d and (o["project"], o["piece"]) == (d["project"], d["piece"])
                     and self.is_ancestor(d["ref"], o["ref"])
                     and not (self.is_ancestor(o["ref"], d["ref"]) and found.index(o) > found.index(d))]
            if not newer:
                keep.append(d)
        return sorted(keep, key=lambda d: d["saved"], reverse=True)

    def other_work(self):
        """Saved work that isn't in the agreed copy and isn't a piece, newest first: [{ref, saved, files: {project: [path]}}]."""
        main, out = self.main_ref(), []
        if not main:
            return out
        refs = sorted(self.draft_refs(), key=lambda r: int(self.out("log", "-1", "--format=%ct", r)), reverse=True)
        for ref in refs:
            if any(self.is_ancestor(ref, o["ref"]) for o in out):
                continue                                             # a newer branch already contains it
            files = {}
            for n in self.out("diff", "--name-only", "--diff-filter=AMR", f"{main}...{ref}").splitlines():
                parts = n.split("/")
                if parts[0] == "pieces" or parts[-1] in ("index.md", "current.md"):
                    continue
                files.setdefault(parts[1] if parts[0] in ("projects", "briefs", "lessons") and len(parts) > 2 else "", []).append(n)
            if files:
                out.append({"ref": ref, "saved": self.out("log", "-1", "--format=%cI", ref), "files": files})
        return out

    def playbook(self):
        """The newest copy of the creator's playbook, agreed or on a saved draft: (text, where), or None."""
        name, copies = "playbook.md", []
        main = self.main_ref()
        for ref in ([main] if main else []) + self.draft_refs():
            shown = self("show", f"{ref}:{name}", check=False)
            if shown.returncode == 0:
                copies.append((int(self.out("log", "-1", "--format=%ct", ref, "--", name) or 0), shown.stdout, ref))
        path = self.r.path(name)
        if os.path.exists(path) and (not copies or name in self.dirty()):
            return read(path), "this computer, not saved yet"
        if not copies:
            return None
        _, text, ref = max(copies, key=lambda c: c[0])
        return text, "the agreed copy" if ref == main else f"the saved draft {ref}"

    def by_piece(self, drafts=None):
        out = {}
        for d in self.drafts() if drafts is None else drafts:
            out.setdefault((d["project"], d["piece"]), []).append(d)
        return out

    def competing(self, group):
        return len({d["mark"] for d in group}) > 1

    # open -------------------------------------------------------------------------
    def open(self, pid, piece=None, ref=None):
        if self.dirty():
            raise StudioError("This copy has unsaved changes. Run `./studio save` first, then open the draft.", 3)
        offline = self.fetch()
        groups = {k: v for k, v in self.by_piece().items() if k[0] == pid and (not piece or k[1] == piece)}
        if ref:
            ref = ref if ref.startswith("origin/") or not self.ok("rev-parse", "-q", "--verify", f"origin/{ref}") else f"origin/{ref}"
            picks = [d for g in groups.values() for d in g if d["ref"] == ref]
            if not picks:
                raise StudioError(f"No saved draft for this project on {ref}.")
            pick = picks[0]
        elif not groups:
            saved = self.draft_projects().get(pid)
            other = next((o["ref"] for o in self.other_work() if pid in o["files"]), None)
            if other or (saved and pid not in self.r.projects()):
                self._take(other or saved["ref"])
                return {"ref": other or saved["ref"], "piece": None, "offline": offline}
            self._catch_up_main()
            return {"ref": None, "offline": offline}
        else:
            newest = max(groups.values(), key=lambda g: g[0]["saved"])
            if self.competing(newest):
                raise StudioError("Two different drafts of this piece are saved. Both are kept. "
                                  "Look at them with `./studio compare`, then open one with --branch.\n"
                                  + "\n".join(f"  {d['ref']}  v{d['meta'].get('version')}  saved {d['saved']}" for d in newest), 3)
            pick = newest[0]
        self._take(pick["ref"])
        return {"ref": pick["ref"], "piece": pick["piece"], "offline": offline}

    def _catch_up_main(self):
        ref = f"origin/{self.main}"
        if self.ok("rev-parse", "-q", "--verify", ref) and not self.is_ancestor(ref, "HEAD"):
            self("merge", "--quiet", "--no-edit", ref)

    def _take(self, ref):
        name = ref[len("origin/"):] if ref.startswith("origin/") else ref
        here = self.branch
        if here in (None, self.main) or here.startswith("draft/"):
            if self.ok("rev-parse", "-q", "--verify", f"refs/heads/{name}"):
                self("checkout", "--quiet", name)
                if ref != name and not self.is_ancestor(ref, "HEAD"):
                    if not self.is_ancestor("HEAD", ref):
                        raise StudioError(f"This computer has its own unsent work on {name}, and the cloud copy differs. "
                                          "Run `./studio save` to keep both.", 3)
                    self("merge", "--quiet", "--ff-only", ref)
            else:
                self("checkout", "--quiet", "-b", name, "--no-track", ref)
            return
        # A session that must stay on its own branch brings the draft in instead.
        if self.is_ancestor(ref, "HEAD"):
            return
        p = self("merge", "--quiet", "--no-edit", ref, check=False)
        if p.returncode:
            self("merge", "--abort", check=False)
            raise StudioError(f"The draft on {ref} conflicts with work already on {here}. Nothing was changed.", 3)

    # save ---------------------------------------------------------------------------
    def save(self, message, pid=None, piece=None):
        problems = self.r.problems()
        if problems:
            raise StudioError("Nothing was saved. Fix these records first:\n  " + "\n  ".join(problems), 4)
        for p, d in self.r.pieces():
            self.r.bump_if_changed(p, d)
        self.r.refresh()
        changed = [n.strip('"') for n in self.dirty()]
        files = [n for n in changed if os.path.isfile(self.r.path(n))]
        require_clean(self.root, files)
        big = [n for n in files if os.path.getsize(self.r.path(n)) > MAX_GIT_FILE]
        if big:
            raise StudioError(f"Nothing was saved. {big[0]} is {human(os.path.getsize(self.r.path(big[0])))}. "
                              "Add media with `./studio media add` so it goes to private storage.", 4)
        if self.branch is None:
            raise StudioError("This copy isn't on a branch. Run `./studio open <project>` first.")
        if self.branch == self.main and changed:
            self("checkout", "--quiet", "-b", self._draft_name(changed, pid, piece))
        if self.r.restored and not self.branch.startswith("restored/"):
            self("checkout", "--quiet", "-B", f"restored/{now():%Y%m%d-%H%M%S}")
        if changed:
            self("add", "-A")
            self("commit", "--quiet", "-m", message or "Save Content Studio records")
        return self.push()

    def _draft_name(self, changed, pid, piece):
        if not piece:
            hits = sorted({tuple(n.split("/")[1:3]) for n in changed if n.startswith("pieces/") and n.count("/") >= 3})
            if hits:
                pid, piece = hits[0]
        base = f"draft/{pid or 'studio'}/{piece or 'records'}"
        name, n = base, 2
        while self.ok("rev-parse", "-q", "--verify", f"refs/heads/{name}") or \
                self.ok("rev-parse", "-q", "--verify", f"refs/remotes/origin/{name}"):
            name, n = f"{base}-{n}", n + 1
        return name

    def push(self):
        """Send this branch, then read it back. Never forces."""
        branch, head = self.branch, self.out("rev-parse", "HEAD")
        result = {"branch": branch, "commit": head[:10], "state": "pending", "why": None}
        if not self.has_remote():
            result["why"] = "this copy has no cloud repository connected"
            return result
        offline = self.fetch()
        if offline:
            result["why"] = offline
            return result
        theirs = f"origin/{branch}"
        if branch == self.main and self.ok("rev-parse", "-q", "--verify", theirs) and self.is_ancestor(head, theirs):
            result.update(state="saved", why="nothing new to save")
            return result
        if branch != self.main and self.ok("rev-parse", "-q", "--verify", theirs) and self._combine(theirs):
            head = self.out("rev-parse", "HEAD")
            result["commit"] = head[:10]
        if self.ok("rev-parse", "-q", "--verify", theirs) and not self.is_ancestor(theirs, head):
            branch = f"{branch}-alt-{head[:7]}"
            self("checkout", "--quiet", "-b", branch)
            result.update(branch=branch, state="conflict",
                          why=f"someone saved a different change to {theirs[7:]} first; both are kept")
        p = self("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", check=False)
        if p.returncode:
            result.update(state="pending", why=_reason(p.stderr))
            return result
        try:
            there = self.remote_head(branch)
        except StudioError as e:
            result.update(state="pending", why=f"sent, but I couldn't read it back: {e}")
            return result
        self.fetch()
        if there != head:
            result.update(state="pending", why="the cloud copy doesn't match what was sent")
        elif result["state"] != "conflict":
            result["state"] = "saved"
        return result

    def _combine(self, theirs):
        """Join two saves of one draft when they touched different things. Never picks a side."""
        if self.is_ancestor(theirs, "HEAD"):
            return False
        base = self("merge-base", "HEAD", theirs, check=False).stdout.strip()
        if not base:
            return False

        def touched(ref):
            out = set()
            for n in self.out("diff", "--name-only", "--no-renames", base, ref).splitlines():
                if n == "index.md" or (n.startswith("projects/") and n.endswith("/current.md")):
                    continue                             # generated from the records, rebuilt below
                out.add(n.replace("/edit.json", "/piece.md"))   # the words and the edit are one piece of work
            return out
        if touched("HEAD") & touched(theirs):
            return False
        p = self("merge", "--quiet", "--no-commit", "--no-ff", "-X", "ours", theirs, check=False)
        if p.returncode or self.r.problems():
            self("merge", "--abort", check=False)
            return False
        self.r.refresh()
        self("add", "-A")
        self("commit", "--quiet", "-m", "Combine two saves of this draft")
        return True

    # decisions between drafts ----------------------------------------------------------
    def compare(self, pid, piece, a=None, b=None):
        if not (a and b):
            group = self.by_piece().get((pid, piece), [])
            if len(group) == 1 and self.main_ref():
                a, b = self.main_ref(), group[0]["ref"]
            elif len(group) >= 2:
                a, b = group[1]["ref"], group[0]["ref"]
            else:
                raise StudioError("There is only one version of this piece to look at.")
        base = f"pieces/{pid}/{piece}"
        return a, b, self.out("diff", "--no-color", "-U1", a, b, "--", f"{base}/piece.md", f"{base}/edit.json")

    def resolve(self, pid, piece, keep, over):
        """Continue from `keep`. The other draft stays in history and stops being offered."""
        self.open(pid, piece, ref=keep)
        ref = over if self.ok("rev-parse", "-q", "--verify", over) and over.startswith("origin/") else f"origin/{over}"
        if not self.ok("rev-parse", "-q", "--verify", ref):
            raise StudioError(f"No draft called {over}.")
        self("merge", "--quiet", "-s", "ours", "-m", f"Keep {keep} over {over} for {piece}", ref)
        return self.push()

    def accept(self):
        """Make the current draft the agreed copy on main. Only fast, additive merges."""
        if self.dirty():
            raise StudioError("Save the draft first.", 3)
        offline = self.fetch()
        if offline:
            raise StudioError(f"I can't update the agreed copy while offline: {offline}", 3)
        draft = self.branch
        if draft == self.main:
            raise StudioError("You're already on the agreed copy.")
        ref = f"origin/{self.main}"
        had_main = self.ok("rev-parse", "-q", "--verify", ref)
        if had_main and not self.is_ancestor(ref, "HEAD"):
            p = self("merge", "--quiet", "--no-edit", ref, check=False)
            if p.returncode:
                clash = self.out("diff", "--name-only", "--diff-filter=U").splitlines()
                hand = [c for c in clash if c != "index.md" and not c.endswith("/current.md")]
                if hand:
                    self("merge", "--abort")
                    raise StudioError("The agreed copy changed in the same place: " + ", ".join(hand)
                                      + ". Nothing was changed. Compare both versions first.", 3)
                self("checkout", "--ours", "--", *clash)
                self.r.refresh()
                self("add", "-A")
                self("commit", "--quiet", "--no-edit")
            else:
                self.r.refresh()
                if self.dirty():
                    self("add", "-A")
                    self("commit", "--quiet", "-m", "Refresh the project index")
        result = self.push()
        if result["state"] != "saved":
            return result
        head = self.out("rev-parse", "HEAD")
        p = self("push", "--quiet", "origin", f"HEAD:refs/heads/{self.main}", check=False)
        if p.returncode:
            result.update(state="pending", why="the draft is saved, but I couldn't update the agreed copy: "
                          + _reason(p.stderr) + " Open a pull request for this branch instead.")
            return result
        there = self.remote_head(self.main)
        self.fetch()
        result.update(branch=self.main, state="saved" if there == head else "pending",
                      why=None if there == head else "the agreed copy doesn't match what was sent")
        return result

    def age(self):
        last = self.last_fetch()
        return None if not last else (now() - parse_time(last)).total_seconds()


def _reason(err):
    text = (err or "").strip()
    low = text.lower()
    if any(s in low for s in ("could not resolve", "couldn't connect", "failed to connect", "timed out",
                              "unable to access", "does not appear to be a git", "connection")):
        if "403" in low:
            return "the repository refused access. Check that this tool is allowed to write to it."
        return "the cloud repository can't be reached right now"
    if any(s in low for s in ("403", "permission", "denied", "authentication", "could not read username", "not found")):
        return "the repository refused access. Check that this tool is allowed to read and write it."
    return (text.splitlines() or ["unknown Git problem"])[-1][:200]
