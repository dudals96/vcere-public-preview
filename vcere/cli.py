"""`python3 -m vcere capsule --repo . [--source <target>] --commit HEAD --tests-result <json>
--tests-class real|fixture [--level L2] [--answer A] [--out capsules]`

--source names another local repository whose commit is explained; it is only read (contract v0.7, DTAUQ source-ext). --repo stays the only write root, and the capsule goes to <out>/ext/<name>/, <name>
being the target worktree's directory name ( name-root). The target root must be neither the write
root, nor inside it, nor contain it; containment is decided on real paths and refused with status 2 before the commit
or the result is read. The output directory must also stay clear of the target's git directory and common directory,
wherever they lie (VC-QA-057). vcere never runs the target's code: the result is one its owner made (
given).
It is named `<name>:<path in the target>` when it lies in the target, as in v0.6 when it lies in the write root, and
refused when it lies in neither ( target-relative). tests/fixtures of both roots count as fixtures.
Containment is decided by name and by directory identity, so a case alias on a case-insensitive file system is caught
(VC-QA-056).

--level is the reader's start level (contract v0.6, DTAUQ stateless): the question is asked there and
the recommendation starts from it. No learner state is kept; carrying a result to the next capsule is the reader's
choice through --level.

--repo may name any directory inside the worktree; the worktree root (`git rev-parse --show-toplevel`) is used for
commit collection, fixture detection, source paths and output containment alike (VC-QA-013). The root is anchored
(evidence.anchor_worktree) and written through that descriptor (VC-QA-012). A result whose path resolution passes
through tests/fixtures at any step cannot be declared real: a symlinked tests/fixtures (VC-QA-022), a symlinked file
or subdirectory inside it (VC-QA-028) and an alias outside it that passes through such a symlink (VC-QA-033) are all
caught. A copy or hard link of a fixture elsewhere is not: the classification stays the caller's declaration
(contract v0.5). The path is walked, and its symlink limit enforced, whichever classification is declared (VC-QA-036);
the file opened is the canonical path os.path.realpath names (VC-QA-039).
"""
from __future__ import annotations

import argparse
import os
import sys

from .capsule import make_capsule_files
from .quiz import LABELS, LEVEL_NAMES, START_LEVEL
from .evidence import (EvidenceError, anchor_worktree, collect_commit, escape_text, git_dirs, parse_unittest_result,
                       repo_root, source_name)
from .output import bad_file_name

FIXTURE_DIR = os.path.join("tests", "fixtures")
MAX_LINKS = 40   # symlink expansions per result path (Linux SYMLOOP_MAX)


def _visited(path: str) -> list[str]:
    """Every real path the resolution of path passes through, in order; the last one is os.path.realpath(path).

    Components are resolved one at a time, as the kernel resolves them: a symlink's target is expanded in place (from
    the root when absolute, else from the link's directory) and '..' steps back from the real directory reached so
    far. The targets of intermediate symlinks are therefore visited too (VC-QA-033). A missing or unreadable
    component is taken as a plain name, as realpath does, so a following '..' erases it (VC-QA-039). More than
    MAX_LINKS expansions raise EvidenceError, as ELOOP would. The current directory is read only for a relative path;
    if it cannot be read (deleted), that is an EvidenceError too (VC-QA-038).
    """
    try:
        start = path if os.path.isabs(path) else os.path.join(os.getcwd(), path)
    except OSError as e:
        raise EvidenceError(f"{path}: relative result path, but the current directory cannot be read: {e}") from e
    pending = start.split(os.sep)[::-1]   # next component last
    current, links, visited = os.sep, 0, [os.sep]
    while pending:
        name = pending.pop()
        if name in ("", "."):
            continue
        if name == "..":
            current = os.path.dirname(current)
        else:
            try:
                target = os.readlink(os.path.join(current, name))
            except OSError:   # not a symlink, or missing
                current = os.path.join(current, name)
            else:
                links += 1
                if links > MAX_LINKS:
                    raise EvidenceError(f"{path}: more than {MAX_LINKS} symlinks while resolving the result path")
                if os.path.isabs(target):
                    current = os.sep
                pending.extend(target.split(os.sep)[::-1])
        visited.append(current)
    return visited


def _reaches(path: str, directory: str) -> bool:
    """Whether resolving path enters the resolved directory at any step (VC-QA-028, VC-QA-033).

    A symlink inside directory that points out of it, and an alias outside it that passes through such a symlink,
    both count as inside. A '..' after a symlink is resolved from the symlink's target. Each visited path is compared
    as _inside compares it, so a case alias of directory counts too (VC-QA-056).
    """
    return any(_inside(p, directory) for p in _visited(path))


