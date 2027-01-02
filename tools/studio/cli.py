"""Plain-language commands. Every command prints what it actually did."""
from __future__ import annotations

import argparse
import os
import sys

from . import version
from .util import StudioError, human, parse_time, read_json

HELP = """Content Studio {v}

Everyday
  ./studio resume [project]          Pick up the latest saved work
  ./studio open <project>            Continue that draft here
  ./studio save -m "what changed"    Save to the private cloud copy and check it arrived
  ./studio playbook                  Read the creator's named styles, rules and results
  ./studio scout <project>           Start today's brief with the right background
  ./studio next <project>            Say what to record or do next

Make and review
  ./studio piece <brief> <id>        Turn a finished brief into a piece
  ./studio script <id>               Check a script against your own rules
  ./studio media add <file> --role original --piece <id> --licence "..."
  ./studio library [words]           Find older imported work. Add --to <folder> to reopen one.
  ./studio render <id>               Make the edit and cover from edit.json
  ./studio review <id>               Package the exact version for review
  ./studio feedback <id> --words "..." [--change "..."]
  ./studio approve <id> --version 2 --scope edit --words "..."
  ./studio release <id> ...          Preview a release. Live publishing is off.

Learn
  ./studio result <id> <file.json>   Add one observation
  ./studio lesson <id> <file.json>   Record one decision and one test

Keep safe
  ./studio drive choose <path>       Choose the backup drive once
  ./studio backup                    Back up to the drive
  ./studio restore --to <folder>     Preview a restore. Add --apply to do it.
  ./studio setup / doctor            Set up, or find what's not connected

Run ./studio <command> -h for options."""


def _records(args):
    from .records import Records
    return Records(args.records) if getattr(args, "records", None) else Records()


def _saved(r):
    if r["state"] == "saved":
        print(f"Saved to the cloud and checked. {r['branch']} at {r['commit']}." + (f" ({r['why']})" if r["why"] else ""))
        return 0
    if r["state"] == "conflict":
        print(f"Saved, but there are now two drafts: {r['why']}.\nYours is {r['branch']} at {r['commit']}.\n"
              "Look at both with ./studio compare <piece>.")
        return 3
    print(f"NOT in the cloud yet: {r['why']}\nYour work is safe on this computer as {r['commit']}. Run ./studio save again later.")
    return 2


