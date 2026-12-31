"""Private media: content-addressed objects, resumable uploads, verified bytes."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

from .util import StudioError, human, read_json, sha256_file, stamp, write_json

ROLES = {"original": "originals", "asset": "assets", "bundle": "bundles", "preview": "previews",
         "cut": "cuts", "cover": "covers", "resource": "resources"}
PART = 16 * 1024 * 1024


class Interrupted(StudioError):
    pass


def _hash_stream(chunks):
    h, n = hashlib.sha256(), 0
    for c in chunks:
        h.update(c)
        n += len(c)
    return h.hexdigest(), n


class FolderStore:
    """A plain folder that behaves like the bucket. For tests, fixtures and offline practice."""
    kind = "folder"

    def __init__(self, root, part=PART):
        self.root, self.part = os.path.abspath(root), part
        self.fail_after = None      # tests set this to cut an upload or download short
        self.sent = 0

    @property
    def label(self):
        return "local folder (simulated cloud)"

    def _p(self, key):
        return os.path.join(self.root, key)

    def size(self, key):
        self._alive()
        return os.path.getsize(self._p(key)) if os.path.exists(self._p(key)) else None

    def _alive(self):
        if not os.path.isdir(self.root):
            raise StudioError("Private storage can't be reached right now.")

    def _count(self, n):
        self.sent += n
        if self.fail_after is not None and self.sent > self.fail_after:
            raise Interrupted("The transfer was cut off. Run the same command again to continue it.")

    def put(self, key, path, sha):
        self._alive()
        dest = self._p(key)
        if os.path.exists(dest):
            return "exists"
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        part = dest + ".part"
        have = os.path.getsize(part) // self.part * self.part if os.path.exists(part) else 0
        with open(path, "rb") as src, open(part, "r+b" if have else "wb") as out:
            src.seek(have)
            out.seek(have)
            out.truncate()
            while True:
                block = src.read(self.part)
                if not block:
                    break
                self._count(len(block))
                out.write(block)
        os.replace(part, dest)
        return "resumed" if have else "sent"

    def stream(self, key, start=0):
        self._alive()
        try:
            f = open(self._p(key), "rb")
        except FileNotFoundError:
            raise StudioError(f"The stored file is missing from private storage: {key}")
        with f:
            f.seek(start)
            while True:
                block = f.read(1 << 20)
                if not block:
                    return
                self._count(len(block))
                yield block


class R2Store:
    """One private Cloudflare R2 bucket, in one named account."""
    kind = "r2"

    def __init__(self, cfg, endpoint=None, part=PART):
        account, bucket = cfg.get("account_id") or "", cfg.get("bucket") or ""
        if not re.fullmatch(r"[0-9a-f]{32}", account):
            raise StudioError("Private storage isn't set up: studio.json has no Cloudflare account ID.")
        if account in (cfg.get("forbidden_account_ids") or []):
            raise StudioError("Stopped. That Cloudflare account is marked as one Content Studio must never use.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
            raise StudioError("Private storage isn't set up: studio.json has no bucket name.")
        self.account, self.bucket, self.part = account, bucket, part
        self.endpoint = endpoint or f"https://{account}.r2.cloudflarestorage.com"
        key, secret = credentials()
        if not (key and secret):
            raise StudioError("Private storage is configured, but this environment has no storage key. "
                              "See guides/setup.md, step 4.")
        try:
            import boto3
            from botocore.config import Config
        except ImportError:
            raise StudioError("The storage library is missing. Run: python3 -m pip install -r tools/requirements.txt")
        ca = os.environ.get("AWS_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE")
        self.s3 = boto3.client("s3", endpoint_url=self.endpoint, region_name="auto", aws_access_key_id=key,
                               aws_secret_access_key=secret, aws_session_token=None, verify=ca or None,
                               config=Config(signature_version="s3v4", retries={"max_attempts": 4, "mode": "standard"},
                                             request_checksum_calculation="when_required",
                                             response_checksum_validation="when_required",
                                             s3={"addressing_style": "path"}))
        self.fail_after, self.sent = None, 0

    @property
    def label(self):
        return f"private bucket {self.bucket}"

    def _count(self, n):
        self.sent += n
        if self.fail_after is not None and self.sent > self.fail_after:
            raise Interrupted("The transfer was cut off. Run the same command again to continue it.")

    def _call(self, fn, **kw):
        from botocore.exceptions import BotoCoreError, ClientError
        try:
            return fn(Bucket=self.bucket, **kw)
        except ClientError as e:
            code = e.response["Error"].get("Code", "")
            status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status == 404 or code in ("404", "NoSuchKey", "NotFound"):
                if code == "NoSuchBucket":
                    raise StudioError(f"The bucket {self.bucket} doesn't exist in this account.")
                return None
            if status in (401, 403):
                raise StudioError("Private storage refused this key. Check its bucket, permission and expiry date.")
            if status == 412:
                return "exists"
            raise StudioError(f"Private storage returned an error: {code or status}")
        except BotoCoreError as e:
            raise StudioError(f"Private storage can't be reached right now ({type(e).__name__}).")

    def size(self, key):
        r = self._call(self.s3.head_object, Key=key)
        return None if r is None else r["ContentLength"]

    def put(self, key, path, sha):
        if self.size(key) is not None:
            return "exists"
        total, meta = os.path.getsize(path), {"sha256": sha}
        if total <= self.part:
            with open(path, "rb") as f:
                self._count(total)
                r = self._call(self.s3.put_object, Key=key, Body=f, Metadata=meta, IfNoneMatch="*")
            return "exists" if r == "exists" else "sent"
        upload, done = self._unfinished(key, path)
        resumed = bool(done)
        if not upload:
            upload = self._call(self.s3.create_multipart_upload, Key=key, Metadata=meta)["UploadId"]
        with open(path, "rb") as f:
            for n in range(1, -(-total // self.part) + 1):
                if n in done:
                    continue
                f.seek((n - 1) * self.part)
                block = f.read(self.part)
                self._count(len(block))
                r = self._call(self.s3.upload_part, Key=key, UploadId=upload, PartNumber=n, Body=block)
                done[n] = r["ETag"]
        r = self._call(self.s3.complete_multipart_upload, Key=key, UploadId=upload, IfNoneMatch="*",
                       MultipartUpload={"Parts": [{"PartNumber": n, "ETag": done[n]} for n in sorted(done)]})
        return "exists" if r == "exists" else "resumed" if resumed else "sent"

    def _unfinished(self, key, path):
        """Find an interrupted upload of this exact file and the parts that match it."""
        r = self._call(self.s3.list_multipart_uploads, Prefix=key) or {}
        for u in r.get("Uploads") or []:
            if u["Key"] != key:
                continue
            done, marker = {}, 0
            while True:
                parts = self._call(self.s3.list_parts, Key=key, UploadId=u["UploadId"], PartNumberMarker=marker)
                if not parts:
                    break
                with open(path, "rb") as f:
                    for p in parts.get("Parts") or []:
                        f.seek((p["PartNumber"] - 1) * self.part)
                        if hashlib.md5(f.read(self.part)).hexdigest() == p["ETag"].strip('"'):
                            done[p["PartNumber"]] = p["ETag"]
                if not parts.get("IsTruncated"):
                    return u["UploadId"], done
                marker = parts["NextPartNumberMarker"]
        return None, {}

    def stream(self, key, start=0):
        r = self._call(self.s3.get_object, Key=key, **({"Range": f"bytes={start}-"} if start else {}))
        if r is None:
            raise StudioError(f"The stored file is missing from private storage: {key}")
        for block in r["Body"].iter_chunks(1 << 20):
            self._count(len(block))
            yield block

    def refuses_strangers(self, key):
        """Ask for the object with no credentials. True only when access is refused."""
        try:
            urllib.request.urlopen(f"{self.endpoint}/{self.bucket}/{key}", timeout=20).close()
            return False
        except urllib.error.HTTPError as e:
            return e.code in (400, 401, 403)


def credentials():
    """Studio-specific names only. A general AWS key on the machine is never used."""
    key, secret = os.environ.get("STUDIO_R2_ACCESS_KEY_ID"), os.environ.get("STUDIO_R2_SECRET_ACCESS_KEY")
    if key and secret:
        return key, secret
    if sys.platform == "darwin":
        def item(name):
            p = subprocess.run(["security", "find-generic-password", "-s", "content-studio-r2", "-a", name, "-w"],
                               capture_output=True, text=True)
            return p.stdout.strip() if p.returncode == 0 else None
        return item("access_key_id"), item("secret_access_key")
    return None, None


def open_store(records):
    cfg = records.config.get("media") or {}
    if cfg.get("kind") == "r2":
        return R2Store(cfg)
    if cfg.get("kind") == "folder":
        root = cfg.get("path") or ""
        return FolderStore(root if os.path.isabs(root) else records.path(root), cfg.get("part_bytes") or PART)
    raise StudioError("Private media storage isn't connected yet. Research and writing still work. See guides/setup.md, step 4.")


class Media:
    def __init__(self, records, store=None):
        self.r = records
        self._store = store

    @property
    def store(self):
        if self._store is None:
            self._store = open_store(self.r)
        return self._store

    def record(self, asset):
        p = self.r.path("media", f"{asset}.json")
        if not os.path.exists(p):
            raise StudioError(f"No media record for {asset}.")
        return read_json(p)

    def all(self):
        base = self.r.path("media")
        names = sorted(os.listdir(base)) if os.path.isdir(base) else []
        return [read_json(os.path.join(base, n)) for n in names if n.startswith("a-") and n.endswith(".json")]

    def add(self, path, role, piece=None, source=None, licence=None, name=None, private=False):
        if role not in ROLES:
            raise StudioError(f"Role must be one of: {', '.join(ROLES)}")
        if not os.path.isfile(path):
            raise StudioError(f"No file at {path}")
        before = os.stat(path)
        if not before.st_size:
            raise StudioError(f"{os.path.basename(path)} is empty.")
        sha = sha256_file(path)
        asset, name = f"a-{sha[:16]}", name or os.path.basename(path)
        rec_path = self.r.path("media", f"{asset}.json")
        known = read_json(rec_path) if os.path.exists(rec_path) else None
        if known and known["sha256"] != sha:
            raise StudioError("Two different files share a short id. Stopped so neither is replaced.")
        ext = re.sub(r"[^.a-z0-9]", "", os.path.splitext(name)[1].lower())
        key = known["key"] if known else f"{ROLES[role]}/{sha}{ext}"
        how = self.store.put(key, path, sha)
        after = os.stat(path)
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise StudioError(f"{name} changed while it was being copied. Wait until it has finished saving, then add it again.")
        got, size = _hash_stream(self.store.stream(key))
        if got != sha or size != before.st_size:
            raise StudioError(f"{name} did not arrive intact, so it isn't marked available. Your original is untouched.", 5)
        rec = known or {"id": asset, "sha256": sha, "size": size, "name": name, "role": role, "key": key,
                        "source": source, "licence": licence, "created": stamp(), **({"private": True} if private else {})}
        rec["verified_at"], rec["store"] = stamp(), self.store.kind
        write_json(rec_path, rec)
        if piece:
            self.link(piece, role, asset)
        return rec, ("duplicate" if known else how)

    def link(self, piece, role, asset):
        self.record(asset)
        pid, piece = self.r.find_piece(piece)
        meta, body = self.r.load(pid, piece)
        if (meta.get("media") or {}).get(role) != asset:
            meta["media"] = dict(meta.get("media") or {}, **{role: asset})
            self.r.store(pid, piece, meta, body)
            self.r.bump_if_changed(pid, piece)

    def cached(self, rec):
        return self.r.local("cache", rec["sha256"] + os.path.splitext(rec["key"])[1])

    def get(self, asset, to=None):
        """Fetch one file, continuing a partial download, and check every byte."""
        rec = self.record(asset)
        path = to or self.cached(rec)
        if os.path.exists(path):
            if sha256_file(path) == rec["sha256"]:
                return path
            if to:
                raise StudioError(f"A different file is already at {to}. Nothing was replaced.")
            os.unlink(path)
        fetch_verified(self.store, rec, path)
        return path

    def verify(self, assets=None):
        out = []
        for rec in ([self.record(a) for a in assets] if assets else self.all()):
            try:
                got, size = _hash_stream(self.store.stream(rec["key"]))
                out.append((rec, "ok" if (got, size) == (rec["sha256"], rec["size"]) else "changed"))
            except StudioError as e:
                out.append((rec, str(e)))
        return out


def fetch_verified(store, rec, path):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    part = path + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > rec["size"]:
        os.unlink(part)
        have = 0
    if shutil.disk_usage(folder).free < rec["size"] - have:
        raise StudioError(f"Not enough free space for {rec['name']} ({human(rec['size'])}).", 6)
    if have < rec["size"]:
        with open(part, "ab") as f:
            for block in store.stream(rec["key"], have):
                f.write(block)
    if sha256_file(part) != rec["sha256"]:
        os.unlink(part)
        raise StudioError(f"{rec['name']} did not arrive intact and was discarded. Run the command again.", 5)
    os.replace(part, path)
