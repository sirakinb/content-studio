"""Backup and restore with a synthetic library and a simulated drive."""
import json
import os
import shutil

import pytest

from test_media_and_release import NEED, make_piece

PIECE = "pieces/example/demo-01/piece.md"


@pytest.fixture
def lib(world, clip, tmp_path):
    a = world.a
    make_piece(a, clip)
    a("scout", "example", STUDIO_NOW="2026-01-12T15:00:00Z")
    a("project", "second", "Second project")
    a("save", "-m", "Library")
    a("accept", "--yes")
    a.edit(PIECE, "Save this for your next trip.", "Draft only line.")
    a("save", "-m", "Active draft")
    drive = tmp_path / "SSD"
    drive.mkdir()
    a.env["STUDIO_SIMULATED_DRIVE"] = str(drive)
    world.drive = str(drive)
    return world


def test_ordinary_folder_and_missing_drive_are_refused(world, tmp_path):
    a = world.a
    fake = tmp_path / "NotADrive"
    assert "No drive is mounted" in a("drive", "choose", fake, ok=6)
    assert not fake.exists()
    fake.mkdir()
    assert "No drive is mounted" in a("drive", "choose", fake, ok=6)
    assert os.listdir(fake) == []
    assert "No backup drive has been chosen" in a("backup", ok=6)


@NEED
def test_two_backups_deletion_and_offline_restore(lib, tmp_path):
    a = lib.a
    assert "SIMULATED" in a("drive", "choose", lib.drive)
    out = a("backup", STUDIO_NOW="2026-02-01T12:00:00Z")
    assert "Verified snapshot 20260201T120000Z" in out
    extra = tmp_path / "second.mov"
    extra.write_bytes(os.urandom(200_000))
    a("media", "add", extra, "--role", "asset", "--licence", "test")
    a.edit(PIECE, "Draft only line.", "Second draft line.")
    a("save", "-m", "One change")
    out = a("backup", STUDIO_NOW="2026-02-08T12:00:00Z")
    assert "Copying 1 new media files" in out
    # The cloud loses a branch and all media.
    lib.fresh("x").git("push", "-q", "origin", "--delete", "draft/example/demo-01")
    shutil.rmtree(lib.bucket)
    os.makedirs(lib.bucket)
    out = a("backup", STUDIO_NOW="2026-02-09T12:00:00Z")
    snaps = os.listdir(os.path.join(lib.drive, "ContentStudioBackup", "snapshots"))
    assert sorted(snaps) == ["20260201T120000Z", "20260208T120000Z", "20260209T120000Z"]
    # Now the cloud is gone completely.
    lib.offline(True)
    shutil.rmtree(lib.bucket)
    one = ("restore", "--from", lib.drive, "--snapshot", "20260201T120000Z", "--to", tmp_path / "r1")
    assert "Nothing was written" in a(*one) and not (tmp_path / "r1").exists()
    out = a(*one, "--apply")
    assert "FAIL" not in out and out.count("pass") == 5
    home = tmp_path / "r1" / "studio-records"
    assert "Draft only line." in os.popen(f"git -C {home} show draft/example/demo-01:{PIECE}").read()
    out = a("restore", "--from", lib.drive, "--snapshot", "20260208T120000Z", "--project", "example", "--to", tmp_path / "r2", "--apply")
    assert "FAIL" not in out and "Media       1 files" in out
    assert "Media       2 files" in a("restore", "--from", lib.drive, "--snapshot", "20260208T120000Z", "--to", tmp_path / "r3")
    assert "outside the backup drive" in a("restore", "--from", lib.drive, "--to", os.path.join(lib.drive, "x"), ok=6)
    # A stale edit in the restored copy can't replace newer cloud work.
    lib.offline(False)
    from conftest import Copy
    old = Copy(None, home, lib.env)
    newer = lib.fresh("newer")
    newer.edit(PIECE, "Save this for your next trip.", "Newest cloud line.")
    newer("save")
    newer("accept", "--yes")
    old.git("remote", "set-url", "origin", lib.cloud)
    old.edit(PIECE, "Save this for your next trip.", "Stale restored line.")
    out = old("save")
    assert "restored/" in out
    assert "Newest cloud line." in lib.fresh("check").text(PIECE)
    assert "restored copy" in old("resume", ok=None)
    old("automations", ok=0)


