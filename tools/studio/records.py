"""Projects, pieces, versions and the generated index files."""
from __future__ import annotations

import os

from .util import (StudioError, check_id, dump_md, parse_md, read, read_json, sections,
                   sha256_json, stamp, write, write_json)

STAGES = ["idea", "scripted", "recorded", "editing", "in review", "approved", "published", "measured", "parked"]
TEXT_PARTS = ["Opening", "Script", "First six seconds", "Cover", "Caption", "Resource", "Automation proposal"]
PIECE_BODY = """## Opening

## Script

## First six seconds

## Evidence

## Cover

## Caption

## Resource

## Automation proposal

## Notes
"""


def find_records(start=None):
    """STUDIO_RECORDS, then a parent folder, then a studio-records folder next door."""
    env = os.environ.get("STUDIO_RECORDS")
    if env:
        if not os.path.exists(os.path.join(env, "studio.json")):
            raise StudioError(f"STUDIO_RECORDS points to {env}, which has no studio.json.")
        return os.path.realpath(env)
    from . import ROOT
    here = os.path.realpath(start or os.getcwd())
    seen = here
    while True:
        if os.path.exists(os.path.join(seen, "studio.json")):
            return seen
        up = os.path.dirname(seen)
        if up == seen:
            break
        seen = up
    for base in (here, os.path.dirname(here), os.path.dirname(ROOT)):
        path = os.path.join(base, "studio-records")
        if os.path.exists(os.path.join(path, "studio.json")):
            return path
    raise StudioError("I can't find your private records. Open the studio-records folder, or run "
                      "`./studio setup` to create one.")