def cmd_resume(a):
    from .gitio import Git
    from .work import Work, summary
    r = _records(a)
    g, w = Git(r), Work(r)
    why = g.fetch()
    print("Checked the cloud just now." if not why else
          f"Working from this computer's copy: {why}. Last checked: {g.last_fetch() or 'never'}.")
    if r.restored:
        print("This is a restored copy. Publishing and schedules are off.")
    unsent = g.dirty()
    if unsent:
        print(f"Unsaved here: {len(unsent)} files. Save before switching drafts.")
    main = g.main_ref()
    saved, everything = g.draft_projects(), g.by_piece()
    pid = _find_project(r, a.project, saved, everything) if a.project else None
    groups = {k: v for k, v in everything.items() if not pid or k[0] == pid}
    code = 0
    if groups:
        print("\nDrafts not yet agreed:")
    for (p, d), group in sorted(groups.items(), key=lambda kv: kv[1][0]["saved"], reverse=True):
        m = group[0]["meta"]
        shown = g("show", f"{main}:pieces/{p}/{d}/piece.md", check=False) if main else None
        from .util import parse_md
        agreed = f"v{parse_md(shown.stdout)[0]['version']}" if shown and shown.returncode == 0 else "none"
        print(f"\n  {p} / {d}: {m.get('title')}\n    Draft v{m.get('version')}, {m.get('stage')}. Agreed copy: {agreed}.")
        if g.competing(group):
            code = 3
            print("    TWO DIFFERENT DRAFTS. Both are kept. Compare them before editing:")
            for x in group:
                print(f"      {x['ref']} v{x['meta'].get('version')}, saved {x['saved']}")
        else:
            print(f"    Where: {group[0]['ref']} at {group[0]['commit']}, saved {group[0]['saved']}")
        print(f"    Reviewed: {'v' + str(m['reviewed_version']) if m.get('reviewed_version') else 'not yet'}. "
              f"Last decision: {m.get('last_decision') or 'none recorded'}")
        print(f"    Uncertain: {m.get('uncertain') or 'nothing recorded'}")
        print(f"    Next: {m.get('next_action') or 'not set'}")
        media = m.get("media") or {}
        if media:
            print("    Media: " + ", ".join(f"{k} {v}" for k, v in sorted(media.items())))
    for o in g.other_work():
        mine = {p: f for p, f in o["files"].items() if not pid or p in (pid, "")}
        if mine:
            print(f"\nBriefs, notes and records not yet agreed, on {o['ref']}, saved {o['saved']}:")
        for p, files in sorted(mine.items()):
            print(f"  {p or 'shared records'}: {len(files)} file{'s' * (len(files) != 1)}"
                  + (f", such as {', '.join(sorted(files)[:3])}" if p else ""))
    here = r.projects()
    for p in sorted(set(saved) - set(here)):
        if not pid or p == pid:
            m = saved[p]
            print(f"\n  {m.get('title') or p} ({m.get('status') or 'active'}) is only on the saved draft {m['ref']}."
                  + (f"\n    {m['next_action']}" if m.get("next_action") else ""))
    if not pid or pid in here:
        print("\nAgreed copy:")
    for p in ([pid] if pid in here else []) if pid else here:
        meta = r.project_meta(p)
        items = sorted((r.load(*x)[0] for x in r.pieces(p)), key=lambda m: str(m.get("updated")), reverse=True)
        top = items[0] if items else None
        print(f"  {meta.get('title') or p} ({meta.get('status') or 'active'}): "
              + (f"{top['id']} v{top['version']}, {top['stage']}. Next: {top.get('next_action') or 'not set'}" if top else "no pieces yet")
              + (f"\n    {meta['next_action']}" if meta.get("next_action") else ""))
    if pid:
        c = w.context(pid)
        if c["lesson"]:
            print(f"\nLatest lesson: {c['lesson']['id']}. Test next: {c['lesson'].get('test')}")
        if c["results"]:
            print("Latest result: " + summary(c["results"][0]))
    if len(groups) == 1 and not code:
        print(f"\nContinue it with: ./studio open {next(iter(groups))[0]}")
    _read_first(g)
    return code


def cmd_playbook(a):
    """Read-only: prints the newest playbook without switching drafts."""
    from .gitio import Git
    r = _records(a)
    g = Git(r)
    why = g.fetch()
    got = g.playbook()
    if not got:
        print("There's no playbook yet. Create playbook.md in the records folder with the creator's named styles, rules and results.")
        return 1
    print(f"Playbook from {got[1]}." + (f" Not checked against the cloud: {why}." if why else "") + f"\n\n{got[0]}")


def _read_first(g):
    if g.playbook():
        print("\nBefore any script or edit, read the playbook: ./studio playbook")


def _find_project(r, name, saved, groups):
    return r.project(name, saved, [(p, d, str(v[0]["meta"].get("title") or "")) for (p, d), v in groups.items()])


def cmd_open(a):
    from .gitio import Git
    r = _records(a)
    g = Git(r)
    g.fetch()
    groups = g.by_piece()
    pid = _find_project(r, a.project, g.draft_projects(), groups)
    named = [d for (p, d) in groups if p == pid and a.project in (d, f"{p}/{d}")]
    got = g.open(pid, a.piece or (named[0] if named else None), a.branch)
    _read_first(g)
    if got["offline"]:
        print(f"Offline: {got['offline']}. This is the newest copy on this computer.")
    if got["ref"] and not got["piece"]:
        print(f"Opened {pid} from {got['ref']}. " + ("It has no pieces yet." if not r.pieces(pid) else "It has new briefs or notes, and no changed piece."))
        return
    print(f"Opened {got['piece']} from {got['ref']}. Edit pieces/{pid}/{got['piece']}/piece.md" if got["ref"]
          else "No open draft. You're on the agreed copy.")


def cmd_save(a):
    from .gitio import Git
    r = _records(a)
    if a.piece and (a.decision or a.uncertain or a.next):
        pid, piece = r.find_piece(a.piece)
        meta, body = r.load(pid, piece)
        for k, v in (("last_decision", a.decision), ("uncertain", a.uncertain), ("next_action", a.next)):
            if v:
                meta[k] = v
        r.store(pid, piece, meta, body)
    code = _saved(Git(r).save(a.message))
    if a.piece:
        _script(r, *r.find_piece(a.piece), quiet=True)
    return code