@NEED
def test_interrupted_backup_missing_drive_and_no_space(lib, tmp_path):
    a = lib.a
    a("drive", "choose", lib.drive)
    out = a("backup", ok=6, STUDIO_TEST_FREE_BYTES="1000")
    assert "Nothing was removed" in out
    shutil.move(lib.bucket, lib.bucket + ".off")
    assert "can't be reached" in a("backup", ok=1)
    snaps = os.path.join(lib.drive, "ContentStudioBackup", "snapshots")
    assert os.listdir(snaps) == []
    shutil.move(lib.bucket + ".off", lib.bucket)
    a("backup", STUDIO_NOW="2026-02-01T12:00:00Z")
    shutil.move(lib.drive, lib.drive + ".unplugged")
    out = a("backup", ok=6)
    assert "isn't connected" in out and "Last verified backup: 2026-02-01T12:00:00Z" in out
    assert not os.path.exists(lib.drive)
    os.makedirs(lib.drive)                                                                 # an empty folder in its place
    assert "isn't connected" in a("backup", ok=6) and os.listdir(lib.drive) == []
    out = a("restore", "--from", lib.drive + ".unplugged", "--to", tmp_path / "small", "--apply", ok=6, STUDIO_TEST_FREE_BYTES="1000")
    assert "Nothing was written" in out and not (tmp_path / "small").exists()


@NEED
def test_damaged_backup_is_noticed(lib, tmp_path):
    a = lib.a
    a("drive", "choose", lib.drive)
    a("backup")
    base = os.path.join(lib.drive, "ContentStudioBackup", "media")
    blob = next(os.path.join(d, n) for d, _, ns in os.walk(base) for n in ns)
    with open(blob, "r+b") as f:
        f.write(b"bad")
    assert "FAIL" in a("restore", "--from", lib.drive, "--to", tmp_path / "r", "--apply", ok=5)


@NEED
def test_restore_from_cloud(lib, tmp_path):
    out = lib.a("restore", "--project", "example", "--to", tmp_path / "c", "--apply")
    assert "the cloud, latest saved state" in out and "FAIL" not in out


def test_import_previews_blocks_and_repeats_safely(world, tmp_path):
    src, outside = tmp_path / "old", tmp_path / "outside"
    (src / "sub").mkdir(parents=True)
    outside.mkdir()
    (src / "note.md").write_text("A lesson")
    (src / "copy.md").write_text("A lesson")
    (src / "secret.md").write_text("key ghp_" + "a1B2" * 10)
    (src / ".env.md").write_text("X=1")
    (src / "old encoding.md").write_bytes(b"caf\xe9")
    (outside / "private.md").write_text("no")
    os.symlink(outside, src / "link")
    os.symlink(outside / "private.md", src / "one.md")
    (src / "sub" / "take.mov").write_bytes(b"v" * 1000)
    (src / "sub" / "take copy.mov").write_bytes(b"v" * 1000)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"groups": [
        {"name": "notes", "root": str(src), "include": ["*.md"], "to": "projects/example/notes"},
        {"name": "takes", "root": str(src), "include": ["*.mov"], "to": "media:original", "licence": "mine"}]}))
    a = world.a
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"groups": [{"name": "x", "root": str(src), "include": ["*.mov"], "to": "media:original", "piece": "not-made"}]}))
    assert "no piece called not-made" in a("import", bad, ok=1)
    out = a("import", plan)
    assert "not readable as text, skipped: 1" in out
    assert "3 files" in out and "looks like a credential" in out and out.count("nested link skipped") >= 1 and "duplicate content: 1" in out
    code = out.split("Preview code: ")[1].split()[0]
    (src / "note.md").write_text("A changed lesson")
    assert "changed since that preview" in a("import", plan, "--approve", code, ok=3)
    code = a("import", plan).split("Preview code: ")[1].split()[0]
    assert "Imported and checked 3 files" in a("import", plan, "--approve", code)
    assert "already imported" in a("import", plan, "--approve", code)
    assert not os.path.exists(a.file("projects/example/notes/secret.md")) and (src / "note.md").exists()
    assert str(tmp_path) not in a.text(f"imports/{code}.json")
    a("save")


