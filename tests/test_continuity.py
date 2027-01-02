"""Setup, saving, resuming, conflicts and offline work across separate copies."""
import json
import os
import subprocess

PIECE = "pieces/example/demo-01/piece.md"


def test_setup_is_safe_to_repeat_and_undo(world, tmp_path):
    from conftest import Copy, ROOT
    c = Copy(None, tmp_path / "new" / "studio-records", {k: v for k, v in world.env.items()})
    args = ("setup", "--to", c.path, "--creator", "Sam", "--time-zone", "Europe/Paris")
    env = {"STUDIO_RECORDS": ""}
    assert "Nothing was changed" in c(*args, **env)
    assert not os.path.exists(c.path)
    assert "Done." in c(*args, "--apply", **env)
    before = c.git("rev-parse", "HEAD")
    assert "Nothing to do" in c(*args, "--apply", **env)
    assert c.git("rev-parse", "HEAD") == before and not c.git("status", "--porcelain")
    assert json.loads(c.text("studio.json"))["creator"] == "Sam"
    assert "Would remove" in c("setup", "--to", c.path, "--undo")
    c("setup", "--to", c.path, "--undo", "--apply")
    assert not os.path.exists(c.path) or not os.listdir(c.path)


def test_setup_works_without_a_git_name_and_finishes_an_interrupted_run(world, tmp_path):
    from conftest import Copy
    env = {k: v for k, v in world.env.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="user.useConfigOnly", GIT_CONFIG_VALUE_0="true")
    c = Copy(None, tmp_path / "new" / "studio-records", env)
    args = ("setup", "--to", c.path, "--creator", "Sam", "--time-zone", "Europe/Paris", "--apply")
    assert "Done." in c(*args, STUDIO_RECORDS="")
    assert c.git("log", "-1", "--format=%an") == "Sam"
    c.git("update-ref", "-d", "HEAD")  # as if the first run stopped before saving
    assert "Finish the first save" in c(*args, STUDIO_RECORDS="")
    assert not c.git("status", "--porcelain")
    c("setup", "--to", c.path, "--undo", "--apply", STUDIO_RECORDS="")
    assert not os.path.exists(c.path) or not os.listdir(c.path)


def test_undo_refuses_real_work(world):
    assert "won't touch" in world.a("setup", "--to", world.a.path, "--undo", "--apply", ok=1)


def test_draft_is_found_from_project_name_alone(world):
    a = world.a
    a.edit(PIECE, "Save this for your next trip.", "Save this before your next flight.")
    out = a("save", "-m", "New last line", "--piece", "demo-01", "--decision", "End on the flight", "--next", "Record it")
    assert "Saved to the cloud and checked" in out
    b = world.fresh("b")
    assert "Save this for your next trip." in b.text(PIECE)       # main still has the previous version
    out = b("resume", "example travel")
    assert "draft/example/demo-01" in out and "End on the flight" in out and "Next: Record it" in out
    b("open", "example")
    assert "before your next flight" in b.text(PIECE)
    b.edit(PIECE, "tap download, and you're done.", "tap download, and that's it.")
    assert "Saved to the cloud and checked" in b("save", "-m", "One sentence")
    a("resume", "example")
    a("open", "example")
    assert "and that's it." in a.text(PIECE) and "before your next flight" in a.text(PIECE)


def test_session_branch_with_any_name_replaces_the_older_draft(world):
    a = world.a
    a.edit(PIECE, "Save this for your next trip.", "First change.")
    a("save")
    b = world.fresh("b")
    b.git("checkout", "-q", "-b", "claude/thread-xyz")
    b("open", "example")
    b.edit(PIECE, "First change.", "Second change.")
    b("save")
    out = world.fresh("c")("resume", "example")
    assert "origin/claude/thread-xyz" in out and "TWO DIFFERENT" not in out


