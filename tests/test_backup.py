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
