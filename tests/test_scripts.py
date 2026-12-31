"""A script is checked against the creator's own rules, which stay in private records."""
import json

PIECE = "pieces/example/demo-01/piece.md"
RULES = {"names": ["Acme Maps"], "first_sentence_words": 10, "avoid_opening": [{"pattern": "(?i)^the next time", "say": "No general advice first."}],
         "new_picture_by": [3, 6], "ask": {"pattern": "(?i)\\bcomment\\b", "after_share": 0.7},
         "sources_section": "Where each choice comes from", "ask_yourself": ["Does the first line make sense alone?"]}
GOOD = ("Acme Maps works with no signal.\n\nHere is my hotel, saved. I can zoom in and see the street, and the walk from the station. "
        "Then I turn on airplane mode, and it still works.\n\nComment MAP and I'll send the steps.")
TABLE = "| Time | Picture |\n|---|---|\n| 0.0 to 2.5 s | Phone |\n| 2.5 to 4 s | Pin |\n| 4 to 6 s | Street |"


def write(c, script, table=TABLE, extra="## Where each choice comes from\n\nAn earlier piece.\n"):
    from studio.util import dump_md, parse_md, set_section
    meta, body = parse_md(c.text(PIECE))
    meta["stage"] = "scripted"
    body = set_section(set_section(body, "Script", script), "First six seconds", table)
    with open(c.file(PIECE), "w") as f:
        f.write(dump_md(meta, body.split("## Where each")[0].split("## Opening payoff")[0] + "\n" + extra))


def test_script_rules(world):
    a = world.a
    write(a, "The next time you travel somewhere far away, comment MAP and I'll help. It's Acme Maps.")
    assert "No script rules" in a("script", "demo-01")
    assert "ready to show" not in a("save", "-m", "x", "--piece", "demo-01")
    with open(a.file("projects/example/script-rules.json"), "w") as f:
        json.dump(RULES, f)

    write(a, "The next time you travel somewhere far away, comment MAP and I'll help. It's Acme Maps.", "| 0 to 6 s | Face |", "")
    out = a("script", "demo-01", ok=1)
    for miss in ("names nothing recognizable", "Keep it to 10", "No general advice", "between 0 and 3", "between 3 and 6", "too early", "Fill in"):
        assert miss in out
    out = a("save", "-m", "y", "--piece", "demo-01")  # work is never held back, but the miss is reported
    assert "Saved to the cloud" in out and "isn't ready to show" in out

    write(a, GOOD)
    out = a("script", "demo-01")
    assert "No misses" in out and "make sense alone" in out
    write(a, GOOD.replace("Acme Maps works", "This works"))
    assert "names nothing" in a("script", "demo-01", ok=1)
    write(a, GOOD.replace("Acme Maps works", "This works"), extra="## Opening payoff\n\nThe map loads in airplane mode.\n\n## Where each choice comes from\n\nx\n")
    assert "No misses" in a("script", "demo-01")


def test_version_matches_the_newest_change():
    import os
    import re
    from conftest import ROOT
    from studio import version
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        assert version() == re.search(r"(?m)^## (\S+)", f.read()).group(1)
