"""`python3 -m vcere.runtests [--repo .] [--start tests] [--out evidence/unittest.json]`

Structured unittest evidence (contract v0.5: DTAUQ,,). Runs
stdlib unittest discovery from the worktree root with a TextTestResult that also records every result event with the
execution (occurrence) it belongs to, and writes them as one JSON document (schema vcere-unittest-3) inside the
repository. Test ids, subtest descriptions and argv are stored escaped (evidence.escape_text), so a subTest message
with NUL or a lone surrogate is kept without loss (VC-QA-031). The usual verbose text goes to stderr for people; it is
not evidence and is never parsed. Test stdout/stderr is buffered by the runner (buffer=True), so it cannot mix with
the records.

Exit status: 0 OK, 1 FAILED, 5 NO TESTS RAN (as `python -m unittest`), 2 usage, discovery or write error. --start
and --out are checked before any test runs, and the caller's working directory is restored on return (vcere 0.5.3).
Since 0.5.4 the --out check also refuses an existing directory, a parent that is not a directory and any name the
writer refuses (VC-QA-042), and every diagnostic is one escaped line (VC-QA-043). Since 0.5.5 the check uses the
destination the writer will use (resolved parent, leaf symlink replaced, file system name length; VC-QA-045, 048),
and argument errors are one escaped line too (VC-QA-046).
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import platform
import sys
import unittest

from . import __version__
from .evidence import (RESULT_SCHEMA, TEST_COUNTS, EvidenceError, TestRecord, anchor_worktree, check_results,
                       escape_text, tally)
from .output import bad_file_name, temp_name, write_files


class RecordingResult(unittest.TextTestResult):
    """TextTestResult that keeps (occurrence, test id, kind, subtest params, outcome) for each add* call, in call
    order. The occurrence is the index in started of the execution between startTest and stopTest (VC-QA-024)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.started: list[str] = []
        self.records: list[TestRecord] = []
        self._occurrence: int | None = None

    def _record(self, test, outcome: str) -> None:
        if isinstance(test, unittest.case._SubTest):
            parent = test.test_case.id()
            self.records.append(TestRecord(self._occurrence, escape_text(parent), "subtest",
                                           escape_text(test.id()[len(parent) + 1:]), outcome))
        elif isinstance(test, unittest.TestCase):
            self.records.append(TestRecord(self._occurrence, escape_text(test.id()), "test", "", outcome))
        else:   # unittest.suite._ErrorHolder: setUpClass, setUpModule and their tearDowns
            self.records.append(TestRecord(None, escape_text(test.id()), "fixture", "", outcome))

    def startTest(self, test):
        self.started.append(escape_text(test.id()))
        self._occurrence = len(self.started) - 1
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self._occurrence = None

    def addSuccess(self, test):
        self._record(test, "ok")
        super().addSuccess(test)

    def addFailure(self, test, err):
        self._record(test, "FAIL")
        super().addFailure(test, err)

    def addError(self, test, err):
        self._record(test, "ERROR")
        super().addError(test, err)

    def addSkip(self, test, reason):
        self._record(test, "skipped")
        super().addSkip(test, reason)

    def addExpectedFailure(self, test, err):
        self._record(test, "expected failure")
        super().addExpectedFailure(test, err)

    def addUnexpectedSuccess(self, test):
        self._record(test, "unexpected success")
        super().addUnexpectedSuccess(test)

    def addSubTest(self, test, subtest, err):
        if err is None:
            self._record(subtest, "ok")   # VC-QA-023; counted as subtests_passed, never as passed
        else:
            self._record(subtest, "FAIL" if issubclass(err[0], test.failureException) else "ERROR")
        super().addSubTest(test, subtest, err)


def result_record(result: RecordingResult, argv: list[str]) -> dict:
    """The JSON document for one finished run; its counts are cross-checked against the runner's own lists."""
    counts = tally(result.started, result.records)
    runner_view = {"ran": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
                   "skipped": len(result.skipped), "expected_failures": len(result.expectedFailures),
                   "unexpected_successes": len(result.unexpectedSuccesses)}
    if any(counts[k] != v for k, v in runner_view.items()) or (counts["status"] == "FAILED") == result.wasSuccessful():
        raise EvidenceError(f"recorded events disagree with the runner: {counts} vs {runner_view}")
    doc = {"schema": RESULT_SCHEMA, "runner": f"vcere {__version__}", "python": platform.python_version(),
           "argv": [escape_text(a) for a in argv], "status": counts["status"], **{k: counts[k] for k in TEST_COUNTS},
           "started": result.started, "records": [vars(r) for r in result.records]}
    problems = check_results(doc, "result")
    if problems:
        raise EvidenceError("recorded events disagree with the runner: " + "; ".join(problems))
    return doc


