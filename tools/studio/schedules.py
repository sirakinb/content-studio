"""Schedule definitions and the automation list. Definitions start switched off."""
from __future__ import annotations

import csv
import os
from collections import defaultdict
from zoneinfo import ZoneInfo

from .gitio import Git
from .util import StudioError, now, read_json

COLUMNS = ["name", "kind", "owner", "account", "platform", "scope", "trigger", "time_zone", "state", "last_verified_run",
           "next_run", "external_effects", "duplicate_prevention", "rollback", "checked", "notes"]


def tick(records, work, run=False):
    """Decide what is due. A finished output, on any saved branch, always means done."""
    base, out = records.path("automations", "schedules"), []
    names = sorted(n for n in os.listdir(base) if n.endswith(".json")) if os.path.isdir(base) else []
    git = Git(records)
    offline = git.fetch() if git.has_remote() else None
    for n in names:
        s = read_json(os.path.join(base, n))
        t = now().astimezone(ZoneInfo(s["time_zone"]))
        output = s["output"].format(day=t.strftime("%Y-%m-%d"), project=s["project"])
        if not s.get("enabled"):
            state = "off"
        elif records.restored:
            state = "off in a restored copy"
        elif t.strftime("%H:%M") < s["at"]:
            state = f"waiting until {s['at']}"
        elif os.path.exists(records.path(output)) or _saved(git, output):
            state = "already done today"
        elif offline and git.has_remote():
            state = f"paused: {offline}, so I can't tell whether today's is done"
        else:
            state = "due"
            if run and s["does"] == "morning brief":
                work.start_brief(s["project"], "morning")
                state = "started"
        out.append((s["id"], state, output))
    return out


def _saved(git, output):
    refs = git.out("for-each-ref", "--format=%(refname)", "refs/remotes/origin").splitlines()
    return any(git.ok("cat-file", "-e", f"{r}:{output}") for r in refs if not r.endswith("/HEAD"))


def inventory(records):
    path = records.path("automations", "inventory.csv")
    if not os.path.exists(path):
        raise StudioError("There is no automation list yet.")
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if rows and list(rows[0]) != COLUMNS:
        raise StudioError("The automation list has different columns than expected.")
    clash = defaultdict(list)
    for r in rows:
        if r["state"] == "active" and r["trigger"].startswith("keyword "):
            for word in r["trigger"][8:].split(" / "):
                clash[(r["account"], r["platform"], word)].append(r)
    overlaps = [(k, v) for k, v in clash.items() if len(v) > 1]
    return rows, overlaps