def test_competing_edits_are_both_kept(world):
    a = world.a
    a.edit(PIECE, "Save this for your next trip.", "Start.")
    a("save")
    b = world.fresh("b")
    b("open", "example")
    a.edit(PIECE, "Start.", "Ending from A.")
    a("save")
    b.edit(PIECE, "Start.", "Ending from B.")
    assert "two drafts" in b("save", ok=3)
    c = world.fresh("c")
    out = c("resume", "example", ok=3)
    assert "TWO DIFFERENT DRAFTS" in out
    assert "Two different drafts" in c("open", "example", ok=3)
    diff = c("compare", "demo-01")
    assert "Ending from A." in diff and "Ending from B." in diff
    alt = next(line.split()[0] for line in out.splitlines() if "-alt-" in line)
    c("resolve", "demo-01", "--keep", alt, "--over", "draft/example/demo-01")
    assert "Ending from B." in c.text(PIECE)
    d = world.fresh("d")
    assert "TWO DIFFERENT" not in d("resume", "example")
    assert "Ending from A." in d.git("log", "-p", "--all", "--", PIECE)


def test_offline_save_is_reported_and_recovers(world):
    a = world.a
    a.edit(PIECE, "Save this for your next trip.", "Written on a plane.")
    world.offline(True)
    out = a("save", ok=2)
    assert "NOT in the cloud yet" in out
    assert "Working from this computer's copy" in a("resume", "example")
    world.offline(False)
    assert "Written on a plane." not in world.fresh("early").git("log", "-p", "--all")
    assert "Saved to the cloud and checked" in a("save")
    b = world.fresh("b")
    b("open", "example")
    assert "Written on a plane." in b.text(PIECE)


def test_accept_moves_main_and_never_forces(world):
    a = world.a
    a.edit(PIECE, "Save this for your next trip.", "Agreed line.")
    a("save")
    assert "Add --yes" in a("accept", ok=1)
    b = world.fresh("b")
    b.edit("preferences.md", "|---|---|---|", "|---|---|---|\n| 2026-01-01 | all | Calm music |")
    b("save", "-m", "Preference")
    b("accept", "--yes")
    assert "Saved to the cloud and checked. main" in a("accept", "--yes")
    c = world.fresh("c")
    assert "Agreed line." in c.text(PIECE) and "Calm music" in c.text("preferences.md")
    assert "Drafts not yet agreed" not in c("resume")


def test_credentials_and_signed_links_are_blocked(world):
    a = world.a
    for bad in ("ghp_" + "a1B2" * 10, "https://x.example.com/v.mp4?X-Amz-Signature=" + "ab12" * 16):
        a.edit(PIECE, "Fictional example.", bad + " Fictional example.")
        out = a("save", ok=4)
        assert "Nothing was saved" in out and bad not in out
        a.edit(PIECE, bad + " Fictional example.", "Fictional example.")
    assert a.git("branch", "--show-current") == "main"


def test_new_project_and_brief_to_brief_loop(world):
    a = world.a
    out = a("scout", "example", STUDIO_NOW="2026-01-12T15:00:00Z")
    path = out.split()[1].splitlines()[0]
    text = a.text(path)
    assert "Lesson show-real-destination" in text and "16 per 1,000 reached" in text and "not available" in text
    assert "Still needed" in a("scout", "example", "--check", path, ok=1)
    ideas = "\n\n".join(f"### {n}. Idea {n}\n\n" + "\n".join(f"- {f}: yes" for f in
            ("Viewer payoff", "Visible proof", "Timeliness", "Save or share reason", "Uncertainty")) for n in (1, 2, 3))
    from studio.util import dump_md, parse_md, set_section
    meta, body = parse_md(text)
    meta["winner"] = "Find your hotel with no signal"
    for k, v in (("Ideas", ideas), ("Script", "This is my hotel, and I have no signal."), ("Opening shot", "Hotel pin, airplane icon."),
                 ("First six seconds", "Zoom to the pin."),
                 ("How the lesson was applied", "Lesson show-real-destination: x\nThe pin is a real hotel. Length and audience stay the same.")):
        body = set_section(body, k, v)
    with open(a.file(path), "w") as f:
        f.write(dump_md(meta, body))
    with open(a.file(path[:-3] + ".sources.md"), "a") as f:
        f.write("| Maps work offline | https://example.com | 2026-01-12 | yes | menu names move |\n")
    assert "complete" in a("scout", "example", "--check", path)
    a("piece", path, "demo-02")
    assert "applied" not in a("save")
    b = world.fresh("b")
    b("open", "example")
    out = b("next", "example")
    assert "Find your hotel with no signal" in out and "This is my hotel" in out and "Record the take" in out
    assert "show-real-destination" in b.text("pieces/example/demo-02/piece.md")


