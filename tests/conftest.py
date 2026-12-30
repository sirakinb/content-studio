import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))


class Copy:
    """One isolated working copy, driven only through the real command line."""

    def __init__(self, home, path, env):
        self.path, self.env = str(path), dict(env, STUDIO_RECORDS=str(path))

    def __call__(self, *args, ok=0, **env):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "studio"), *map(str, args)], cwd=self.path if os.path.isdir(self.path) else ROOT,
                           capture_output=True, text=True, env=dict(self.env, **env))
        out = p.stdout + p.stderr
        if ok is not None:
            assert p.returncode == ok, out
        return out

    def file(self, *parts):
        return os.path.join(self.path, *parts)

    def text(self, *parts):
        with open(self.file(*parts), encoding="utf-8") as f:
            return f.read()

    def edit(self, name, old, new):
        t = self.text(name)
        assert old in t
        with open(self.file(name), "w", encoding="utf-8") as f:
            f.write(t.replace(old, new))

    def config(self, **changes):
        with open(self.file("studio.json"), encoding="utf-8") as f:
            c = json.load(f)
        c.update(changes)
        with open(self.file("studio.json"), "w", encoding="utf-8") as f:
            json.dump(c, f, indent=2)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.path, capture_output=True, text=True, env=self.env, check=True).stdout.strip()


class World:
    def __init__(self, tmp):
        self.tmp = tmp
        self.cloud, self.bucket = str(tmp / "cloud.git"), str(tmp / "bucket")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("STUDIO_", "GIT_CONFIG"))}
        self.env.update(HOME=str(tmp / "home"), STUDIO_STATE=str(tmp / "state"), GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_NOSYSTEM="1")
        os.makedirs(self.env["HOME"])
        os.makedirs(self.bucket)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.cloud], check=True)
        self.a = Copy(self, tmp / "a" / "studio-records", self.env)
        os.makedirs(tmp / "a")
        subprocess.run([sys.executable, os.path.join(ROOT, "studio"), "setup", "--to", self.a.path, "--creator", "Test Creator", "--apply"],
                       check=True, capture_output=True, env=self.env)
        self.a.config(media={"kind": "folder", "path": self.bucket, "part_bytes": 65536})
        self.a.git("remote", "add", "origin", self.cloud)
        self.a.git("commit", "-qam", "Use the practice folder")
        self.a.git("push", "-q", "origin", "main")

    def fresh(self, name):
        """A new session: only a clone of the cloud copy, nothing else."""
        path = self.tmp / name / "studio-records"
        os.makedirs(path.parent)
        subprocess.run(["git", "clone", "-q", self.cloud, str(path)], check=True, env=self.env)
        return Copy(self, path, self.env)

    def offline(self, off):
        a, b = self.cloud, self.cloud + ".off"
        shutil.move(a, b) if off else shutil.move(b, a)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    """An original synthetic recording: moving pattern, visible clock, soft tone."""
    path = str(tmp_path_factory.mktemp("clip") / "recording.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=540x960:r=30:d=8", "-f", "lavfi", "-i",
                    "sine=frequency=220:duration=8,volume=0.4,tremolo=f=4:d=0.6", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path], check=True)
    return path