def _identity(path: str) -> tuple[int, int] | None:
    """(st_dev, st_ino) of path itself, or None when it cannot be read."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _relative(path: str, directory: str) -> str | None:
    """path relative to directory when the real path path is directory or lies inside it, else None.

    Names are compared first. A spelling the file system takes as the same name but realpath keeps, such as a case
    alias on a case-insensitive file system, is caught by the identity (st_dev, st_ino) of path or one of its
    ancestors (VC-QA-056); the remainder keeps the spelling given."""
    if os.path.commonpath([directory, path]) == directory:
        return os.path.relpath(path, directory)
    want = _identity(directory)
    probe = path
    while want is not None:
        if _identity(probe) == want:
            return os.path.relpath(path, probe)
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return None


def _inside(path: str, directory: str) -> bool:
    """Whether the real path path is directory or lies inside it, by name or by identity (_relative)."""
    return _relative(path, directory) is not None


def _overlap(target: str, repo: str) -> str | None:
    """Why a target root (or a path inside it) cannot be read next to the write root repo; None when it can."""
    if target == repo or _identity(target) == _identity(repo):
        return "--source names the write root itself; build its capsule without --source"
    if _inside(target, repo):
        return "--source lies inside the write root"
    if _inside(repo, target):
        return "the write root lies inside --source; a capsule would land in the target's directory tree"
    return None


def _git_storage_overlap(target: str, out_dir: str) -> str | None:
    """Why the output directory cannot be written next to the target's git storage; None when it can (VC-QA-057).

    The target's git directory and common directory need not lie in its worktree: a `.git` file can point anywhere,
    a linked worktree's directories lie in its main repository. Each is read with one rev-parse and must neither
    contain the output directory nor lie inside it."""
    out = os.path.realpath(out_dir)
    for kind, storage in zip(("git directory", "common git directory"), git_dirs(target)):
        if _inside(out, storage) or _inside(storage, out):
            return f"the output directory overlaps the target's {kind}; a capsule would land in its git storage"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vcere", description="VC-ERE Knowledge Capsule (contract v0.7)")
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capsule", help="build a capsule for one commit and its unittest result")
    cap.add_argument("--repo", default=".", help="the VC-ERE worktree, the only write root")
    cap.add_argument("--source", help="another local repository to explain; it is only read")
    cap.add_argument("--commit", default="HEAD")
    cap.add_argument("--tests-result", required=True,
                     help="JSON written by python3 -m vcere.runtests for that commit")
    cap.add_argument("--tests-class", choices=("real", "fixture"), required=True,
                     help="declare whether the result is a real run or a fixture; there is no default")
    cap.add_argument("--level", choices=LEVEL_NAMES, default=START_LEVEL,
                     help=f"the reader's start level; the question is asked there (default {START_LEVEL})")
    cap.add_argument("--answer", help=f"answer to the comprehension question ({'/'.join(LABELS)}); omit to leave it "
                                      "unanswered")
    cap.add_argument("--out", default="capsules", help="output directory, relative to the worktree root")
    args = parser.parse_args(argv)

    try:
        repo, repo_fd = anchor_worktree(args.repo)
    except EvidenceError as e:
        print(f"vcere: {e}", file=sys.stderr)
        return 2
    try:
        return _capsule(args, repo, repo_fd)
    finally:
        os.close(repo_fd)


def _target(args, repo: str) -> tuple[str, str] | int:
    """(root, name) of the --source target, or the exit status of a refusal. The given path is compared with the
    write root before git is asked for its root, so a --source inside the write root or containing it is refused
    before any git call on it; git's root is then compared again."""
    try:
        given = os.path.realpath(args.source)
    except OSError as e:
        print(f"vcere: {e}", file=sys.stderr)
        return 1
    problem = _overlap(given, repo)
    if problem is None:
        try:
            target = repo_root(given)   # rev-parse --show-toplevel only reads
        except EvidenceError as e:
            print(f"vcere: --source: {e}", file=sys.stderr)
            return 1
        problem = _overlap(target, repo)
    if problem:
        print(f"vcere: {problem}", file=sys.stderr)
        return 2
    name = source_name(target)
    if bad_file_name(name):
        print(f"vcere: the target's directory name {name!r} cannot name an output directory", file=sys.stderr)
        return 2
    return target, name


def _capsule(args, repo: str, repo_fd: int) -> int:
    out_dir = os.path.join(repo, args.out)
    if os.path.commonpath([repo, os.path.realpath(out_dir)]) != repo:
        print("vcere: --out must stay inside the repository", file=sys.stderr)
        return 2
    target = name = None
    if args.source is not None:
        found = _target(args, repo)
        if isinstance(found, int):
            return found
        target, name = found
        out_dir = os.path.join(out_dir, "ext", name)
        try:
            problem = _git_storage_overlap(target, out_dir)
        except EvidenceError as e:
            print(f"vcere: --source: {e}", file=sys.stderr)
            return 1
        if problem:
            print(f"vcere: {problem}", file=sys.stderr)
            return 2
    fixture_dirs = [os.path.realpath(os.path.join(root, FIXTURE_DIR)) for root in (repo, target) if root]
    try:   # the walk and its link limit apply to both classifications (VC-QA-036)
        fixture_derived = any(_reaches(args.tests_result, d) for d in fixture_dirs)
        result = os.path.realpath(args.tests_result)
    except (OSError, EvidenceError) as e:
        print(f"vcere: {e}", file=sys.stderr)
        return 1
    if fixture_derived and args.tests_class == "real":
        print(f"vcere: {FIXTURE_DIR} results are fixtures and cannot be classified as real", file=sys.stderr)
        return 2
    in_repo = _relative(result, repo)
    in_target = _relative(result, target) if target is not None and in_repo is None else None
    if target is None or in_repo is not None:
        source = escape_text(in_repo if in_repo is not None else os.path.relpath(result, repo))
    elif in_target is not None:
        source = f"{name}:{escape_text(in_target)}"
    else:
        print("vcere: with --source, the result must lie in the target or in the write root", file=sys.stderr)
        return 2
    try:
        with open(result, encoding="utf-8") as fh:
            tests = parse_unittest_result(fh.read(), source, args.tests_class)
        paths = make_capsule_files(collect_commit(target or repo, args.commit), tests, out_dir, args.answer,
                                   root=repo, root_fd=repo_fd, level=args.level)
    except (OSError, EvidenceError, ValueError) as e:
        print(f"vcere: {e}", file=sys.stderr)
        return 1
    for ext in ("json", "md", "svg"):
        print(os.path.relpath(paths[ext], repo))
    return 0
