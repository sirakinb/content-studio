"""Checks for credentials, temporary links and personal details."""
from __future__ import annotations

import os
import re

from .util import StudioError

SECRETS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})",
    "AWS or R2 access key": r"\bAKIA[0-9A-Z]{16}\b",
    "API key": r"\b(?:sk|rk|pk)[-_](?:live|test|ant|proj)[-_][A-Za-z0-9_-]{12,}",
    "Google key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "bearer token": r"(?i)\bauthorization\s*[:=]\s*[\"']?bearer\s+[A-Za-z0-9._~+/-]{16,}",
    "assigned secret": r"(?i)\b(?:secret|password|passwd|api[_-]?key|access[_-]?key|token)\w*[\"']?\s*[:=]\s*"
                       r"[\"']?(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{24,}",
    "temporary signed link": r"(?i)[?&](?:X-Amz-Signature|X-Goog-Signature|Signature|sig)=[A-Za-z0-9%/+_-]{16,}",
}
EMAIL = r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org)|users\.noreply)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
PERSONAL = {
    "email address": EMAIL,
    "home folder path": r"(?:/Users/|/home/|C:\\Users\\)(?!you\b|example\b|<)[A-Za-z0-9._-]+",
    "phone number": r"(?<![\w.-])\+?1?[ .-]?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])",
}


def scan_text(text, personal=False, extra=()):
    """Return [(kind, line number)]. Never returns the matched value."""
    rules = dict(SECRETS)
    if personal:
        rules.update(PERSONAL)
    for term in extra:
        rules[f"private term #{len(rules)}"] = r"(?i)(?<!\w)" + re.escape(term) + r"(?!\w)"
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        for kind, rule in rules.items():
            if re.search(rule, line):
                found.append((kind, n))
    return found


def scan_files(root, names, personal=False, extra=()):
    found = []
    for name in names:
        path = os.path.join(root, name)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        with open(path, "rb") as f:
            data = f.read()
        if b"\0" in data[:4096]:
            continue
        for kind, line in scan_text(data.decode("utf-8", "replace"), personal, extra):
            found.append((name, line, kind))
    return found


def require_clean(root, names):
    found = scan_files(root, names)
    if found:
        lines = "\n".join(f"  {n}, line {line}: {kind}" for n, line, kind in found[:20])
        raise StudioError("Nothing was saved. These records look like they hold a credential or a "
                          f"temporary link. Remove it, then save again.\n{lines}", 4)