def _script(r, pid, piece, quiet=False):
    from . import scripts
    meta, body = r.load(pid, piece)
    rules = scripts.load(r, pid)
    if rules is None or (quiet and meta.get("stage") != "scripted"):
        if not quiet:
            print(f"No script rules for {pid}. Add projects/{pid}/{scripts.NAME} to use this.")
        return 0
    bad = scripts.check(body, rules)
    if bad:
        print("The script isn't ready to show. Fix:\n  " + "\n  ".join(bad))
        return 1
    if not quiet:
        print("No misses a tool can see. That doesn't mean the script is good. Only the creator decides that.")
        if rules.get("ask_yourself"):
            print("Read it aloud and answer these before showing it:\n  " + "\n  ".join(rules["ask_yourself"]))
    return 0


def cmd_script(a):
    r = _records(a)
    return _script(r, *r.find_piece(a.piece))


def cmd_compare(a):
    from .gitio import Git
    r = _records(a)
    g = Git(r)
    g.fetch()
    keys = [k for k in g.by_piece() if k[1] == a.piece] or [r.find_piece(a.piece)]
    x, y, text = g.compare(*keys[0], a.a, a.b)
    print(f"- {x}\n+ {y}\n\n{text or 'No difference in the words or the edit.'}")


def cmd_resolve(a):
    from .gitio import Git
    r = _records(a)
    g = Git(r)
    g.fetch()
    keys = [k for k in g.by_piece() if k[1] == a.piece]
    if not keys:
        raise StudioError(f"No open drafts of {a.piece}.")
    return _saved(g.resolve(*keys[0], a.keep, a.over))


def cmd_accept(a):
    from .gitio import Git
    r = _records(a)
    if not a.yes:
        print("This makes the draft you have open the agreed copy. It doesn't publish anything. Add --yes to do it.")
        return 1
    return _saved(Git(r).accept())


def cmd_project(a):
    r = _records(a)
    print("Added " + os.path.relpath(r.add_project(a.id, a.title, a.owner or "", a.account or ""), r.root))


def cmd_scout(a):
    from .work import Work
    r = _records(a)
    w = Work(r)
    pid = r.project(a.project)
    if a.check:
        bad = w.check_brief(os.path.abspath(a.check))
        print("The brief is complete." if not bad else "Still needed:\n  " + "\n  ".join(bad))
        return 1 if bad else 0
    path, new = w.start_brief(pid, "morning" if a.morning else "manual")
    rel = os.path.relpath(path, r.root)
    print(f"{'Started' if new else 'Today already has a morning brief. Continue'} {rel}\n"
          "Follow guides/scout.md, then run ./studio scout <project> --check <file>")
    from .gitio import Git
    _read_first(Git(r))


def _own_list(r, pid):
    """Show the creator's own numbered topics, if project.md names a file as `topics`. Picks nothing."""
    import re
    from .util import read
    name = r.project_meta(pid).get("topics") if pid in r.projects() else None
    if not name:
        return False
    base = os.path.realpath(r.path("projects", pid))
    path = os.path.realpath(os.path.join(base, str(name)))
    if not path.startswith(base + os.sep) or not os.path.isfile(path):
        print(f"The topic list named in projects/{pid}/project.md wasn't found: {name}")
        return False
    rows = re.findall(r"^\d+\. .+$", read(path), re.M)
    if not rows:
        return False
    print(f"The creator chooses what to make here. Their list, projects/{pid}/{name}:\n\n" + "\n".join(rows))
    return True


