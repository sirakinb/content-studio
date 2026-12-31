"""Check a script against the creator's own rules. The rules live in private records, one file per project."""
from __future__ import annotations

import os
import re

from .util import StudioError, read_json, sections

NAME = "script-rules.json"
KEYS = {"names", "first_sentence_words", "avoid_opening", "new_picture_by", "ask", "sources_section", "ask_yourself"}


def load(records, pid):
    path = records.path("projects", pid, NAME)
    if not os.path.exists(path):
        return None
    rules = read_json(path)
    unknown = sorted(set(rules) - KEYS)
    if unknown:
        raise StudioError(f"projects/{pid}/{NAME} has rules this version doesn't know: {', '.join(unknown)}.")
    return rules


def check(body, rules):
    """What a tool can check. An empty list doesn't mean the script is good, so `ask_yourself` stays for a reader."""
    s, bad = sections(body), []
    script = s.get("Script", "").strip()
    if not script:
        return ["There's no script yet."]
    first = re.split(r"(?<=[.?!])[\"'”’]?\s", " ".join(script.split()), maxsplit=1)[0]
    names = rules.get("names") or []
    if names and not any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", first, re.I) for n in names) and not s.get("Opening payoff"):
        bad.append(f'The first sentence names nothing recognizable: "{first}" Name it there, or explain under "Opening payoff" '
                   "why people will stay.")
    limit, words = rules.get("first_sentence_words"), len(first.split())
    if limit and words > limit:
        bad.append(f"The first sentence is {words} words. Keep it to {limit}.")
    for rule in rules.get("avoid_opening") or []:
        if re.search(rule["pattern"], first):
            bad.append(rule.get("say") or f"Avoid opening with wording that matches {rule['pattern']}.")
    starts = [float(x) for x in re.findall(r"(?m)^\|\s*(\d+(?:\.\d+)?)\s*(?:to|-|–)", s.get("First six seconds", ""))]
    after = 0.0
    for t in rules.get("new_picture_by") or []:
        if not any(after < x <= t for x in starts):
            bad.append(f"Nothing new starts between {after:g} and {t:g} seconds in the first six seconds table.")
        after = t
    ask = rules.get("ask")
    if ask:
        hit = re.search(ask["pattern"], script)
        if hit and len(script[:hit.start()].split()) < ask["after_share"] * len(script.split()):
            bad.append("The ask comes too early. Put it after the payoff, at the end.")
    part = rules.get("sources_section")
    if part and not s.get(part):
        bad.append(f'Fill in "{part}".')
    return bad
