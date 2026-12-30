"""Media storage, rendering, review, approval, simulated release, results."""
import json
import os
import shutil

import pytest

NEED = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg isn't installed")


def make_piece(c, clip):
    out = c("media", "add", clip, "--role", "original", "--piece", "demo-01", "--licence", "made for this test")
    asset = out.split(": ")[1].split(",")[0]
    json.dump({"size": [540, 960], "fps": 30,
               "clips": [{"asset": asset, "start": 0.5, "end": 3}, {"asset": asset, "start": 5, "end": 7}],
               "titles": [{"text": "No signal? Still works.", "start": 0, "end": 1.5}],
               "captions": [{"text": "Could you still find your hotel", "start": 0, "end": 2}, {"text": "if you lost signal?", "start": 2, "end": 4}],
               "cover": {"at": 1, "title": "No signal? Still works."},
               "style": {"caption_size": 34, "title_size": 42}},
              open(c.file("pieces/example/demo-01/edit.json"), "w"))
    return asset


@NEED
def test_reel_from_recording_to_next_lesson(world, clip):
    from studio.util import sha256_file
    a = world.a
    asset = make_piece(a, clip)
    out = a("render", "demo-01")
    assert "CHECK" not in out
    out = a("review", "demo-01")
    assert "reviews/v2.md" in out and "Check before approving" not in out
    a("save", "-m", "Ready for review")
    b = world.fresh("b")
    b("open", "example")
    path = b("media", "get", asset).split(": ")[1].strip()
    assert sha256_file(path) == sha256_file(clip)
    b("feedback", "demo-01", "--words", "Show the hotel sooner", "--change", "Cut half a second from the start")
    b.edit("pieces/example/demo-01/edit.json", '"start": 0.5, "end": 3}', '"start": 1.0, "end": 3}')
    b.edit("pieces/example/demo-01/edit.json", '"start": 2, "end": 4}', '"start": 2, "end": 3.8}')
    assert "CHECK" not in b("render", "demo-01")
    b("review", "demo-01")
    assert "version: 3" in b.text("pieces/example/demo-01/piece.md")
    assert os.path.exists(b.file("pieces/example/demo-01/versions/v2.json"))
    old = json.loads(b.text("pieces/example/demo-01/versions/v2.json"))["media"]["cut"]
    new = json.loads(b.text("pieces/example/demo-01/versions/v3.json"))["media"]["cut"]
    assert old != new and "ok" in b("media", "verify", old)

    live = b.file(".studio", "live.json")
    target = ["--account", "example-account", "--platform", "instagram", "--audience", "public", "--at", "2026-03-01T17:00:00Z"]
    t = {"STUDIO_NOW": "2026-03-01T12:00:00Z"}
    json.dump({"checked_at": "2026-03-01T11:58:00Z", "posts": []}, open(live, "w"))
    rel = ["release", "demo-01", "--version", "3", *target, "--live-check", live]
    b("approve", "demo-01", "--version", 3, "--scope", "edit", "--words", "Looks good", **t)
    assert "No release approval" in b(*rel, ok=7, **t)                                    # an edit approval isn't a release
    b("approve", "demo-01", "--version", 3, "--scope", "release", "--words", "Post v3 on March 1", *target, **t)
    assert "No stops found" in b(*rel, **t)
    assert "No release approval" in b("release", "demo-01", "--version", 2, *target, "--live-check", live, ok=7, **t)
    other = [x if x != "public" else "trial" for x in rel]
    assert "No release approval" in b(*other, ok=7, **t)
    assert "Live publishing is off" in b(*rel, "--live", ok=7, **t)
    assert "more than 15 minutes" in b(*rel, ok=7, STUDIO_NOW="2026-03-01T12:30:00Z")
    cap = "Save your map before you fly. Search your city, tap download, done."
    json.dump({"checked_at": "2026-03-01T11:58:00Z", "posts": [{"status": "scheduled", "caption": cap,
               "destinations": [{"platform": "instagram", "account_handle": "example-account"}]}]}, open(live, "w"))
    assert "matching post is already scheduled" in b(*rel, "--simulate", ok=7, **t)
    json.dump({"checked_at": "2026-03-01T11:58:00Z", "posts": []}, open(live, "w"))
    assert "Simulated release recorded" in b(*rel, "--simulate", **t)
    assert "nothing was repeated" in b(*rel, "--simulate", **t)
    assert b.text("pieces/example/demo-01/receipts.jsonl").count("\n") == 1

    b("record-live", "demo-01", "--version", 3, *target, "--post-id", "p1", "--url", "https://example.com/p1")
    json.dump({"observed_at": "2026-03-02T17:00:00Z", "posts": [{"post_id": "p1", "platform": "instagram", "published_at": "2026-03-01T17:00:00Z",
               "updated_at": "2026-03-02T16:40:00Z", "stats": {"views": 610, "shares": 2, "saves": 8}, "more": {"reach": 500}}]}, open(live, "w"))
    out = b("result", "demo-01", live)
    assert "saves 8 (16 per 1,000 reached)" in out and "shares 2 (4 per 1,000 reached)" in out and "follows unknown" in out
    assert "0 new" in b("result", "demo-01", live)
    assert "Saved to the cloud and checked" in b("save")