def cmd_next(a):
    """Read-only: looks at the agreed copy and every saved draft without switching to one."""
    from .gitio import Git
    from .util import parse_md, sections
    from .work import Work
    r = _records(a)
    g = Git(r)
    why = g.fetch()
    if why:
        print(f"Working from this computer's copy: {why}.")
    groups = g.by_piece()
    pid = _find_project(r, a.project, g.draft_projects(), groups)
    items = {x[1]: (*r.load(*x), None) for x in r.pieces(pid)}
    for (p, piece), group in groups.items():
        if p != pid:
            continue
        if g.competing(group):
            print(f"{piece} has two different drafts. Compare them first: ./studio compare {pid} {piece}")
            return 3
        ref = group[0]["ref"]
        if ref != g.branch and ref != f"origin/{g.branch}":
            items[piece] = (*parse_md(g("show", f"{ref}:pieces/{pid}/{piece}/piece.md").stdout), ref)
    live = [x for x in items.values() if x[0]["stage"] not in ("measured", "parked", "published")]
    if live:
        m, body, ref = max(live, key=lambda x: str(x[0]["updated"]))
        print(f"{m['title']} ({m['id']} v{m['version']}, {m['stage']}).\nNext: {m.get('next_action') or 'not set'}")
        if ref:
            print(f"This is a saved draft. To edit it: ./studio open {pid}")
        _read_first(g)
        blank = [k for k in ("platform", "audience", "goal") if not m.get(k)]
        if blank:
            print("Not set yet: " + ", ".join(blank))
        s = sections(body)
        for k in ("Opening", "Script", "First six seconds"):
            if s.get(k):
                print(f"\n{k}\n{s[k]}")
        return
    waiting = [(n, parse_md(g("show", f"{o['ref']}:{n}").stdout)[0]) for o in g.other_work() for n in o["files"].get(pid, [])
               if n.startswith("briefs/") and n.endswith(".md") and not n.endswith(".sources.md")]
    waiting = [x for x in waiting if not x[1].get("piece") and x[1].get("status") in (None, "", "open")]
    if waiting:
        path, meta = max(waiting, key=lambda x: x[0])
        print(f"A saved brief is waiting: {path}. Pick: {meta.get('winner') or 'not recorded'}.\nTo continue it: ./studio open {pid}")
        _read_first(g)
        return
    if _own_list(r, pid):
        _read_first(g)
        return
    les = Work(r).lessons(pid)
    _read_first(g)
    print(f"Nothing is waiting. Start with: ./studio scout {pid}" +
          (f"\nTest this next: {les[0]['test']}\nKeep the same: {les[0]['stays_fixed']}\nCompare: {les[0]['success_measure']}" if les else ""))


def cmd_piece(a):
    from .work import Work
    r = _records(a)
    print(f"Created {Work(r).brief_to_piece(os.path.abspath(a.brief), a.id)}. Next: record the take.")


def cmd_media(a):
    from .media import Media
    r = _records(a)
    m = Media(r)
    if a.do == "add":
        rec, how = m.add(a.target, a.role, a.piece, a.source, a.licence)
        words = {"duplicate": "Already stored, so nothing was sent twice", "exists": "Already in storage",
                 "sent": "Stored", "resumed": "Continued the interrupted transfer and stored"}[how]
        print(f"{words}: {rec['id']}, {rec['name']}, {human(rec['size'])}, checked byte for byte in {m.store.label}.")
    elif a.do == "get":
        path = m.get(a.target, a.to)
        print(f"Fetched and checked: {path}")
    elif a.do == "verify":
        rows = m.verify([a.target] if a.target else None)
        for rec, state in rows:
            print(f"{rec['id']} {rec['name']}: {state}")
        return 0 if all(s == "ok" for _, s in rows) else 5
    elif a.do == "private":
        rec = m.record(a.target)
        if m.store.kind != "r2":
            print("This is a practice folder, so it can't prove anything about the cloud.")
            return 2
        ok = m.store.refuses_strangers(rec["key"])
        print("A visitor with no key is refused." if ok else "PROBLEM: a visitor with no key can read this file.")
        return 0 if ok else 5


def cmd_library(a):
    from . import library
    from .media import Media
    r = _records(a)
    if a.to:
        base, rows = library.rebuild(r, Media(r), a.group or "", a.to, private=a.private)
        bad = [x for x in rows if x[1] not in ("ok", "edited")]
        print(f"{len(rows) - len(bad)} of {len(rows)} files are in {base}, checked, with their original names and folders.")
        for rel, state in rows:
            if state != "ok":
                print(f"  {rel}: {'edited in your records since the import, current version copied' if state == 'edited' else state}")
        print("Paths written inside old project files may still point to the first computer. Usage rights haven't changed.")
        return 5 if bad else 0
    found = library.find(r, a.group)
    words = (a.group or "").lower().split()
    hidden = {g: x for g, x in library.private_groups(r).items() if all(w in g.lower() for w in words)}
    for g, lists in sorted(hidden.items()):
        print(f"{g}: private, {sum(x['files'] for x in lists)} files, {human(sum(x['size'] for x in lists))}. Its file names are kept out of these records.")
    if hidden and not found:
        print("\nOpen a private folder only when the creator asks for it by name: ./studio library <name> --to <new folder> --private")
        return
    if not found:
        print("No imported folder matches.")
        return 1
    for g, files in found.items():
        cuts = sum(x["role"] == "cut" for x in files.values())
        print(f"{g}: {len(files)} files, {human(sum(x['size'] for x in files.values()))}, {cuts} cuts")
    if len(found) == 1:
        for rel, x in sorted(next(iter(found.values())).items()):
            print(f"  {rel}  ({x['role']}{', ' + x['media'] if x['media'] else ''})")
    print("\nTo open one with its original layout: ./studio library <name> --to <new folder>")


