"""Briefs, reviews, approvals, release previews, results and lessons."""
from __future__ import annotations

import os
import re
from zoneinfo import ZoneInfo

from . import scripts
from .media import Media
from .render import check_video
from .util import (StudioError, append_jsonl, check_id, dump_md, human, now, parse_md, parse_time, read, read_json,
                   read_jsonl, sections, set_section, sha256_json, stamp, write, write_json)

IDEA_FIELDS = ["Viewer payoff", "Visible proof", "Timeliness", "Save or share reason", "Uncertainty"]


class Work:
    def __init__(self, records):
        self.r = records
        self.tz = ZoneInfo(records.config.get("time_zone") or "America/New_York")

    def today(self):
        return now().astimezone(self.tz)

    # context ---------------------------------------------------------------------
    def briefs(self, pid=None):
        out = []
        base = self.r.path("briefs")
        for p in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            folder = os.path.join(base, p)
            if (pid and p != pid) or not os.path.isdir(folder):
                continue
            for n in os.listdir(folder):
                if n.endswith(".md") and not n.endswith(".sources.md"):
                    meta, body = parse_md(read(os.path.join(folder, n)))
                    out.append(dict(meta, path=f"briefs/{p}/{n}", winner=meta.get("winner")))
        return sorted(out, key=lambda b: str(b.get("created")), reverse=True)

    def lessons(self, pid=None, active=True):
        out = []
        base = self.r.path("lessons")
        for n in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            if not n.endswith(".md") or n == "README.md":
                continue
            meta, body = parse_md(read(os.path.join(base, n)))
            if active and meta.get("status") in ("retired", "replaced"):
                continue
            if pid and meta.get("project") not in (pid, "all"):
                continue
            out.append(dict(meta, path=f"lessons/{n}", text=sections(body)))
        return sorted(out, key=lambda m: str(m.get("date")), reverse=True)

    def latest(self, kind):
        """Newest file in analytics/<kind>, by the date in its name, and its age in days."""
        base = self.r.path("analytics", kind)
        dated = []
        for n in os.listdir(base) if os.path.isdir(base) else []:
            m = re.match(r"(\d{4}-\d{2}-\d{2})", n)
            if m:
                dated.append((m.group(1), n))
        if not dated:
            return None
        day, name = max(dated)
        age = (self.today().date() - parse_time(day + "T00:00:00Z").date()).days
        return {"path": f"analytics/{kind}/{name}", "age": age}

    def context(self, pid):
        def old(item, limit):
            if not item:
                return "not available"
            days = f"{item['age']} day{'s' if item['age'] != 1 else ''} old"
            return f"{item['path']} ({days}{', stale' if item['age'] > limit else ''})"
        recent = []
        for p, d in self.r.pieces(pid):
            rows = read_jsonl(os.path.join(self.r.piece_dir(p, d), "results.jsonl"))
            if rows:
                recent.append(rows[-1])
        recent.sort(key=lambda o: o["observed_at"], reverse=True)
        les = self.lessons(pid)
        return {"briefs": self.briefs(pid)[:7], "results": recent[:5], "lesson": les[0] if les else None,
                "scan": old(self.latest("scans"), 2), "scorecard": old(self.latest("scorecards"), 9)}

    # briefs ----------------------------------------------------------------------
    def start_brief(self, pid, kind="manual"):
        t = self.today()
        day = t.strftime("%Y-%m-%d")
        if kind == "morning":
            if t.hour < 8:
                raise StudioError(f"The morning brief starts at 8:00 a.m. It's {t:%H:%M} now.", 3)
            name = f"{day}-morning"
        else:
            name = f"{day}-manual-{t:%H%M%S}"
        path = self.r.path("briefs", pid, name + ".md")
        if os.path.exists(path):
            return path, False
        c = self.context(pid)
        lesson = c["lesson"]
        meta = {"project": pid, "kind": kind, "day": day, "created": stamp(), "status": "open",
                "lesson_applied": lesson["id"] if lesson else None, "winner": None, "piece": None}
        ideas = "\n\n".join(f"### {n}. \n\n" + "\n".join(f"- {f}:" for f in IDEA_FIELDS) for n in (1, 2, 3))
        inputs = [f"- Recent briefs read: {len(c['briefs'])}"]
        inputs += [f"  - {b['path']} ({b.get('kind')}): {b.get('winner') or 'no pick recorded'}" for b in c["briefs"]]
        inputs += [f"- Recent results: {len(c['results'])}"]
        inputs += [f"  - {o['piece']} v{o['version']}: {summary(o)}" for o in c["results"]]
        inputs += [f"- Trend scan: {c['scan']}", f"- Weekly scorecard: {c['scorecard']}",
                   "- Paid research: off" if not (self.r.config.get("research") or {}).get("paid") else "- Paid research: allowed"]
        body = (f"## Inputs\n\n" + "\n".join(inputs) + f"\n\n## Ideas\n\n{ideas}\n\n## Script\n\n## Opening shot\n\n"
                "## First six seconds\n\n## How the lesson was applied\n\n"
                + (f"Lesson {lesson['id']}: {lesson.get('test') or ''}\n" if lesson else "No earlier lesson exists yet.\n"))
        write(path, dump_md(meta, body))
        write(path[:-3] + ".sources.md", f"# Sources for {name}\n\n| Claim | Source | Date checked | Primary? | Uncertainty |\n|---|---|---|---|---|\n")
        return path, True

    def check_brief(self, path):
        meta, body = parse_md(read(path))
        s, bad = sections(body), []
        ideas = re.split(r"(?m)^### ", s.get("Ideas", ""))[1:]
        if len(ideas) != 3:
            bad.append(f"Rank three ideas. There are {len(ideas)}.")
        for n, idea in enumerate(ideas, 1):
            if not re.sub(r"^\d+\.\s*", "", idea.splitlines()[0]).strip():
                bad.append(f"Idea {n} has no title.")
            for f in IDEA_FIELDS:
                if not re.search(rf"(?m)^- {f}: *\S", idea):
                    bad.append(f"Idea {n} is missing: {f.lower()}.")
        for part in ("Script", "Opening shot", "First six seconds"):
            if not s.get(part):
                bad.append(f"Missing: {part.lower()}.")
        if not meta.get("winner"):
            bad.append("Name the winner in the header.")
        lesson = meta.get("lesson_applied")
        if lesson and lesson not in [x["id"] for x in self.lessons(active=False)]:
            bad.append(f"Lesson {lesson} has no record.")
        tests = {f"Lesson {x['id']}: {x.get('test')}" for x in self.lessons(active=False)}
        how = "\n".join(x for x in s.get("How the lesson was applied", "").splitlines() if x.strip() not in tests).strip()
        if lesson and not how:
            bad.append("Say how the lesson was applied, or why it wasn't.")
        src = path[:-3] + ".sources.md"
        if not os.path.exists(src) or read(src).count("\n|") < 3:
            bad.append("Add at least one checked source to the separate sources file.")
        rules = scripts.load(self.r, meta["project"]) if meta.get("project") else None
        if rules and s.get("Script"):
            bad += scripts.check(body, rules)
        return bad + self.style(s.get("Script", ""))

    def style(self, text):
        """Creator-specific wording rules live in private records, not in this tool."""
        bad = []
        for rule in (self.r.config.get("style") or {}).get("avoid") or []:
            if re.search(rule["pattern"], text):
                bad.append(rule.get("say") or f"Avoid wording that matches {rule['pattern']}.")
        if re.search(r"https?://", text):
            bad.append("Keep links out of the spoken script.")
        return bad

    def brief_to_piece(self, path, piece):
        bad = self.check_brief(path)
        if bad:
            raise StudioError("Finish the brief first:\n  " + "\n  ".join(bad))
        meta, body = parse_md(read(path))
        s = sections(body)
        idea = re.search(rf"(?m)^### {re.escape(str(meta['winner']))}\. *(\S.*)$", body)
        self.r.add_piece(meta["project"], piece, idea.group(1).strip() if idea else str(meta["winner"]), stage="scripted",
                         next_action="Record the take", lesson_applied=meta.get("lesson_applied"))
        pm, pb = self.r.load(meta["project"], piece)
        for name, src in (("Opening", "Opening shot"), ("Script", "Script"), ("First six seconds", "First six seconds")):
            pb = set_section(pb, name, s[src])
        for name in ("Opening payoff", (scripts.load(self.r, meta["project"]) or {}).get("sources_section")):
            if name and s.get(name):
                pb = set_section(pb, name, s[name])
        pb = set_section(pb, "Evidence", f"See {os.path.relpath(path, self.r.root)[:-3]}.sources.md")
        self.r.store(meta["project"], piece, pm, pb)
        meta["piece"], meta["status"] = piece, "scripted"
        write(path, dump_md(meta, body))
        return piece

    # reviews ----------------------------------------------------------------------
    def prepare_review(self, pid, piece, media=None):
        media = media or Media(self.r)
        meta, body = self.r.load(pid, piece)
        have = meta.get("media") or {}
        missing = [r for r in ("cut", "cover") if r not in have]
        s = sections(body)
        if not s.get("Caption"):
            missing.append("caption text")
        if missing:
            raise StudioError(f"Not ready for review. Missing: {', '.join(missing)}.")
        snap = self.r.freeze(pid, piece)
        v = snap["version"]
        checks = []
        spec = snap["edit"]
        if spec:
            checks += check_video(media.get(have["cut"]), spec)
        for role, asset in sorted(have.items()):
            rec = media.record(asset)
            if role in ("asset", "original") and not rec.get("licence"):
                checks.append((f"Permission to use {role}", False, "not recorded"))
        for c in (spec or {}).get("clips") or []:
            lic = media.record(c["asset"]).get("licence")
            checks.append((f"Permission to use {c['asset']}", bool(lic), lic or "not recorded"))
        limit = {"instagram": 2200, "tiktok": 2200, "youtube": 5000, "threads": 500, "x": 280,
                 "linkedin": 3000, "facebook": 63206}.get(str(meta.get("platform") or "").lower())
        n = len(s["Caption"])
        checks.append(("Caption length", not limit or n <= limit, f"{n} characters" + (f" of {limit}" if limit else ", platform not set")))
        tags = len(re.findall(r"(?<!\w)#\w+", s["Caption"]))
        checks.append(("Wording rules", not self.style(s["Script"] + "\n" + s["Caption"].split("http")[0]), f"{tags} hashtags"))
        failed = [c for c in checks if not c[1]]
        rows = "\n".join(f"| {a} | {'pass' if ok else 'CHECK'} | {d} |" for a, ok, d in dict.fromkeys(checks))
        path = os.path.join(self.r.piece_dir(pid, piece), "reviews", f"v{v}.md")
        if not os.path.exists(path):
            write(path, dump_md({"piece": piece, "version": v, "fingerprint": snap["fingerprint"], "prepared": stamp(),
                                 "status": "waiting for review"},
                  f"## What to look at\n\n- Edit: `{have['cut']}`, {human(media.record(have['cut'])['size'])}\n- Cover: `{have['cover']}`\n"
                  f"\n## Caption\n\n{s['Caption']}\n\n## Promised resource\n\n{s.get('Resource') or 'None.'}\n"
                  f"\n## Checks\n\n| Check | Result | Detail |\n|---|---|---|\n{rows}\n"
                  f"\n## Separate proposal: audience automation\n\n{s.get('Automation proposal') or 'None proposed.'}\n\n"
                  "Approving the edit does not approve this proposal or a release.\n\n## Feedback\n"))
        meta, body = self.r.load(pid, piece)
        meta.update(stage="in review", next_action=f"Review v{v}")
        self.r.store(pid, piece, meta, body)
        return path, failed

    def feedback(self, pid, piece, words, change=None):
        meta, body = self.r.load(pid, piece)
        v = self._latest_review(pid, piece)
        path = os.path.join(self.r.piece_dir(pid, piece), "reviews", f"v{v}.md")
        rm, rb = parse_md(read(path))
        old = sections(rb).get("Feedback", "")
        note = f"- {stamp()}: \"{words}\"" + (f"\n  - Change to make: {change}" if change else "")
        rm["status"] = "changes requested"
        write(path, dump_md(rm, set_section(rb, "Feedback", (old + "\n" + note).strip())))
        meta.update(reviewed_version=v, last_decision=change or words, stage="editing",
                    next_action=change or "Make the requested change")
        self.r.store(pid, piece, meta, body)
        return v

    def _latest_review(self, pid, piece):
        base = os.path.join(self.r.piece_dir(pid, piece), "reviews")
        vs = [int(n[1:-3]) for n in os.listdir(base) if re.fullmatch(r"v\d+\.md", n)] if os.path.isdir(base) else []
        if not vs:
            raise StudioError("Nothing has been prepared for review yet.")
        return max(vs)

    def approve(self, pid, piece, version, scope, words, account=None, platform=None, audience=None, when=None):
        """Record what the creator said. This never publishes anything."""
        snap = self.r.frozen(pid, piece, version)
        if not snap or not os.path.exists(os.path.join(self.r.piece_dir(pid, piece), "reviews", f"v{version}.md")):
            raise StudioError(f"Version {version} was never prepared for review, so it can't be approved.")
        if not words.strip():
            raise StudioError("Record the creator's own words for this approval.")
        if scope == "release" and not (account and platform and audience and when):
            raise StudioError("A release approval needs the account, platform, audience and time.")
        rec = {"version": version, "fingerprint": snap["fingerprint"], "scope": scope, "words": words, "at": stamp(),
               "account": account, "platform": platform, "audience": audience,
               "publish_at": stamp(parse_time(when)) if when else None}
        append_jsonl(os.path.join(self.r.piece_dir(pid, piece), "approvals.jsonl"), rec)
        meta, body = self.r.load(pid, piece)
        meta.update(reviewed_version=version, last_decision=f"Approved v{version} for {scope}: {words}",
                    next_action="Prepare distribution" if scope == "edit" else "Release this exact version")
        if meta["version"] == version:
            meta["stage"] = "approved"
        self.r.store(pid, piece, meta, body)
        return rec

    # distribution -----------------------------------------------------------------
    def release_plan(self, pid, piece, version, account, platform, audience, when, live_file):
        """Exactly what would go out, and every reason not to. Changes nothing."""
        snap = self.r.frozen(pid, piece, version)
        if not snap:
            raise StudioError(f"Version {version} has no frozen review copy.")
        when = stamp(parse_time(when))
        stops = []
        match = [a for a in read_jsonl(os.path.join(self.r.piece_dir(pid, piece), "approvals.jsonl"))
                 if a["scope"] == "release" and a["fingerprint"] == snap["fingerprint"]
                 and (a["account"], a["platform"], a["audience"], a["publish_at"]) == (account, platform, audience, when)]
        if not match:
            stops.append("No release approval for this exact version, account, platform, audience and time.")
        if self.r.load(pid, piece)[0]["version"] != version:
            stops.append(f"A newer draft exists. This would send v{version}.")
        if self.r.restored:
            stops.append("This is a restored copy. Publishing stays off here.")
        if parse_time(when) < now():
            stops.append("That time has already passed. Choose a new one.")
        stops += self._live_check(live_file, account, platform, snap)
        for rec in self.receipts(pid, piece):
            if (rec["account"], rec["platform"]) == (account, platform) and rec["state"] != "failed":
                stops.append(f"Already sent to {account} on {platform}: {rec['state']}, {rec['at']}.")
        return {"piece": piece, "version": version, "fingerprint": snap["fingerprint"], "account": account,
                "platform": platform, "audience": audience, "publish_at": when, "caption": snap["text"]["Caption"],
                "cut": snap["media"].get("cut"), "cover": snap["media"].get("cover"),
                "automation": snap["text"]["Automation proposal"] or "none", "stops": stops}

    def _live_check(self, path, account, platform, snap):
        if not path:
            return ["Pending and live posts haven't been checked."]
        d = read_json(path)
        if (now() - parse_time(d["checked_at"])).total_seconds() > 900:
            return ["The check of pending and live posts is more than 15 minutes old. Read them again."]
        want, out = _plain(snap["text"]["Caption"])[:120], []
        for p in d["posts"]:
            for dest in p.get("destinations") or [p]:
                who = str(dest.get("account_handle") or dest.get("account") or "")
                if dest.get("platform") == platform and who.lstrip("@") == account.lstrip("@") \
                        and want and _plain(p.get("caption") or "")[:120] == want[:len(_plain(p.get("caption") or "")[:120])] \
                        and p.get("caption"):
                    out.append(f"A matching post is already {p.get('status') or 'live'} on {platform}. Check it before doing anything.")
        return out

    def receipts(self, pid, piece):
        return read_jsonl(os.path.join(self.r.piece_dir(pid, piece), "receipts.jsonl"))

    def publish(self, plan, pid, live=False):
        """Simulated publisher. The live path has no code behind it on purpose."""
        if live:
            raise StudioError("Live publishing is off in this version. Nothing was sent. Release approved work in your "
                              "publishing service, then record the live link.", 7)
        key = sha256_json([plan[k] for k in ("piece", "fingerprint", "account", "platform")])[:20]
        for rec in self.receipts(pid, plan["piece"]):
            if rec["key"] == key:
                return rec, False
        if plan["stops"]:
            raise StudioError("Not released:\n  " + "\n  ".join(plan["stops"]), 7)
        rec = {"key": key, "state": "simulated", "at": stamp(), "live_url": None, "platform_post": None,
               **{k: plan[k] for k in ("version", "fingerprint", "account", "platform", "audience", "publish_at", "cut", "cover")}}
        append_jsonl(os.path.join(self.r.piece_dir(pid, plan["piece"]), "receipts.jsonl"), rec)
        return rec, True

    # results ------------------------------------------------------------------------
    METRICS = ["duration", "reach", "views", "avg_view_seconds", "six_second_retention", "shares", "saves",
               "attributed_follows", "requests", "completions", "unique_clicks", "failures"]
    AUDIENCES = ["trial", "public", "mixed", "limited", "unknown"]

    def add_result(self, pid, piece, obs):
        for k in ("version", "platform", "account", "audience", "published_at", "observed_at"):
            if not obs.get(k):
                raise StudioError(f"The observation needs {k}. Use \"unknown\" for audience if it isn't recorded.")
        if obs["audience"] not in self.AUDIENCES:
            raise StudioError(f"Audience must be one of: {', '.join(self.AUDIENCES)}")
        unknown = set(obs) - set(self.METRICS) - {"version", "platform", "account", "audience", "format", "published_at",
                                                  "observed_at", "metrics_updated_at", "illustrative", "source"}
        if unknown:
            raise StudioError(f"Not kept in results: {', '.join(sorted(unknown))}. Never store people or messages here.")
        row = {k: obs.get(k) for k in self.METRICS}
        for k, v in row.items():
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
                raise StudioError(f"{k} must be a number, or left out when unknown.")
        pub, seen = parse_time(obs["published_at"]), parse_time(obs["observed_at"])
        if seen < pub:
            raise StudioError("The observation is earlier than the publication.")
        row.update({k: obs.get(k) for k in ("version", "platform", "account", "audience", "format", "source")})
        row.update(piece=piece, published_at=stamp(pub), observed_at=stamp(seen),
                   metrics_updated_at=obs.get("metrics_updated_at"), age_hours=round((seen - pub).total_seconds() / 3600, 1),
                   illustrative=bool(obs.get("illustrative")))
        path = os.path.join(self.r.piece_dir(pid, piece), "results.jsonl")
        same = ("platform", "account", "observed_at")
        if any(all(o[k] == row[k] for k in same) for o in read_jsonl(path)):
            return row, False
        append_jsonl(path, row)
        meta, body = self.r.load(pid, piece)
        if meta["stage"] not in ("parked",):
            meta.update(stage="measured", next_action="Record one lesson and one thing to test")
            self.r.store(pid, piece, meta, body)
        return row, True

    def comparable(self, row, pid):
        """Same account, platform, audience and format, read at nearly the same age."""
        out = []
        for p, d in self.r.pieces(pid):
            if d == row["piece"]:
                continue
            for o in read_jsonl(os.path.join(self.r.piece_dir(p, d), "results.jsonl")):
                if all(o.get(k) == row.get(k) for k in ("account", "platform", "audience", "format")) \
                        and row.get("format") and row["audience"] not in ("mixed", "unknown") \
                        and abs(o["age_hours"] - row["age_hours"]) <= max(2, row["age_hours"] * 0.15):
                    out.append(o)
        return out

    def add_lesson(self, lid, pid, piece, version, test, fixed, measure, review, observation, explanation, alternative,
                   status="hypothesis"):
        check_id(lid, "lesson id")
        path = self.r.path("lessons", lid + ".md")
        if os.path.exists(path):
            raise StudioError(f"Lesson {lid} already exists. Add a new one that names it instead.")
        write(path, dump_md({"id": lid, "date": self.today().strftime("%Y-%m-%d"), "status": status, "project": pid, "piece": piece,
                             "version": version, "test": test, "stays_fixed": fixed, "success_measure": measure,
                             "review_date": review},
              f"## Observation\n\n{observation}\n\n## Possible explanation\n\n{explanation}\n\n## Alternative\n\n{alternative}\n"))
        meta, body = self.r.load(pid, piece)
        meta.update(last_decision=f"Next test: {test}", uncertain=alternative, next_action="Use this lesson in the next brief",
                    next_comparison=review)
        self.r.store(pid, piece, meta, body)
        return path


def _plain(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def rate(row, metric):
    return None if row.get(metric) is None or not row.get("reach") else round(row[metric] * 1000 / row["reach"], 1)


def summary(row):
    def show(v):
        return "unknown" if v is None else f"{v:g}"
    bits = [f"{show(row['reach'])} reached", f"{show(row['views'])} views"]
    for m, label in (("saves", "saves"), ("shares", "shares"), ("attributed_follows", "follows")):
        r = rate(row, m)
        bits.append(f"{label} {show(row[m])}" + (f" ({r:g} per 1,000 reached)" if r is not None else ""))
    bits.append(f"held past 6s: {show(row['six_second_retention'])}")
    return (f"{row['platform']} {row['audience']} at {row['age_hours']:g}h: " + ", ".join(bits)
            + (" [illustrative]" if row.get("illustrative") else ""))