def test_results_refuse_people_and_guesses(world, tmp_path):
    f = tmp_path / "o.json"
    base = {"version": 2, "platform": "instagram", "account": "x", "audience": "trial", "published_at": "2026-01-01T00:00:00Z",
            "observed_at": "2026-01-02T00:00:00Z"}
    f.write_text(json.dumps(dict(base, commenter="someone")))
    assert "Never store people" in world.a("result", "demo-01", f, ok=1)
    f.write_text(json.dumps(dict(base, reach="lots")))
    assert "must be a number" in world.a("result", "demo-01", f, ok=1)
    f.write_text(json.dumps(dict(base, format="tutorial")))
    out = world.a("result", "demo-01", f)
    assert "Not enough evidence" in out and "unknown reached" in out


def test_interrupted_upload_resumes_and_duplicates_are_not_sent(world, tmp_path):
    from studio.media import FolderStore, Interrupted, Media
    from studio.records import Records
    big = tmp_path / "take.mov"
    big.write_bytes(os.urandom(1_000_000))
    r = Records(world.a.path)
    store = FolderStore(world.bucket, part=65536)
    store.fail_after = 400_000
    with pytest.raises(Interrupted):
        Media(r, store).add(str(big), "original")
    assert not [n for n in os.listdir(r.path("media"))] if os.path.isdir(r.path("media")) else True
    store.fail_after, store.sent = None, 0
    rec, how = Media(r, store).add(str(big), "original")
    assert how == "resumed" and store.sent < 2 * 1_000_000 - 300_000
    copy = tmp_path / "same take, new name.mov"
    shutil.copy(big, copy)
    store.sent = 0
    again, how = Media(r, store).add(str(copy), "original")
    assert how == "duplicate" and again["id"] == rec["id"] and store.sent == 1_000_000      # only the read-back
    store.sent, store.fail_after = 0, 500_000
    out = tmp_path / "back.mov"
    with pytest.raises(Interrupted):
        Media(r, store).get(rec["id"], str(out))
    assert not out.exists()
    store.fail_after = None
    Media(r, store).get(rec["id"], str(out))
    assert out.read_bytes() == big.read_bytes()


def test_changed_bytes_are_noticed(world, tmp_path):
    f = tmp_path / "a.mov"
    f.write_bytes(b"x" * 5000)
    out = world.a("media", "add", f)
    key = next(os.path.join(d, n) for d, _, ns in os.walk(world.bucket) for n in ns)
    open(key, "r+b").write(b"y")
    assert "changed" in world.a("media", "verify", ok=5)
    assert "did not arrive intact" in world.a("media", "get", out.split(": ")[1].split(",")[0], ok=5)


# --- the real S3 client against a local S3 stand-in (moto) ---------------------------

@pytest.fixture
def s3(monkeypatch):
    pytest.importorskip("moto")
    from moto.server import ThreadedMotoServer
    server = ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    monkeypatch.setenv("STUDIO_R2_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("STUDIO_R2_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.delenv("AWS_CA_BUNDLE", raising=False)
    import boto3
    url = f"http://127.0.0.1:{port}"
    boto3.client("s3", endpoint_url=url, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test").create_bucket(Bucket="studio-test")
    yield url
    server.stop()


CFG = {"kind": "r2", "account_id": "a" * 32, "bucket": "studio-test"}


def test_r2_client_multipart_resume_range_and_no_overwrite(world, s3, tmp_path):
    from studio.media import Interrupted, Media, R2Store
    from studio.records import Records
    part = 5 * 1024 * 1024
    f = tmp_path / "take.mov"
    f.write_bytes(os.urandom(part * 2 + 1234))
    r, store = Records(world.a.path), R2Store(CFG, endpoint=s3, part=part)
    store.fail_after = part + 10
    with pytest.raises(Interrupted):
        Media(r, store).add(str(f), "original")
    fresh = R2Store(CFG, endpoint=s3, part=part)
    rec, how = Media(r, fresh).add(str(f), "original")
    assert how == "resumed"
    assert fresh.put(rec["key"], str(f), rec["sha256"]) == "exists"
    out = tmp_path / "back.mov"
    fresh.fail_after, fresh.sent = 6_000_000, 0
    with pytest.raises(Interrupted):
        Media(r, fresh).get(rec["id"], str(out))
    fresh.fail_after = None
    Media(r, fresh).get(rec["id"], str(out))
    assert out.read_bytes() == f.read_bytes()


def test_storage_refuses_wrong_account_missing_key_and_general_keys(s3, monkeypatch):
    from studio.media import R2Store
    from studio.util import StudioError
    with pytest.raises(StudioError, match="must never use"):
        R2Store(dict(CFG, forbidden_account_ids=["a" * 32]))
    with pytest.raises(StudioError, match="no Cloudflare account ID"):
        R2Store(dict(CFG, account_id=""))
    monkeypatch.delenv("STUDIO_R2_ACCESS_KEY_ID")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "general")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "general")
    monkeypatch.setattr("sys.platform", "linux")
    with pytest.raises(StudioError, match="no storage key"):
        R2Store(CFG)