def test_import_keeps_text_byte_for_byte_and_repairs_old_copies(world, tmp_path):
    src = tmp_path / "tables"
    src.mkdir()
    raw = {"windows.csv": b"a,b\r\n1,2\r\n", "old mac.csv": b"a\rb\r", "mixed.csv": b"a\r\nb\nc", "bom.csv": b"\xef\xbb\xbfa\r\n"}
    for n, data in raw.items():
        (src / n).write_bytes(data)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"groups": [{"name": "t", "root": str(src), "include": ["*.csv"], "to": "projects/example/tables"}]}))
    a = world.a
    folder = a.file("projects/example/tables")
    os.makedirs(folder)
    with open(os.path.join(folder, "windows.csv"), "wb") as f:       # what the earlier version left behind
        f.write(b"a,b\n1,2\n")
    with open(os.path.join(folder, "mixed.csv"), "wb") as f:         # somebody's own different file
        f.write(b"other")
    out = a("import", plan)
    assert "line endings to put right: 1" in out and "conflict, both kept: 1" in out
    code = out.split("Preview code: ")[1].split()[0]
    a("import", plan, "--approve", code, "--unattended")
    got = {n: open(os.path.join(folder, n), "rb").read() for n in os.listdir(folder)}
    kept = [n for n in got if n.startswith("mixed.import-")]
    assert got.pop("mixed.csv") == b"other" and len(kept) == 1 and got.pop(kept[0]) == raw["mixed.csv"]
    assert got == {n: d for n, d in raw.items() if n != "mixed.csv"}
    assert all((src / n).read_bytes() == d for n, d in raw.items())