def test_morning_brief_once_per_day_even_after_manual_requests(world):
    a = world.a
    sched = a.file("automations", "schedules", "morning-brief.json")
    assert "morning-brief: off" in a("automations", "--run")
    s = json.load(open(sched))
    s["enabled"] = True
    json.dump(s, open(sched, "w"))
    a("scout", "example", STUDIO_NOW="2026-07-01T13:00:00Z")                              # manual, 9:00 Eastern
    assert "8:00 a.m." in a("scout", "example", "--morning", STUDIO_NOW="2026-07-01T11:30:00Z", ok=3)
    assert "waiting until 08:07" in a("automations", "--run", STUDIO_NOW="2026-07-01T12:01:00Z")
    assert ": started" in a("automations", "--run", STUDIO_NOW="2026-07-01T14:00:00Z")
    assert "already done today" in a("automations", "--run", STUDIO_NOW="2026-07-01T14:30:00Z")
    a("save")
    b = world.fresh("b")                                                                   # another session, retrying
    json.dump(s, open(b.file("automations", "schedules", "morning-brief.json"), "w"))
    assert "already done today" in b("automations", "--run", STUDIO_NOW="2026-07-01T15:00:00Z")
    assert ": started" in b("automations", "--run", STUDIO_NOW="2026-07-02T03:59:00Z".replace("02T03:59", "02T13:59"))
    assert len([n for n in os.listdir(a.file("briefs", "example")) if n.endswith("morning.md")]) == 1


def test_next_reads_a_cloud_draft_without_switching(world):
    world.a.edit("pieces/example/demo-01/piece.md", "stage: measured", "stage: scripted")
    world.a("save", "--piece", "demo-01", "--next", "Film the pin")
    b = world.fresh("b")
    before = b.git("rev-parse", "HEAD")
    out = b("next", "example")
    assert "Film the pin" in out and "saved draft" in out and "Nothing is waiting" not in out
    assert b.git("rev-parse", "HEAD") == before and b.git("branch", "--show-current") == "main"


def test_next_shows_the_creators_own_topics_and_picks_nothing(world):
    a = world.a
    assert "studio scout example" in a("next", "example")
    with open(a.file("projects", "example", "topics.md"), "w", encoding="utf-8") as f:
        f.write("# Topics\n\n- A note\n\n1. Pack one bag\n2. Skip the line\n")
    a.edit("projects/example/project.md", "owner: Test Creator", "owner: Test Creator\ntopics: topics.md")
    out = a("next", "example")
    assert "1. Pack one bag\n2. Skip the line" in out and "A note" not in out
    assert "creator chooses" in out and "studio scout" not in out and "Test this next" not in out
    a.edit("projects/example/project.md", "topics: topics.md", "topics: ../../playbook.md")
    assert "wasn't found" in a("next", "example") and "studio scout example" in a("next", "example")


def test_the_playbook_is_read_from_any_draft_and_offered_everywhere(world):
    a = world.a
    assert "no playbook yet" in a("playbook", ok=1)
    assert "studio playbook" not in a("resume")
    a.git("checkout", "-qb", "claude/first")
    with open(a.file("playbook.md"), "w", encoding="utf-8") as f:
        f.write("# Playbook\n\nFast style: one tool, one result.\n")
    a("save", "-m", "Start the playbook")
    b = world.fresh("b")
    before = b.git("rev-parse", "HEAD")
    assert "one tool, one result" in b("playbook") and "claude/first" in b("playbook")
    for cmd in (("resume",), ("next", "example")):
        assert "./studio playbook" in b(*cmd)
    assert b.git("rev-parse", "HEAD") == before and not os.path.exists(os.path.join(b.path, "playbook.md"))


