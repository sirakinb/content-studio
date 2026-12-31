"""Shared helpers. Standard library only, Python 3.9 or newer."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import tempfile


class StudioError(Exception):
    """A problem to show in plain language. `code` is the exit status."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def now():
    """Current time in UTC. STUDIO_NOW lets tests and fixtures set the clock."""
    fixed = os.environ.get("STUDIO_NOW")
    if fixed:
        return parse_time(fixed)
    return dt.datetime.now(dt.timezone.utc)


def stamp(t=None):
    return (t or now()).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text):
    try:
        t = dt.datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        raise StudioError(f"Not a time I can read: {text!r}. Use 2026-01-31T14:00:00Z.")
    if t.tzinfo is None:
        raise StudioError(f"{text!r} has no time zone. Add Z or an offset such as -05:00.")
    return t


def slug(text, limit=48):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:limit].strip("-") or "untitled"


def check_id(text, what="name"):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", text or ""):
        raise StudioError(f"{text!r} is not a valid {what}. Use lowercase letters, digits and dashes.")
    return text


def run(cmd, cwd=None, check=True, timeout=None, env=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        p = subprocess.CompletedProcess(cmd, 124, "", f"timed out after {timeout:g} seconds")
    if check and p.returncode:
        tail = (p.stderr or p.stdout).strip().splitlines()[-6:]
        raise StudioError(f"`{' '.join(map(str, cmd[:3]))}` failed:\n" + "\n".join(tail))
    return p


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sha256_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    """Write through a temporary file so an interrupted save never truncates a record."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def read_json(path, default=None):
    try:
        return json.loads(read(path))
    except FileNotFoundError:
        if default is not None:
            return default
        raise StudioError(f"Missing file: {path}")
    except json.JSONDecodeError as e:
        raise StudioError(f"{path} is not valid JSON: {e}")


def write_json(path, value):
    write(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    return [json.loads(line) for line in read(path).splitlines() if line.strip()]


def append_jsonl(path, value):
    old = read(path) if os.path.exists(path) else ""
    write(path, old + json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")


# --- Markdown records: flat front matter plus "## Section" blocks -----------

def parse_md(text):
    meta, body = {}, text
    if text.startswith("---\n"):
        head, sep, rest = text[4:].partition("\n---\n")
        if not sep:
            raise StudioError("A record's header has no closing --- line.")
        body = rest
        for line in head.splitlines():
            if not line.strip():
                continue
            key, sep, value = line.partition(":")
            if not sep:
                raise StudioError(f"Can't read this header line: {line!r}")
            value = value.strip()
            try:
                meta[key.strip()] = json.loads(value) if value else None
            except json.JSONDecodeError:
                meta[key.strip()] = value
    return meta, body.lstrip("\n")


def dump_md(meta, body):
    lines = ["---"]
    for k, v in meta.items():
        if v is None:
            lines.append(f"{k}:")
            continue
        if isinstance(v, str):
            out = v
            try:
                json.loads(v)
                out = json.dumps(v)
            except json.JSONDecodeError:
                if "\n" in v or v != v.strip() or not v or v[0] in "[{\"":
                    out = json.dumps(v, ensure_ascii=False)
        else:
            out = json.dumps(v, ensure_ascii=False, sort_keys=True)
        lines.append(f"{k}: {out}")
    return "\n".join(lines) + "\n---\n\n" + body.strip("\n") + "\n"


def sections(body):
    out, name, buf = {}, None, []
    for line in body.splitlines():
        if line.startswith("## "):
            if name is not None:
                out[name] = "\n".join(buf).strip()
            name, buf = line[3:].strip(), []
        elif name is not None:
            buf.append(line)
    if name is not None:
        out[name] = "\n".join(buf).strip()
    return out


def set_section(body, name, text):
    """Replace one section and leave the others exactly as written."""
    out, skipping, done = [], False, False
    for line in body.splitlines():
        if line.startswith("## "):
            skipping = line[3:].strip() == name
            if skipping:
                out += [line, "", text.strip(), ""]
                done = True
                continue
        if not skipping:
            out.append(line)
    if not done:
        out += ["", f"## {name}", "", text.strip()]
    return "\n".join(out).strip("\n") + "\n"


def human(n):
    n = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000