def test_library_puts_an_old_folder_back_together(world, tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    for d in (one, two):
        (d / "src").mkdir(parents=True)
        (d / "src" / "logo.png").write_bytes(b"shared logo")          # the same file in both folders
    (one / "take.mov").write_bytes(b"first")
    (two / "take.mov").write_bytes(b"second")
    (two / "src" / "logo copy.png").write_bytes(b"shared logo")
    (two / "notes.md").write_bytes(b"plan\r\n")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"groups": [g for n, d in (("one", one), ("two", two)) for g in (
        {"name": f"example/{n}: bundle", "root": str(d), "include": ["*.png"], "to": "media:bundle", "licence": "mine"},
        {"name": f"example/{n}: cut", "root": str(d), "include": ["*.mov"], "to": "media:cut", "licence": "mine"},
        {"name": f"example/{n}: text", "root": str(d), "include": ["*.md"], "to": f"projects/example/sources/{n}"})]}))
    a = world.a
    code = a("import", plan).split("Preview code: ")[1].split()[0]
    a("import", plan, "--approve", code, "--unattended")

    # Receipts made before 0.1.4 have no notes about repeats. A new preview adds them once, and sends nothing.
    receipt = a.file("imports", f"{code}.json")
    with open(receipt) as f:
        old = json.load(f)
    assert len(old.pop("same")) == 2
    with open(receipt, "w") as f:
        json.dump(old, f)
    out = a("import", plan)
    assert out.startswith("0 files") and "2 repeats to note" in out
    code = out.split("Preview code: ")[1].split()[0]
    assert "2 repeats noted, nothing sent twice" in a("import", plan, "--approve", code)
    assert "repeats to note" not in a("import", plan)

    assert "example/two: 4 files" in a("library") and "example/one" not in a("library", "TWO")
    a("save")
    b = world.fresh("elsewhere")
    b("open", "example")
    to = tmp_path / "opened"
    assert "4 of 4 files" in b("library", "example/two", "--to", to)
    kept = lambda d: {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*") if p.is_file()}
    assert kept(to) == kept(two)
    (to / "take.mov").write_bytes(b"my new cut")
    assert "3 of 4 files" in b("library", "example/two", "--to", to, ok=5) and (to / "take.mov").read_bytes() == b"my new cut"
    assert "Did you mean" in b("library", "two", "--to", to, ok=1)
    assert "outside your records" in b("library", "example/two", "--to", b.file("copies"), ok=1)


class Flaky:
    """A store that drops the connection now and then, and refuses one file every time."""

    def __init__(self, inner, drop):
        self.inner, self.drop, self.kind = inner, drop, inner.kind
        self.puts = 0

    def put(self, key, path, sha):
        from studio.util import StudioError
        self.puts += 1
        if self.puts in self.drop:
            self.down = 2
            raise StudioError("Private storage can't be reached right now (EndpointConnectionError).")
        if path.endswith("odd.mov"):
            raise ValueError("odd file")
        return self.inner.put(key, path, sha)

    def size(self, key):
        from studio.util import StudioError
        if getattr(self, "down", 0):
            self.down -= 1
            raise StudioError("Private storage can't be reached right now.")
        return self.inner.size(key)

    def stream(self, key, start=0):
        return self.inner.stream(key, start)


def test_unattended_import_waits_resumes_and_reports_once(world, tmp_path):
    from studio import importer
    from studio.media import Media, open_store
    from studio.records import Records
    from studio.util import StudioError, sha256_file
    src = tmp_path / "library"
    src.mkdir()
    for n in range(12):
        (src / f"take{n}.mov").write_bytes(bytes([n]) * 3000)
    (src / "odd.mov").write_bytes(b"odd")
    (src / "gone.mov").write_bytes(b"gone")
    for n in ("plan.md", "notes.md", "leak.md"):
        (src / n).write_text(f"first {n}")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"groups": [
        {"name": "takes", "root": str(src), "include": ["*.mov"], "to": "media:original", "licence": "mine"},
        {"name": "notes", "root": str(src), "include": ["*.md"], "to": "projects/example/notes"}]}))
    a = world.a
    code = a("import", plan).split("Preview code: ")[1].split()[0]
    (src / "gone.mov").unlink()
    (src / "notes.md").write_text("changed later")
    (src / "leak.md").write_text("key ghp_" + "a1B2" * 10)
    (src / "extra.md").write_text("never previewed")
    r = Records(a.path)
    said, fast = [], dict(say=lambda x: said.append(x), pause=0.01, longest=0.02, workers=3)

    # First run ends abruptly, as if the computer went off: only part of the list is settled.
    class Off(BaseException):
        pass
    seen = []

    class Dies(Flaky):
        def put(self, key, path, sha):
            seen.append(path)
            if len(seen) == 5:
                raise Off()
            return super().put(key, path, sha)
    with pytest.raises(Off):
        importer.run_unattended(r, code, True, media=Media(r, Dies(open_store(r), ())), **fast)
    first = len(open(r.local(f"run-{code}.jsonl")).readlines())
    assert 0 < first < 17

    store = Flaky(open_store(r), (2, 3, 4))
    saves = []
    got = importer.run_unattended(r, code, True, media=Media(r, store), save_every=0,
                                  save=lambda: saves.append(1) or {"state": "saved"}, **fast)
    assert len(saves) > 2                                 # kept safe along the way, not only at the end
    assert any("Waiting" in x for x in said) and got["left"] == 0
    assert got["done"] == 14 and [x["from"] for x in got["changed"]] == ["notes.md"]
    assert {x["from"]: x["why"].split(",")[0] for x in got["failed"]} == {
        "odd.mov": "odd file", "gone.mov": "no longer there", "leak.md": "changed after the preview and no longer passes the safety check"}
    assert a.text("projects/example/notes/notes.md") == "changed later"
    assert not os.path.exists(a.file("projects/example/notes/extra.md")) and not os.path.exists(a.file("projects/example/notes/leak.md"))
    assert sorted(x["sha256"] for x in got["files"] if x["from"].startswith("take")) == sorted(sha256_file(str(p)) for p in src.glob("take*"))
    space, said[:] = iter([9, 1, 1]), []
    with open(r.local(f"run-{code}.jsonl"), "w") as f:
        f.write("")
    low = importer.run_unattended(r, code, True, media=Media(r, store), keep_free=5, free=lambda: next(space, 9), **fast)
    assert any("free on this disk" in x for x in said) and low["done"] == 14
    before = store.puts
    assert importer.run_unattended(r, code, True, media=Media(r, store), **fast)["done"] == 14 and store.puts == before
    with pytest.raises(StudioError, match="no preview with that code"):
        importer.run_unattended(r, "nope", media=Media(r, store), **fast)
    with pytest.raises(StudioError, match="Free up some space"):
        importer.run_unattended(r, code, media=Media(r, store), keep_free=5, free=lambda: 1, **fast)
    out = a("import", plan, "--approve", code, "--unattended", ok=5)
    assert "Imported and checked 14 files" in out and "Records: saved" in out
    assert "notes.md" in world.fresh("b").git("ls-tree", "-r", "--name-only", "origin/" + a.git("branch", "--show-current"))


