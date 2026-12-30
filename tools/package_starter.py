#!/usr/bin/env python3
"""Build the clean starter zip from committed files, after checking them for private material.

    python3 tools/package_starter.py OUTPUT_FOLDER [--private-terms FILE]

FILE holds one private word or phrase per line. Keep it outside this repository.
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.dont_write_bytecode = True

from studio import version  # noqa: E402
from studio.privacy import scan_files  # noqa: E402

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("out")
p.add_argument("--private-terms")
a = p.parse_args()
terms = []
if a.private_terms:
    with open(a.private_terms, encoding="utf-8") as f:
        terms = [t.strip() for t in f if t.strip()]
if subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip():
    sys.exit("Commit first. The starter is built only from committed files.")
names = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
found = [x for x in scan_files(ROOT, names, personal=True, extra=terms) if not x[0].startswith("tests/") or x[2].startswith("private term")]
if found:
    sys.exit("Not packaged. Look at these first:\n" + "\n".join(f"  {n}, line {line}: {kind}" for n, line, kind in found))
os.makedirs(a.out, exist_ok=True)
path = os.path.join(os.path.abspath(a.out), f"content-studio-starter-{version()}.zip")
subprocess.run(["git", "archive", "--format=zip", f"--prefix=content-studio-{version()}/", "-o", path, "HEAD"], cwd=ROOT, check=True)
print(f"Checked {len(names)} files. Built {path}")