def cmd_render(a):
    from .media import Media
    from .render import check_video, render
    r = _records(a)
    pid, piece = r.find_piece(a.piece)
    r.bump_if_changed(pid, piece)
    m = Media(r)
    cut, cover = render(r, pid, piece, r.local("renders", "x")[:-2], m)
    for role, path in (("cut", cut), ("cover", cover)):
        rec, how = m.add(path, role, f"{pid}/{piece}", source="render", licence="made here")
        print(f"{role}: {rec['id']}, {human(rec['size'])}, stored and checked")
    rows = check_video(cut, r.edit_spec(pid, piece))
    for name, ok, detail in rows:
        print(f"  {'pass ' if ok else 'CHECK'} {name}: {detail}")
    print(f"Local copies: {cut}\n              {cover}")
    return 0 if all(x[1] for x in rows) else 1


def cmd_review(a):
    from .work import Work
    r = _records(a)
    path, failed = Work(r).prepare_review(*r.find_piece(a.piece))
    print(f"Ready to review: {os.path.relpath(path, r.root)}")
    for name, _, detail in failed:
        print(f"  Check before approving: {name} ({detail})")


def cmd_feedback(a):
    from .work import Work
    r = _records(a)
    v = Work(r).feedback(*r.find_piece(a.piece), a.words, a.change)
    print(f"Saved your feedback on v{v}. Editing the piece now starts v{v + 1}.")


def cmd_approve(a):
    from .work import Work
    r = _records(a)
    rec = Work(r).approve(*r.find_piece(a.piece), a.version, a.scope, a.words, a.account, a.platform, a.audience, a.at)
    print(f"Recorded approval of v{rec['version']} for {rec['scope']}. Nothing was published.")


def cmd_release(a):
    from .work import Work
    r = _records(a)
    pid, piece = r.find_piece(a.piece)
    w = Work(r)
    plan = w.release_plan(pid, piece, a.version, a.account, a.platform, a.audience, a.at, a.live_check)
    print(f"Piece      {piece} v{a.version} ({plan['fingerprint'][:12]})\nAccount    {a.account} on {a.platform}\n"
          f"Audience   {a.audience}\nTime       {plan['publish_at']}\nVideo      {plan['cut']}\nCover      {plan['cover']}\n"
          f"Automation {plan['automation']}\nCaption\n  " + plan["caption"].replace("\n", "\n  "))
    if a.simulate or a.live:
        rec, new = w.publish(plan, pid, live=a.live)
        print(f"\n{'Simulated release recorded' if new else 'Already recorded, so nothing was repeated'}: {rec['key']}. Nothing went out.")
        return
    print("\n" + ("Stops:\n  " + "\n  ".join(plan["stops"]) if plan["stops"] else "No stops found. This is still only a preview."))
    return 7 if plan["stops"] else 0


def cmd_live(a):
    """Record a release that already happened somewhere else."""
    from .util import append_jsonl, stamp
    from .work import Work
    r = _records(a)
    pid, piece = r.find_piece(a.piece)
    snap = r.frozen(pid, piece, a.version)
    if not snap:
        raise StudioError(f"v{a.version} has no frozen copy.")
    for x in Work(r).receipts(pid, piece):
        if x.get("platform_post") == a.post_id and x["platform"] == a.platform:
            print("That release is already recorded.")
            return
    append_jsonl(os.path.join(r.piece_dir(pid, piece), "receipts.jsonl"),
                 {"key": f"live-{a.platform}-{a.post_id}", "state": "live", "at": stamp(), "live_url": a.url, "platform_post": a.post_id,
                  "version": a.version, "fingerprint": snap["fingerprint"], "account": a.account, "platform": a.platform,
                  "audience": a.audience, "publish_at": stamp(parse_time(a.at)), "cut": snap["media"].get("cut"),
                  "cover": snap["media"].get("cover")})
    meta, body = r.load(pid, piece)
    meta.update(stage="published", next_action="Read results at 24 hours")
    r.store(pid, piece, meta, body)
    print("Recorded.")