def test_unattended_import_stops_when_the_key_is_refused(world, tmp_path):
    from studio import importer
    from studio.media import Media, open_store
    from studio.records import Records
    from studio.util import StudioError
    (tmp_path / "x.mov").write_bytes(b"x")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"groups": [{"name": "x", "root": str(tmp_path), "include": ["x.mov"], "to": "media:original"}]}))
    code = world.a("import", plan).split("Preview code: ")[1].split()[0]
    r = Records(world.a.path)

    class Refused(Flaky):
        def put(self, *x):
            raise StudioError("Private storage refused this key.")
    with pytest.raises(StudioError, match="run the same command"):
        importer.run_unattended(r, code, media=Media(r, Refused(open_store(r), ())), say=lambda x: None)


def test_private_folder_keeps_names_and_text_out_of_the_records(world, tmp_path):
    a = world.a
    src = tmp_path / "secret-source"
    (src / "Zebediah calls").mkdir(parents=True)
    (src / "Zebediah calls" / "talk.mp4").write_bytes(b"video" * 50)
    (src / "Zebediah calls" / "talk copy.mp4").write_bytes(b"video" * 50)
    (src / "leads.csv").write_text("name\nQuillfeather\n")
    (src / "blank.txt").write_text("")
    (src / "bad.txt").write_text("aws_key = AKIA" + "ABCDEFGHIJKLMNOP")
    (src / ".env").write_text("X=1")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"groups": [{"name": "demo/private-one", "root": str(src), "include": ["*"], "to": "media:original", "private": True}]}))
    out = a("import", plan)
    assert "to import: 2" in out and "credential or signed link: 1" in out and "empty file, skipped: 1" in out
    code = out.split("Preview code: ")[1].split()[0]
    assert "--unattended" in a("import", plan, "--approve", code, ok=None)
    a("import", plan, "--approve", code, "--unattended")
    cloud = world.fresh("b")                                          # read what actually reached the cloud copy
    cloud.git("checkout", "-q", next(b for b in cloud.git("branch", "-r", "--format=%(refname:short)").split() if "draft" in b))
    names = cloud.git("ls-files").split("\n")
    seen = "\n".join(names) + "".join(cloud.text(n) for n in names) + cloud.git("log", "--all", "--format=%B")
    assert "private file.mp4" in seen
    for word in ("Zebediah", "Quillfeather", "leads", "talk"):
        assert word.lower() not in seen.lower()
    assert "demo/private-one: private, 3 files" in a("library", "private")
    assert "--private" in a("library", "demo/private-one", "--to", tmp_path / "no", ok=None) and not (tmp_path / "no").exists()
    cloud("library", "demo/private-one", "--to", tmp_path / "back", "--private")
    for rel in ("Zebediah calls/talk.mp4", "Zebediah calls/talk copy.mp4", "leads.csv"):
        assert (tmp_path / "back" / rel).read_bytes() == (src / rel).read_bytes()