def test_a_draft_with_only_a_brief_or_notes_is_found(world):
    a = world.a
    a("scout", "example")
    with open(a.file("projects", "example", "notes.md"), "w") as f:
        f.write("Shot list ideas\n")
    a("save", "-m", "A brief and a note")
    b = world.fresh("b")
    out = b("resume", "example")
    assert "not yet agreed" in out and "projects/example/notes.md" in out and "briefs/example/" in out
    assert "A saved brief is waiting" in b("next", "example") and b.git("branch", "--show-current") == "main"
    assert "new briefs or notes" in b("open", "example") and os.path.exists(b.file("projects", "example", "notes.md"))
    b("accept", "--yes")
    c = world.fresh("c")
    assert "not yet agreed" not in c("resume") and "No open draft" in c("open", "example")


def test_a_new_project_on_a_draft_is_found_by_name_from_a_fresh_copy(world):
    a = world.a
    a("project", "bakery", "Corner Bakery")
    a("project", "garden", "City Garden")
    from studio.records import Records
    Records(a.path).add_piece("bakery", "rye-loaf", "Rye Loaf", stage="scripted", next_action="Tear the loaf")
    assert "Saved to the cloud and checked" in a("save", "-m", "Two new projects")
    b = world.fresh("b")
    branch = b.git("branch", "--show-current")
    for name in ("bakery", "Corner Bakery", "rye-loaf", "bakery/rye-loaf"):
        out = b("resume", name)
        assert "rye-loaf" in out and "only on the saved draft" in out and "City Garden" not in out, name
    assert "City Garden" in b("resume")
    assert "Tear the loaf" in b("next", "bakery")
    assert "No project called" in b("resume", "nothing-like-it", ok=1)
    assert b.git("branch", "--show-current") == branch and not b.git("status", "--porcelain")
    assert "Opened rye-loaf" in b("open", "rye-loaf")
    c = world.fresh("c")
    assert "no pieces yet" in c("open", "garden") and os.path.exists(os.path.join(c.path, "projects/garden/project.md"))


def test_a_connection_that_hangs_is_reported_as_pending(world, monkeypatch):
    from studio.gitio import Git
    from studio.records import Records
    a = world.a
    a.edit(PIECE, "Save this for your next trip.", "Kept on this computer.")
    shim = os.path.join(str(world.tmp), "bin")
    os.makedirs(shim)
    real = subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip()
    with open(os.path.join(shim, "git"), "w") as f:
        f.write(f'#!/bin/sh\n[ "$1" = push ] && exec sleep 30\nexec {real} "$@"\n')
    os.chmod(f.name, 0o755)
    for k, v in dict(world.env, PATH=shim + os.pathsep + os.environ["PATH"]).items():
        monkeypatch.setenv(k, v)
    g = Git(Records(a.path))
    call = Git.__call__
    monkeypatch.setattr(Git, "__call__", lambda self, *x, **k: call(self, *x, **dict(k, timeout=1 if x[0] == "push" else 60)))
    got = g.save("Slow connection")
    assert got["state"] == "pending" and got["why"]
    assert "Kept on this computer." in a.git("show", f"HEAD:{PIECE}")


def test_two_saves_that_touch_different_things_are_combined(world):
    a = world.a
    a.edit(PIECE, "Save this for your next trip.", "First.")
    a("save")
    b = world.fresh("b")
    b("open", "example")
    b.edit(PIECE, "First.", "Changed in the cloud.")
    b("save")
    os.makedirs(a.file("projects/example/notes"), exist_ok=True)
    with open(a.file("projects/example/notes/late.md"), "w") as f:
        f.write("Arrived late")
    out = a("save")
    assert "Saved to the cloud and checked" in out and "two drafts" not in out
    c = world.fresh("c")
    c("open", "example")
    assert "Changed in the cloud." in c.text(PIECE) and "Arrived late" in c.text("projects/example/notes/late.md")
    # The same piece changed in two places still stays as two drafts.
    a.edit(PIECE, "Changed in the cloud.", "Mac version.")
    b("open", "example")
    b.edit(PIECE, "Changed in the cloud.", "Cloud version.")
    b("save")
    assert "two drafts" in a("save", ok=None)