def cmd_result(a):
    from .work import Work, summary
    r = _records(a)
    pid, piece = r.find_piece(a.piece)
    w = Work(r)
    data = read_json(a.file)
    if "posts" in data:
        n = 0
        for rec in w.receipts(pid, piece):
            for p in data["posts"]:
                if rec["state"] == "live" and p.get("post_id") == rec["platform_post"] and p["platform"] == rec["platform"]:
                    s, more = p.get("stats") or {}, p.get("more") or {}
                    row, new = w.add_result(pid, piece, {
                        "version": rec["version"], "platform": rec["platform"], "account": rec["account"],
                        "audience": rec["audience"], "published_at": p["published_at"], "observed_at": data["observed_at"],
                        "metrics_updated_at": p.get("updated_at"), "reach": more.get("reach"), "views": s.get("views"),
                        "avg_view_seconds": more.get("avg_view_seconds"), "shares": s.get("shares"), "saves": s.get("saves"),
                        "format": r.load(pid, piece)[0].get("format"), "source": "publishing service"})
                    n += new
                    print(summary(row))
        print(f"{n} new observations.")
        return
    row, new = w.add_result(pid, piece, data)
    print(("Added: " if new else "Already recorded: ") + summary(row))
    c = w.comparable(row, pid)
    print(f"Comparable pieces: {len(c)}." + ("" if c else " Not enough evidence to say why it did well or badly."))
    for o in c:
        print(f"  {o['piece']} v{o['version']}: {summary(o)}")


def cmd_lesson(a):
    from .work import Work
    r = _records(a)
    pid, piece = r.find_piece(a.piece)
    d = read_json(a.file)
    try:
        path = Work(r).add_lesson(d["id"], pid, piece, d["version"], d["test"], d["stays_fixed"], d["success_measure"],
                                  d["review_date"], d["observation"], d["explanation"], d["alternative"], d.get("status", "hypothesis"))
    except KeyError as e:
        raise StudioError(f"The lesson needs {e}.")
    print(f"Saved {os.path.relpath(path, r.root)}")


def cmd_drive(a):
    from . import backup
    if a.do == "choose":
        d = backup.choose(a.path)
        enc = {True: "encrypted", False: "NOT encrypted. Private material belongs on an encrypted drive",
               None: "encryption couldn't be checked"}[d["encrypted"]]
        print(f"Backup drive chosen: {d['path']}, {human(d['free'])} free, {enc}."
              + (" SIMULATED, not a real drive." if d["simulated"] else ""))
    else:
        print(backup.status())


def cmd_backup(a):
    from .backup import backup
    snap, d = backup(_records(a))
    held = [m for m in snap["media"] if m["held"]]
    print(f"Verified snapshot {snap['name']}{' on a SIMULATED drive' if d['simulated'] else ''}.")
    for n, r in snap["repositories"].items():
        print(f"  {n}: {len(r['refs'])} branches and tags with full history")
    print(f"  Media: {len(held)} files, {human(sum(m['size'] for m in held))}")
    for m in snap["missing"]:
        print(f"  MISSING: {m['name']}: {m['why']}")
    for g in snap["not_captured"]:
        print(f"  Not captured: {g}")
    return 5 if snap["missing"] else 0