def run(suite: unittest.TestSuite, stream, argv: list[str]) -> dict:
    runner = unittest.TextTestRunner(stream=stream, verbosity=2, buffer=True, resultclass=RecordingResult)
    return result_record(runner.run(suite), argv)


def _inside(root: str, path: str) -> bool:
    return os.path.commonpath([root, os.path.realpath(path)]) == root


def _too_long(directory: str, names: list[str]) -> bool:
    """True when the file system of `directory` refuses one of `names` as too long. Asked with a read-only lstat
    relative to the directory, so the limit is the file system's own (255 bytes on ext4, 255 UTF-16 units on APFS)
    and the length of the directory path does not count, as it does not for the writer."""
    try:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return False
    try:
        for name in names:
            try:
                os.lstat(name, dir_fd=fd)
            except OSError as e:
                if e.errno == errno.ENAMETOOLONG:
                    return True
    finally:
        os.close(fd)
    return False


def _usage_problem(root: str, start: str, out: str) -> str | None:
    """Why --start or --out cannot work, checked before any test runs (VC-QA-041, VC-AR-003, VC-QA-042); None when
    both can. --out is checked as write_files will use it (VC-QA-045, VC-QA-048): the parent directory resolved with
    realpath, the file name by the writer's own rule (output.bad_file_name), the leaf entry itself without following
    a symlink there (the writer replaces a symlink, not its target), and the names the writer will create (missing
    directories and output.temp_name) against the file system's length limit."""
    start = os.path.join(root, start)
    if not _inside(root, start) or not os.path.isdir(start):
        return "--start must name an existing directory inside the repository"
    parent, name = os.path.realpath(os.path.dirname(out)), os.path.basename(out)
    if not _inside(root, parent) or os.path.commonpath([root, os.path.normpath(os.path.join(parent, name))]) != root:
        return "--out must stay inside the repository"
    if bad_file_name(name):
        return "--out must name a file, and the name must not start with a dot"
    leaf = os.path.join(parent, name)
    if os.path.isdir(leaf) and not os.path.islink(leaf):
        return "--out names an existing directory"
    existing, missing = parent, []
    while not os.path.lexists(existing):   # every directory above an existing entry exists
        existing, part = os.path.split(existing)
        missing.insert(0, part)
    if not os.path.isdir(existing):
        return "--out has a parent that is not a directory"
    if _too_long(existing, [*missing, temp_name(name)]):
        return "--out has a name that is too long for the file system"
    return None


def _fail(message: str) -> int:
    """One escaped line on stderr, so a message with a line break stays one line (VC-QA-043); exit status 2."""
    print(f"vcere.runtests: {escape_text(message)}", file=sys.stderr)
    return 2


class _ParseError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    """An argument error is raised for main to report through _fail (VC-QA-046), instead of argparse printing the
    usage block and its message itself. --help still prints the help text on stdout and exits 0."""

    def error(self, message):
        raise _ParseError(message)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(prog="vcere.runtests", description="structured unittest evidence (contract v0.5)")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--start", default="tests", help="discovery start directory, relative to the worktree root")
    parser.add_argument("--out", default=os.path.join("evidence", "unittest.json"),
                        help="result file, relative to the worktree root")
    try:
        args = parser.parse_args(argv)
    except _ParseError as e:
        return _fail(str(e))
    try:
        root, root_fd = anchor_worktree(args.repo)
    except EvidenceError as e:
        return _fail(str(e))
    try:   # discovery runs from the root; the caller's directory is restored afterwards when it was readable
        cwd_fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        cwd_fd = None
    try:
        out = os.path.join(root, args.out)
        problem = _usage_problem(root, args.start, out)
        if problem:
            return _fail(problem)
        os.fchdir(root_fd)
        try:
            suite = unittest.defaultTestLoader.discover(args.start, top_level_dir=root)
        except (ImportError, AssertionError, OSError) as e:
            return _fail(f"test discovery failed: {e}")
        record = run(suite, sys.stderr, ["discover", "-s", args.start, "-t", "."])
        try:
            write_files(root, os.path.dirname(out), {os.path.basename(out): json.dumps(record, indent=1) + "\n"},
                        root_fd=root_fd)
        except (OSError, ValueError) as e:
            return _fail(str(e))
    finally:
        os.close(root_fd)
        if cwd_fd is not None:
            try:
                os.fchdir(cwd_fd)
            except OSError:
                pass
            os.close(cwd_fd)
    print(os.path.relpath(out, root))
    return {"OK": 0, "FAILED": 1, "NO TESTS RAN": 5}[record["status"]]


if __name__ == "__main__":
    sys.exit(main())
