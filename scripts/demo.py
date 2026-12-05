"""Reproduce a real capsule using a synthetic two-commit Git project."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vcere.capsule import check_capsule

STAMP = "2026-01-01T00:00:00+00:00"
BASELINE = """from collections import Counter

def counts(lines):
    return dict(Counter(line.lower() for line in lines))
"""
UPDATED = """from collections import Counter

def counts(lines):
    cleaned = (line.strip().lower() for line in lines)
    return dict(Counter(line for line in cleaned if line))
"""
TESTS = """import unittest
from notes import counts

class NoteCounts(unittest.TestCase):
    def test_case_insensitivity(self):
        self.assertEqual(counts(["Review", "review"]), {"review": 2})

    def test_blank_lines_are_ignored(self):
        self.assertEqual(counts(["", " ", " review "]), {"review": 1})

    def test_distinct_notes(self):
        self.assertEqual(counts(["plan", "review"]), {"plan": 1, "review": 1})
"""


def run_demo() -> Path:
    out = ROOT / ".demo-output"
    if out.is_symlink():
        raise RuntimeError("The demo output path must not be a symlink.")
    out.mkdir(exist_ok=True)

    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    with tempfile.TemporaryDirectory(prefix="vcere-demo-") as scratch:
        base = Path(scratch)
        home = base / "home"
        home.mkdir()
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TEMPLATE_DIR="",
            GIT_AUTHOR_NAME="VC-ERE Demo",
            GIT_AUTHOR_EMAIL="demo@example.invalid",
            GIT_COMMITTER_NAME="VC-ERE Demo",
            GIT_COMMITTER_EMAIL="demo@example.invalid",
            GIT_AUTHOR_DATE=STAMP,
            GIT_COMMITTER_DATE=STAMP,
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH=str(ROOT),
            XDG_CONFIG_HOME=str(home),
            HOME=str(home),
        )
        target = base / "demo-notes"
        work = base / "preview"
        target.mkdir()
        work.mkdir()

        def run(cwd, *args):
            return subprocess.run(args, cwd=cwd, env=env, check=True, text=True,
                                  stdout=subprocess.PIPE).stdout.strip()

        def git(repo, *args):
            return run(repo, "git", "-c", "maintenance.auto=false", *args)

        for repo in (target, work):
            git(repo, "init", "-q", "--object-format=sha1", "--initial-branch=main")
        (target / "notes.py").write_text(BASELINE, encoding="utf-8")
        git(target, "add", "notes.py")
        git(target, "commit", "-qm", "Add a note counter")
        (target / "notes.py").write_text(UPDATED, encoding="utf-8")
        (target / "tests").mkdir()
        (target / "tests" / "__init__.py").touch()
        (target / "tests" / "test_notes.py").write_text(TESTS, encoding="utf-8")
        git(target, "add", "notes.py", "tests")
        git(target, "commit", "-qm", "Ignore blank notes and trim whitespace",
            "-m", "Pasted note lists include separators and trailing spaces. Normalize them before counting.")
        sha = git(target, "rev-parse", "HEAD")
        run(target, sys.executable, "-m", "vcere.runtests", "--repo", ".", "--out", "results/unittest.json")
        def target_hashes():
            return {p.relative_to(target).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in target.rglob("*") if p.is_file() and ".git" not in p.relative_to(target).parts}

        original_files = target_hashes()
        before = git(target, "status", "--porcelain", "--untracked-files=all")
        run(work, sys.executable, "-m", "vcere", "capsule", "--repo", ".", "--source",
            str(target), "--commit", sha, "--tests-result", str(target / "results/unittest.json"),
            "--tests-class", "real")
        if (git(target, "rev-parse", "HEAD") != sha
                or git(target, "status", "--porcelain", "--untracked-files=all") != before
                or target_hashes() != original_files):
            raise RuntimeError("The demo target changed during capsule generation.")
        capsule = work / "capsules" / "ext" / target.name / sha
        doc = json.loads(capsule.with_suffix(".json").read_text(encoding="utf-8"))
        if check_capsule(doc) or doc["commit"]["sha"] != sha or doc["tests"]["passed"] != 3:
            raise RuntimeError("Unexpected capsule evidence.")
        ET.parse(capsule.with_suffix(".svg"))
        for suffix in (".json", ".md", ".svg"):
            dest = out / f"{sha}{suffix}"
            with tempfile.NamedTemporaryFile(dir=out, delete=False) as staging:
                staging.write(capsule.with_suffix(suffix).read_bytes())
            os.replace(staging.name, dest)
    print(f"Demo capsule: {out.relative_to(ROOT) / (sha + '.md')}")
    return out / sha


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_demo()