def cmd_restore(a):
    from . import backup
    source = a.source
    if a.source == "cloud":
        r = _records(a)
    else:
        r = None
    plan = backup.plan_restore(r, source, a.to, a.project, a.snapshot)
    print(f"From        {'the cloud, latest saved state' if source == 'cloud' else 'drive snapshot ' + plan['snapshot']}\n"
          f"Dated       {plan['at']}\nRestoring   {'project ' + a.project + ', plus all text records' if a.project else 'everything'}\n"
          f"To          {plan['dest']}\nNeeds       {human(plan['need'])} of {human(plan['free'])} free\nMedia       {len(plan['media'])} files")
    for m in plan["missing"]:
        print(f"Missing     {m['name']}: {m['why']}")
    for t, ok in plan["tools"].items():
        if not ok:
            print(f"Install     {t}")
    print("Afterwards  Sign in to GitHub and private storage again. Publishing and schedules stay off.")
    if not a.apply:
        print("\nThis is a preview. Nothing was written. Add --apply to restore.")
        return
    home, lost, rows = backup.restore(r, plan)
    print("\nReadiness test")
    for name, ok, detail in rows:
        print(f"  {'pass' if ok else 'FAIL'} {name}: {detail}")
    for x in lost:
        print(f"  FAIL {x}")
    print(f"Open {home.root}")
    return 0 if all(x[1] for x in rows) and not lost else 5


def cmd_import(a):
    from . import importer
    r = _records(a)
    if a.unattended:
        if not a.approve:
            raise StudioError("Preview first. Then add --approve with the code, together with --unattended.")
        from .gitio import Git
        got = importer.run_unattended(r, a.approve, a.if_changed == "current", say=lambda x: print(x, flush=True),
                                      save=lambda: Git(r).save(f"Import {a.approve}"))
        print(f"\nImported and checked {got['done']} files, {human(got['bytes'])}. {len(got['failed'])} left out. {got['left']} still to go.")
        for f in got["changed"]:
            print(f"  changed after the preview, current version saved: {f['group']}/{f['from']}")
        for f in got["failed"]:
            print(f"  left out: {f['group']}/{'a private file' if f.get('private') else f['from']}: {f['why']}")
        return 6 if got["left"] else 5 if got["failed"] else 0
    if a.approve:
        got = importer.apply(r, a.plan, a.approve)
        if got["already"]:
            print("That batch was already imported. Nothing was repeated.")
            return
        print(f"Imported and checked {got['done']} files. {len(got['failed'])} exceptions." +
              (f" {got['same']} repeats noted, nothing sent twice." if got["same"] else ""))
        for f in got["failed"]:
            print(f"  {f['group']}/{f['from']}: {f['why']}")
        return 5 if got["failed"] else 0
    print(importer.show(importer.preview(r, a.plan)))
    print("\nThis is a preview. Nothing was copied. To import exactly this, add --approve with the code above.")


def cmd_automations(a):
    from . import schedules
    from .work import Work
    r = _records(a)
    rows, overlaps = schedules.inventory(r)
    from collections import Counter
    for (kind, state), n in sorted(Counter((x["kind"], x["state"]) for x in rows).items()):
        print(f"{kind}: {n} {state}")
    for (acct, plat, word), group in overlaps:
        print(f"Overlap: {len(group)} active rules on {acct} ({plat}) use {word}")
    print("\nReplacement schedules")
    for sid, state, output in schedules.tick(r, Work(r), run=a.run):
        print(f"  {sid}: {state}  ({output})")


def cmd_setup(a):
    from . import setup
    if a.undo:
        names = setup.undo(a.to, a.apply)
        print(f"{'Removed' if a.apply else 'Would remove'} {len(names)} untouched setup files." + ("" if a.apply else " Add --apply to do it."))
        return
    p = setup.plan(a.to, a.creator, a.time_zone, a.github, a.create_remote)
    print(f"Private records folder: {p['dest']}\nCost: {p['cost']}")
    files = [s["what"] for s in p["steps"] if s["do"] == "create file"]
    if files:
        print(f"Create {len(files)} files, including {', '.join(files[:4])}")
    for s in p["steps"]:
        if s["do"] != "create file":
            print(f"{s['do'].capitalize()}: {s['what']}")
    for n in p["notes"]:
        print(f"Note: {n}")
    if not p["steps"]:
        print("Everything is already in place. Nothing to do.")
        return
    if not a.apply:
        print("\nThis is a preview. Nothing was changed. Add --apply to do it.")
        return
    r = setup.apply(p)
    print(f"\nDone. Next: cd {r.root} and run doctor.")


def cmd_doctor(a):
    from . import setup
    try:
        r = _records(a)
    except StudioError:
        r = None
    rows = setup.doctor(r)
    for name, state, detail in rows:
        print(f"{state:12} {name}: {detail}")
    return 1 if any(x[1] == "problem" for x in rows) else 0