class Records:
    def __init__(self, root=None):
        self.root = os.path.realpath(root) if root else find_records()
        self.config = read_json(self.path("studio.json"))

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def local(self, *parts):
        """Machine-only state. Ignored by Git, never backed up."""
        p = self.path(".studio", *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p

    @property
    def restored(self):
        return read_json(self.path(".studio", "restored.json"), default={"no": True}).get("snapshot")

    # projects ---------------------------------------------------------------
    def projects(self):
        base = self.path("projects")
        if not os.path.isdir(base):
            return []
        return sorted(d for d in os.listdir(base) if os.path.exists(os.path.join(base, d, "project.md")))

    def project(self, name, drafts=None, pieces=()):
        """Match a project by id, title, a clear part of either, or the name of one of its pieces.

        `drafts` and `pieces` add what is saved on other branches, so a fresh copy finds it too."""
        drafts = drafts or {}
        ids = sorted(set(self.projects()) | set(drafts))
        if name in ids:
            return name
        want = (name or "").lower().replace(" ", "-")
        hits = []
        for p in ids:
            title = str(self.project_meta(p, drafts).get("title") or "").lower().replace(" ", "-")
            if want == title:
                return p
            if want and (want in p or want in title):
                hits.append(p)
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise StudioError(f"{name!r} could mean: {', '.join(hits)}. Say which one.")
        owners = {p for p, d, title in [*((p, d, "") for p, d in self.pieces()), *pieces]
                  if want and want in (d, f"{p}/{d}", title.lower().replace(" ", "-"))}
        if len(owners) == 1:
            return owners.pop()
        raise StudioError(f"No project called {name!r}. Projects: {', '.join(ids) or 'none yet'}.")

    def project_meta(self, pid, drafts=None):
        if drafts and pid in drafts and pid not in self.projects():
            return drafts[pid]
        return parse_md(read(self.path("projects", pid, "project.md")))[0]

    def add_project(self, pid, title, owner="", account=""):
        check_id(pid, "project id")
        path = self.path("projects", pid, "project.md")
        if os.path.exists(path):
            raise StudioError(f"Project {pid} already exists.")
        write(path, dump_md({"id": pid, "title": title, "owner": owner or None, "account": account or None,
                             "status": "active", "next_action": None, "updated": stamp()},
                            "## Rules for this project\n\n## Voice and continuity\n"))
        return path

    # pieces -----------------------------------------------------------------
    def piece_dir(self, pid, piece):
        return self.path("pieces", pid, piece)

    def pieces(self, pid=None):
        out = []
        for p in ([pid] if pid else sorted(os.listdir(self.path("pieces"))) if os.path.isdir(self.path("pieces")) else []):
            base = self.path("pieces", p)
            if os.path.isdir(base):
                out += [(p, d) for d in sorted(os.listdir(base)) if os.path.exists(os.path.join(base, d, "piece.md"))]
        return out

    def find_piece(self, piece):
        hits = [(p, d) for p, d in self.pieces() if d == piece or f"{p}/{d}" == piece]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise StudioError(f"More than one project has a piece called {piece}. Use project/piece.")
        raise StudioError(f"No piece called {piece!r} in this copy. Run `./studio resume` to look at saved drafts.")

    def load(self, pid, piece):
        return parse_md(read(os.path.join(self.piece_dir(pid, piece), "piece.md")))

    def store(self, pid, piece, meta, body):
        meta["updated"] = stamp()
        write(os.path.join(self.piece_dir(pid, piece), "piece.md"), dump_md(meta, body))

    def add_piece(self, pid, piece, title, **extra):
        check_id(piece, "piece id")
        folder = self.piece_dir(pid, piece)
        if os.path.exists(os.path.join(folder, "piece.md")):
            raise StudioError(f"Piece {piece} already exists. Continue it instead of starting a second copy.")
        meta = {"id": piece, "project": pid, "version": 1, "title": title,
                "creator": self.config.get("creator") or None,
                "account": self.project_meta(pid).get("account"), "platform": None, "audience": None,
                "format": None, "goal": None, "viewer_action": None, "stage": "idea",
                "next_action": None, "last_decision": None, "uncertain": None, "lesson_applied": None,
                "reviewed_version": None, "next_comparison": None, "media": {}}
        meta.update({k: v for k, v in extra.items() if v is not None})
        self.store(pid, piece, meta, PIECE_BODY)
        return folder

    def edit_spec(self, pid, piece):
        p = os.path.join(self.piece_dir(pid, piece), "edit.json")
        return read_json(p) if os.path.exists(p) else None

    def fingerprint(self, pid, piece, meta=None, body=None):
        """Identity of the content someone reviews: words, edit and exact media."""
        if meta is None:
            meta, body = self.load(pid, piece)
        parts = sections(body)
        return sha256_json({"text": {k: parts.get(k, "") for k in TEXT_PARTS},
                            "media": meta.get("media") or {}, "edit": self.edit_spec(pid, piece)})

    def frozen(self, pid, piece, version):
        p = os.path.join(self.piece_dir(pid, piece), "versions", f"v{version}.json")
        return read_json(p) if os.path.exists(p) else None

    def freeze(self, pid, piece):
        """Keep an exact copy of the current version. A frozen version never changes."""
        self.bump_if_changed(pid, piece)
        meta, body = self.load(pid, piece)
        v, mark = meta["version"], self.fingerprint(pid, piece, meta, body)
        old = self.frozen(pid, piece, v)
        if old:
            return old
        parts = sections(body)
        snap = {"piece": piece, "project": pid, "version": v, "fingerprint": mark, "frozen_at": stamp(),
                "text": {k: parts.get(k, "") for k in TEXT_PARTS}, "media": meta.get("media") or {},
                "edit": self.edit_spec(pid, piece)}
        write_json(os.path.join(self.piece_dir(pid, piece), "versions", f"v{v}.json"), snap)
        return snap

    def bump_if_changed(self, pid, piece):
        """Editing a version that was already frozen starts the next version."""
        meta, body = self.load(pid, piece)
        old = self.frozen(pid, piece, meta["version"])
        if old and old["fingerprint"] != self.fingerprint(pid, piece, meta, body):
            meta["version"] += 1
            if meta.get("stage") in ("in review", "approved"):
                meta["stage"] = "editing"
            self.store(pid, piece, meta, body)
            return True
        return False

    # generated files ----------------------------------------------------------
    def refresh(self):
        """Rebuild current.md for each project, and index.md. Never edit these by hand."""
        rows = []
        for pid in self.projects():
            pm = self.project_meta(pid)
            items = [(self.load(p, d)[0]) for p, d in self.pieces(pid)]
            items.sort(key=lambda m: (m.get("stage") in ("measured", "parked"), _neg(m.get("updated"))))
            top = items[0] if items else None
            write(self.path("projects", pid, "current.md"), _current(pid, pm, items))
            rows.append(f"| [{pm.get('title') or pid}](projects/{pid}/current.md) | {pm.get('status') or 'active'} | "
                        + (f"{top['id']} v{top['version']}, {top.get('stage')}" if top else "none") + " | "
                        + _cell(pm.get("next_action") or (top or {}).get("next_action") or "choose a topic") + " |")
        write(self.path("index.md"), "# Projects\n\nGenerated by `./studio save`. Edit project.md or piece.md instead.\n\n"
              "| Project | Status | Current piece | Next action |\n|---|---|---|---|\n" + "\n".join(rows) + "\n")

    def problems(self):
        """Broken records that would confuse the next session."""
        out = []
        for p, d in self.pieces():
            try:
                meta, _ = self.load(p, d)
            except StudioError as e:
                out.append(f"{p}/{d}: {e}")
                continue
            if meta.get("id") != d or meta.get("project") != p:
                out.append(f"{p}/{d}: the id or project in the header doesn't match its folder")
            if not isinstance(meta.get("version"), int):
                out.append(f"{p}/{d}: version must be a whole number")
            if meta.get("stage") not in STAGES:
                out.append(f"{p}/{d}: stage must be one of {', '.join(STAGES)}")
            for role, asset in (meta.get("media") or {}).items():
                if not os.path.exists(self.path("media", f"{asset}.json")):
                    out.append(f"{p}/{d}: {role} points to {asset}, which has no media record")
        return out


def _neg(text):
    return "".join(chr(0x10FFFF - ord(c)) for c in str(text or ""))


def _cell(text):
    return str(text).replace("|", "/").replace("\n", " ")


def _current(pid, pm, items):
    out = [f"# {pm.get('title') or pid}", "", f"Project id: `{pid}`. Status: {pm.get('status') or 'active'}.", ""]
    if pm.get("next_action"):
        out += [f"Project next action: {pm['next_action']}", ""]
    if not items:
        return "\n".join(out + ["No pieces yet.", ""])
    for n, m in enumerate(items[:8]):
        media = ", ".join(f"{k} `{v}`" for k, v in sorted((m.get("media") or {}).items())) or "none"
        folder = f"../../pieces/{pid}/{m['id']}"
        rv = m.get("reviewed_version")
        out += [f"## {'Current: ' if n == 0 else ''}{m.get('title') or m['id']}", "",
                f"- Piece: `{m['id']}`, draft v{m['version']}, {m.get('stage')}. [Open]({folder}/piece.md)",
                "- Latest reviewed version: " + (f"[v{rv}]({folder}/reviews/v{rv}.md)" if rv else "none"),
                f"- Media: {media}",
                f"- Last decision: {m.get('last_decision') or 'none recorded'}",
                f"- Uncertain: {m.get('uncertain') or 'nothing recorded'}",
                f"- Next action: {m.get('next_action') or 'not set'}", ""]
    if len(items) > 8:
        out += [f"{len(items) - 8} older pieces are in pieces/{pid}.", ""]
    return "\n".join(out)