def cmd_check(a):
    r = _records(a)
    bad = r.problems()
    print("All records are readable." if not bad else "\n".join(bad))
    return 1 if bad else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(HELP.format(v=version()))
        return 0
    p = argparse.ArgumentParser(prog="studio", add_help=False)
    sub = p.add_subparsers(dest="cmd", metavar="command")

    def add(name, fn, *spec):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--records", help="private records folder, if it isn't found automatically")
        for flags, kw in spec:
            s.add_argument(*flags.split(), **kw)

    piece = ("piece", {})
    add("resume", cmd_resume, ("project", {"nargs": "?"}))
    add("open", cmd_open, ("project", {}), ("--piece", {}), ("--branch", {}))
    add("save", cmd_save, ("-m --message", {"default": ""}), ("--piece", {}), ("--decision", {}), ("--uncertain", {}), ("--next", {}))
    add("compare", cmd_compare, piece, ("a", {"nargs": "?"}), ("b", {"nargs": "?"}))
    add("resolve", cmd_resolve, piece, ("--keep", {"required": True}), ("--over", {"required": True}))
    add("accept", cmd_accept, ("--yes", {"action": "store_true"}))
    add("project", cmd_project, ("id", {}), ("title", {}), ("--owner", {}), ("--account", {}))
    add("scout", cmd_scout, ("project", {}), ("--morning", {"action": "store_true"}), ("--check", {}))
    add("next", cmd_next, ("project", {}))
    add("playbook", cmd_playbook)
    add("piece", cmd_piece, ("brief", {}), ("id", {}))
    add("script", cmd_script, piece)
    add("media", cmd_media, ("do", {"choices": ["add", "get", "verify", "private"]}), ("target", {"nargs": "?"}),
        ("--role", {"default": "original"}), ("--piece", {}), ("--source", {}), ("--licence", {}), ("--to", {}))
    add("render", cmd_render, piece)
    add("review", cmd_review, piece)
    add("feedback", cmd_feedback, piece, ("--words", {"required": True}), ("--change", {}))
    add("approve", cmd_approve, piece, ("--version", {"type": int, "required": True}),
        ("--scope", {"choices": ["edit", "release"], "required": True}), ("--words", {"required": True}),
        ("--account", {}), ("--platform", {}), ("--audience", {}), ("--at", {}))
    where = [("--version", {"type": int, "required": True}), ("--account", {"required": True}), ("--platform", {"required": True}),
             ("--audience", {"required": True}), ("--at", {"required": True})]
    add("release", cmd_release, piece, *where, ("--live-check", {}), ("--simulate", {"action": "store_true"}), ("--live", {"action": "store_true"}))
    add("record-live", cmd_live, piece, *where, ("--post-id", {"required": True}), ("--url", {}))
    add("result", cmd_result, piece, ("file", {}))
    add("lesson", cmd_lesson, piece, ("file", {}))
    add("drive", cmd_drive, ("do", {"choices": ["choose", "status"]}), ("path", {"nargs": "?"}))
    add("backup", cmd_backup)
    add("restore", cmd_restore, ("--to", {"required": True}), ("--from", {"dest": "source", "default": "cloud"}), ("--project", {}),
        ("--snapshot", {}), ("--apply", {"action": "store_true"}))
    add("library", cmd_library, ("group", {"nargs": "?"}), ("--to", {}), ("--private", {"action": "store_true"}))
    add("import", cmd_import, ("plan", {}), ("--approve", {}), ("--unattended", {"action": "store_true"}),
        ("--if-changed", {"choices": ["skip", "current"], "default": "skip"}))
    add("automations", cmd_automations, ("--run", {"action": "store_true"}))
    add("setup", cmd_setup, ("--to", {"default": os.path.join(os.path.dirname(_root()), "studio-records")}),
        ("--creator", {"default": "Your name"}), ("--time-zone", {"default": "America/New_York"}), ("--github", {}),
        ("--create-remote", {"action": "store_true"}), ("--apply", {"action": "store_true"}), ("--undo", {"action": "store_true"}))
    add("doctor", cmd_doctor)
    add("check", cmd_check)
    args = p.parse_args(argv)
    if not args.cmd:
        print(HELP.format(v=version()))
        return 0
    try:
        return args.fn(args) or 0
    except StudioError as e:
        print(str(e), file=sys.stderr)
        return e.code


def _root():
    from . import ROOT
    return ROOT
