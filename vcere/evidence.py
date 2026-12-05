"""Read-only evidence: one commit of a git repository and one structured unittest result.

Only `git rev-parse`, `git show`, `git cat-file commit`, `git ls-tree` and `git rev-list --max-parents=0` are run,
from the worktree root, with the caller's GIT_* environment and global/system git configuration removed, lazy fetching
from a promisor remote disabled and optional locks off; nothing is written and nothing is fetched. The repository may
be another project's worktree, which is only read (contract v0.7, DTAUQ source-ext). Every later
stage cites these records by evidence ref: `commit:<sha>`, `file:<path>`, `tests:<result source>`, `test:<test id>`.

The result file is written by `python3 -m vcere.runtests` (contract v0.5). `parse_unittest_result` checks that it
is internally consistent (every count equals its records, every execution of a started test has records that one
real execution can produce, no fixture record falls inside an execution). It cannot authenticate a result: whether
it is `real` or a `fixture` is declared by the caller.

Text that comes from the test suite (test ids, subtest descriptions) is stored escaped (escape_text), so every
stored string is valid UTF-8 without NUL and unescape_text returns the exact original (contract v0.5, VC-QA-031).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass

from .output import check_root, open_root

STATUS_KO = {"A": "추가", "M": "수정", "D": "삭제", "T": "유형 변경"}
SHA_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")   # SHA-1 or SHA-256 object id
MAX_COUNT = 10 ** 9


class EvidenceError(ValueError):
    pass


@dataclass(frozen=True)
class FileChange:
    path: str
    status: str            # A / M / D / T from `git show --name-status --no-renames`
    added: int | None      # None for binary files
    deleted: int | None

    @property
    def ref(self) -> str:
        return f"file:{self.path}"


@dataclass(frozen=True)
class SourceIdentity:
    """The repository a commit was read from, without any absolute path (contract v0.7, DTAUQ
    name-root)."""
    name: str                 # the worktree directory name, escaped (escape_text)
    roots: tuple[str, ...]    # sorted full ids of the root commits reachable from the commit
    shallow: bool             # roots holds shallow boundary commits, not true roots


@dataclass(frozen=True)
class CommitEvidence:
    sha: str
    short: str
    subject: str
    body: str
    author: str
    date: str
    files: tuple[FileChange, ...]
    top_level: tuple[str, ...] = ()   # names of the commit's top-level tree entries, sorted (contract v0.6, A1 ls-tree)
    source: SourceIdentity | None = None   # set by collect_commit (contract v0.7, A1 capsule-3-all)

    @property
    def ref(self) -> str:
        return f"commit:{self.sha}"


@dataclass(frozen=True)
class TestRecord:
    """One result event of the runner: addSuccess, addFailure, addError, addSkip, addSubTest, addExpectedFailure or
    addUnexpectedSuccess. One execution can have several (a failure and a tearDown error)."""
    occurrence: int | None  # index into started of the execution it belongs to; None for fixture records
    test_id: str
    kind: str              # test / subtest / fixture (setUpClass, setUpModule and their tearDowns)
    params: str            # subtest description such as "(i=1)"; empty for test and fixture records
    outcome: str

    @property
    def ref(self) -> str:
        return f"test:{self.test_id}"


@dataclass(frozen=True)
class TestEvidence:
    source: str
    classification: str    # real / fixture
    runner: str
    python: str
    status: str            # OK / FAILED / NO TESTS RAN, as the stdlib runner decides it
    ran: int
    passed: int
    subtests_passed: int
    failures: int
    errors: int
    skipped: int
    expected_failures: int
    unexpected_successes: int
    started: tuple[str, ...]
    records: tuple[TestRecord, ...]

    @property
    def ref(self) -> str:
        return f"tests:{self.source}"


OUTCOMES = ("ok", "FAIL", "ERROR", "skipped", "expected failure", "unexpected success")
KIND_OUTCOMES = {"test": OUTCOMES, "subtest": ("ok", "FAIL", "ERROR", "skipped"), "fixture": ("ERROR", "skipped")}
FINAL = ("ok", "expected failure", "unexpected success")   # TestCase.run reports at most one, last (case.py 676-683)
STATUSES = ("OK", "FAILED", "NO TESTS RAN")
COUNTED = {"FAIL": "failures", "ERROR": "errors", "skipped": "skipped", "expected failure": "expected_failures",
           "unexpected success": "unexpected_successes"}
TEST_COUNTS = ("ran", "passed", "subtests_passed") + tuple(COUNTED.values())
RESULT_SCHEMA = "vcere-unittest-3"
RESULT_KEYS = ("schema", "runner", "python", "argv", "status", "started", "records") + TEST_COUNTS
RECORD_KEYS = ("occurrence", "test_id", "kind", "params", "outcome")
TEXT_KEYS = RECORD_KEYS[1:]


def _git_env() -> dict:
    """The caller's environment without GIT_* variables (GIT_DIR, GIT_CONFIG_COUNT, GIT_EXTERNAL_DIFF ...) and
    without global/system configuration, so only the repository and the options below decide the output.

    GIT_NO_LAZY_FETCH=1 stops a partial clone from fetching a missing object from its promisor remote: the
    command fails instead, without network access or a write to the object database (VC-QA-029).

    GIT_NO_REPLACE_OBJECTS=1 and GIT_GRAFT_FILE=/dev/null make git read the stored commits, not the view that
    repository-local replace refs or info/grafts give, so the parent list and every diff describe the same original
    objects and a merge cannot pass as a commit with zero or one parent (VC-QA-044, DTAUQ).

    GIT_OPTIONAL_LOCKS=0 keeps any command from refreshing the index opportunistically, so reading another project's
    worktree writes nothing there (contract v0.7, DTAUQ snapshot-sandbox)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    return env


def _git_bytes(repo: str | int, *args: str) -> bytes:
    """Run git in repo: a path (`git -C`), or an open directory descriptor that the child changes into.

    GIT_GRAFT_FILE makes git print an advice hint that grafts are deprecated; it is turned off, so the message of a
    failing call holds only git's own error lines (DTAUQ include).

    log.showRoot=true keeps a repository-local log.showRoot=false from hiding the diff of a root commit, which would
    explain it with no changed files (DTAUQ fix)."""
    where = {"pass_fds": (repo,), "preexec_fn": lambda: os.fchdir(repo)} if isinstance(repo, int) else {}
    cmd = ["git", *(() if where else ("-C", repo)), "-c", "log.showSignature=false", "-c", "log.showRoot=true",
           "-c", "i18n.logOutputEncoding=UTF-8", "-c", "advice.graftFileDeprecated=false", *args]
    try:
        out = subprocess.run(cmd, check=True, capture_output=True, env=_git_env(), **where)
    except FileNotFoundError as e:
        raise EvidenceError("git is not installed") from e
    except subprocess.CalledProcessError as e:
        raise EvidenceError(f"git {' '.join(args[:2])} failed: {e.stderr.decode('utf-8', 'replace').strip()}") from e
    return out.stdout


def _git(repo: str | int, *args: str) -> str:
    """_git_bytes decoded as UTF-8."""
    out = _git_bytes(repo, *args)
    try:
        return out.decode("utf-8")   # bytes, so no newline translation touches a \r in a path
    except UnicodeDecodeError as e:
        raise EvidenceError("git output is not UTF-8 (non-UTF-8 paths and messages are refused)") from e


def repo_root(path: str | int) -> str:
    """The worktree root that contains path (a subdirectory is accepted, as git accepts it)."""
    top = _git(path, "rev-parse", "--show-toplevel")
    if not top.endswith("\n") or "\n" in top[:-1] or not top[:-1]:
        raise EvidenceError("unexpected git rev-parse --show-toplevel output")
    return os.path.realpath(top[:-1])


def git_dirs(root: str) -> tuple[str, str]:
    """The real paths of the git directory and the common git directory of the worktree root (VC-QA-057).

    One `rev-parse --path-format=absolute --absolute-git-dir --git-common-dir`; it only reads."""
    out = _git(root, "rev-parse", "--path-format=absolute", "--absolute-git-dir", "--git-common-dir")
    lines = out.split("\n")
    if len(lines) != 3 or lines[2] or not all(os.path.isabs(line) for line in lines[:2]):
        raise EvidenceError("unexpected git rev-parse --absolute-git-dir --git-common-dir output")
    return os.path.realpath(lines[0]), os.path.realpath(lines[1])


def anchor_worktree(path: str) -> tuple[str, int]:
    """(root, descriptor) of the worktree that contains path, for writing inside it (VC-QA-012).

    The root git names is opened first; git is then asked again from inside that descriptor and must name the same
    root, and the root path must still name the descriptor. A root replaced by another directory before it was
    opened is therefore refused instead of being written to. The caller closes the descriptor.
    """
    root = repo_root(path)
    try:
        fd = open_root(root)
    except ValueError as e:
        raise EvidenceError(str(e)) from e
    try:
        if repo_root(fd) != root:
            raise EvidenceError("worktree root was replaced before it was opened")
        check_root(root, fd)
    except ValueError as e:
        os.close(fd)
        raise EvidenceError(str(e)) from e
    except BaseException:
        os.close(fd)
        raise
    return root, fd


def _resolve_commit(repo: str, rev: str) -> str:
    """Resolve `rev` to the full object id of a commit; blobs, trees and options are refused."""
    if not rev or rev.startswith("-"):
        raise EvidenceError(f"revision must not be empty or start with '-': {rev!r}")
    try:
        sha = _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}").strip()
    except EvidenceError as e:
        raise EvidenceError(f"not a commit: {rev!r}") from e
    if not SHA_RE.fullmatch(sha):
        raise EvidenceError(f"git did not resolve {rev!r} to a full commit id")
    return sha


def _nul_fields(text: str) -> list[str]:
    if text and not text.endswith("\x00"):
        raise EvidenceError("unexpected git -z output framing")
    return text.split("\x00")[:-1] if text else []


def _stored_parents(repo: str, sha: str) -> list[str]:
    """The parent lines of the commit object as stored, read with git cat-file. A shallow clone hides the parents of
    its boundary commits from every other git command, but not from the object itself (VC-QA-047)."""
    header = _git_bytes(repo, "cat-file", "commit", sha).split(b"\n\n", 1)[0]   # the message may be in any encoding
    parents = [line[len(b"parent "):].decode("ascii", "replace") for line in header.split(b"\n")
               if line.startswith(b"parent ")]
    if not all(SHA_RE.fullmatch(p) for p in parents):
        raise EvidenceError("unexpected parent line in the commit object")
    return parents


def collect_commit(repo: str, rev: str) -> CommitEvidence:
    """Commit evidence from the worktree root of repo; paths are root-relative whatever repo points at.

    A merge commit is refused (VC-AR-005, DTAUQ refuse): git show diffs it as a combined diff, which
    lists only files that differ from every parent, so its explanation would silently omit files. Parents are the
    original ones, with replace refs and grafts ignored (_git_env), so a supported commit has zero or one parent.

    The parents are counted from the stored commit object, and the commit is refused when git's view of them differs
    (VC-QA-047, DTAUQ raw-parents): at a shallow boundary git shows no parent and would diff the
    commit as if every file were added, and a merge there would pass as a root commit.

    --ignore-submodules=none keeps diff.ignoreSubmodules or submodule.<name>.ignore in the repository configuration
    from dropping submodule entries from the diff (DTAUQ include)."""
    repo = repo_root(repo)
    sha = _resolve_commit(repo, rev)
    head = _git(repo, "show", "-s", "--no-color", "--format=%H%x00%h%x00%s%x00%b%x00%an%x00%aI%x00%P", sha, "--")
    if not head.endswith("\n"):
        raise EvidenceError("unexpected commit header from git show")
    fields = head[:-1].split("\x00")
    if len(fields) != 7:
        raise EvidenceError("unexpected commit header from git show")
    got, short, subject, body, author, date, parents = fields
    if got != sha or not short or not sha.startswith(short):
        raise EvidenceError("git show returned a different object than the resolved commit")
    shown, stored = parents.split(), _stored_parents(repo, sha)
    if max(len(shown), len(stored)) > 1:
        raise EvidenceError(f"{sha} is a merge commit with {max(len(shown), len(stored))} parents; "
                            "the first slice explains single-parent commits only")
    if shown != stored:
        raise EvidenceError(f"{sha} is at a shallow boundary: git shows {len(shown)} of its {len(stored)} stored "
                            "parents, so its diff would be wrong; explain it from a deeper or full clone")
    diff = ("--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-relative", "--ignore-submodules=none",
            "--format=", "-z")

    numstat = {}
    for record in _nul_fields(_git(repo, "show", *diff, "--numstat", sha, "--")):
        parts = record.split("\t", 2)
        if len(parts) != 3 or not parts[2] or not all(n == "-" or n.isdigit() for n in parts[:2]):
            raise EvidenceError(f"unexpected numstat record: {record!r}")
        added, deleted, path = parts
        numstat[path] = (None if added == "-" else int(added), None if deleted == "-" else int(deleted))

    fields = _nul_fields(_git(repo, "show", *diff, "--name-status", sha, "--"))
    if len(fields) % 2:
        raise EvidenceError("unexpected name-status output")
    files = []
    for status, path in zip(fields[0::2], fields[1::2]):
        if status[:1] not in STATUS_KO or not path:
            raise EvidenceError(f"unexpected name-status record: {status!r}")
        added, deleted = numstat.get(path, (None, None))
        files.append(FileChange(path, status[0], added, deleted))
    return CommitEvidence(sha, short, subject, body.strip(), author, date, tuple(sorted(files, key=lambda f: f.path)),
                          top_level_entries(repo, sha), source_identity(repo, sha))


def source_name(root: str) -> str:
    """The stored name of a worktree: its directory name, escaped (DTAUQ name-root)."""
    return escape_text(os.path.basename(root))


def source_identity(repo: str, sha: str) -> SourceIdentity:
    """Name and root commits of the worktree root repo, for the commit sha (contract v0.7, DTAUQ).

    The roots come from `git rev-list --max-parents=0`, one full id per line. In a shallow clone git reports the
    boundary commits as roots; a reported root whose stored commit object still has parent lines (_stored_parents,
    VC-QA-047) is such a boundary, and the identity says so with shallow=True."""
    out = _git(repo, "rev-list", "--max-parents=0", sha, "--")
    roots = out.split("\n")[:-1] if out.endswith("\n") else None
    if not roots or not all(SHA_RE.fullmatch(r) for r in roots) or len(set(roots)) != len(roots):
        raise EvidenceError("unexpected git rev-list --max-parents=0 output")
    return SourceIdentity(source_name(repo), tuple(sorted(roots)), any(_stored_parents(repo, r) for r in roots))


def top_level_entries(repo: str, sha: str) -> tuple[str, ...]:
    """Names of the top-level entries of the commit's tree, sorted, read with `git ls-tree --name-only -z` under the
    same hardening as every other call (contract v0.6, DTAUQ ls-tree). The L2 question takes its
    distractors from them, so the checker can regenerate it from the capsule alone."""
    names = _nul_fields(_git(repo, "ls-tree", "--name-only", "-z", sha))
    if not all(n and "/" not in n for n in names) or len(set(names)) != len(names):
        raise EvidenceError("unexpected git ls-tree output")
    return tuple(sorted(names))


def is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_COUNT


# Escaped form (contract v0.5, DTAUQ): backslash, C0 and C1 controls (NUL included), DEL and
# surrogates are written as \\, \xNN and \uXXXX; everything else, Korean included, stays as it is.
_UNSAFE = re.compile(r"[\\\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_ESCAPE = re.compile(r"\\(\\|x[0-9a-f]{2}|u[0-9a-f]{4})")


def _escape_char(m: re.Match) -> str:
    c = ord(m.group())
    return "\\\\" if c == 0x5c else f"\\x{c:02x}" if c < 0x100 else f"\\u{c:04x}"


def escape_text(text: str) -> str:
    """The stored form of text from the test suite; unescape_text(escape_text(s)) == s for every str s."""
    return _UNSAFE.sub(_escape_char, text)


def unescape_text(text: str) -> str:
    return _ESCAPE.sub(lambda m: "\\" if m.group(1) == "\\" else chr(int(m.group(1)[1:], 16)), text)


def is_text(value) -> bool:
    """A stored string in canonical escaped form: no raw NUL, control or surrogate, and every backslash starts the
    one escape escape_text would write, so it encodes as UTF-8 and decodes back without loss."""
    return isinstance(value, str) and escape_text(unescape_text(value)) == value


def tally(started, records) -> dict:
    """Counts and status the stdlib runner derives from these events (TextTestRunner.run, Python 3.14)."""
    counts = dict.fromkeys(TEST_COUNTS, 0)
    counts["ran"] = len(started)
    for r in records:
        if r.outcome == "ok":
            counts["passed" if r.kind == "test" else "subtests_passed"] += 1
        else:
            counts[COUNTED[r.outcome]] += 1
    if counts["failures"] or counts["errors"] or counts["unexpected_successes"]:
        counts["status"] = "FAILED"
    elif counts["ran"] == 0 and counts["skipped"] == 0:
        counts["status"] = "NO TESTS RAN"
    else:
        counts["status"] = "OK"
    return counts


def _occurrence_problem(recs: list[TestRecord]) -> str | None:
    """Why the records of one execution cannot come from one TestCase.run (observed on 3.14.6, see FIX_CYCLE3.md).

    ok, expected failure and unexpected success are final: at most one, the last record, and only successful
    subtests may precede it. Without a final outcome the execution needs a FAIL, ERROR or skip; skipped is not
    final and may repeat or mix with FAIL and ERROR (a skip followed by a cleanup error).
    """
    final = [r for r in recs if r.kind == "test" and r.outcome in FINAL]
    passing_subtests = [r for r in recs if r.kind == "subtest" and r.outcome == "ok"]
    if final:
        if len(final) > 1 or recs[-1] is not final[0] or len(passing_subtests) != len(recs) - 1:
            return f"{final[0].outcome} must be the only final record, after successful subtests only"
    elif len(passing_subtests) == len(recs):
        return "an execution without a final outcome needs a FAIL, ERROR or skip record"
    return None


def check_results(obj: dict, where: str) -> list[str]:
    """Shape and consistency of status, counts, started and records in a result file or capsule `tests`.

    started lists every execution in run order (a test id may repeat). Every record of a test or subtest names the
    execution it belongs to by occurrence, in run order; fixture records belong to none, whatever their test id says,
    since a test may choose any id() (VC-QA-035). A fixture runs outside TestCase.run, so no execution resumes after
    a fixture record (VC-QA-030). Every execution has records that one execution can produce (_occurrence_problem),
    and every count equals its records exactly. Every string is in escaped form (is_text). A test id may be empty,
    as id() may return "" (VC-QA-037); a fixture's display name never is, since unittest.suite always builds it from
    the fixture method and its class or module.
    """
    errors: list[str] = []
    started, records = obj.get("started"), obj.get("records")
    if obj.get("status") not in STATUSES:
        errors.append(f"{where}.status must be one of {', '.join(STATUSES)}")
    if not all(is_count(obj.get(k)) for k in TEST_COUNTS):
        errors.append(f"{where} counts must be integers from 0 to {MAX_COUNT}")
    if not isinstance(started, list) or not all(is_text(t) for t in started):
        errors.append(f"{where}.started must be a list of test ids")
        return errors
    if not isinstance(records, list):
        errors.append(f"{where}.records must be a list")
        return errors
    parsed: list[TestRecord] = []
    last, floor = -1, 0   # floor: the first execution that may still have records
    for i, r in enumerate(records):
        if not isinstance(r, dict) or set(r) != set(RECORD_KEYS) or not all(is_text(r[k]) for k in TEXT_KEYS):
            errors.append(f"{where}.records[{i}] must have fields {', '.join(RECORD_KEYS)}")
            continue
        rec = TestRecord(**r)
        if rec.kind not in KIND_OUTCOMES or rec.outcome not in KIND_OUTCOMES[rec.kind]:
            errors.append(f"{where}.records[{i}]: outcome {rec.outcome!r} is not possible for kind {rec.kind!r}")
            continue
        if (rec.kind == "fixture" and not rec.test_id) or (rec.kind == "subtest") != bool(rec.params):
            errors.append(f"{where}.records[{i}]: a fixture needs its display name, and params exactly for subtests")
            continue
        if rec.kind == "fixture":   # its test id is a display name and may equal a started id (VC-QA-035)
            if rec.occurrence is not None:
                errors.append(f"{where}.records[{i}]: a fixture record belongs to no started test")
                continue
            floor = last + 1
        elif not is_count(rec.occurrence) or rec.occurrence >= len(started) or started[rec.occurrence] != rec.test_id:
            errors.append(f"{where}.records[{i}]: occurrence does not name an execution of {rec.test_id!r}")
            continue
        elif rec.occurrence < last:
            errors.append(f"{where}.records[{i}]: records are not in run order")
            continue
        elif rec.occurrence < floor:
            errors.append(f"{where}.records[{i}]: a fixture record falls inside execution {rec.occurrence}")
            continue
        else:
            last = rec.occurrence
        parsed.append(rec)
    if errors:
        return errors
    by_occurrence: dict[int, list[TestRecord]] = {}
    for rec in parsed:
        if rec.kind != "fixture":
            by_occurrence.setdefault(rec.occurrence, []).append(rec)
    if len(by_occurrence) != len(started):
        errors.append(f"{where}: started tests without any result record")
    for occurrence, recs in sorted(by_occurrence.items()):
        problem = _occurrence_problem(recs)
        if problem:
            errors.append(f"{where}: execution {occurrence} of {started[occurrence]!r}: {problem}")
    expected = tally(started, parsed)
    for key, value in expected.items():
        if obj.get(key) != value:
            errors.append(f"{where}.{key} does not match the records ({value})")
    return errors


def _no_duplicates(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise EvidenceError(f"duplicate key in unittest result: {sorted(k for k in set(keys) if keys.count(k) > 1)}")
    return dict(pairs)


def _refuse_constant(name: str):
    raise EvidenceError(f"non-standard JSON constant in unittest result: {name}")


def parse_unittest_result(text: str, source: str, classification: str) -> TestEvidence:
    """Parse the JSON written by `python3 -m vcere.runtests` and check it (see check_results).

    Raises EvidenceError for duplicate keys, trailing data, NaN/Infinity, unknown fields or any inconsistency.
    """
    if classification not in ("real", "fixture"):
        raise EvidenceError("classification must be 'real' or 'fixture'")
    if not is_text(source) or not source:   # VC-QA-034
        raise EvidenceError("result source must be a non-empty string in escaped form")
    try:
        obj = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_refuse_constant)
    except (json.JSONDecodeError, RecursionError) as e:
        raise EvidenceError(f"unittest result is not one JSON document: {e}") from e
    except ValueError as e:   # oversized integer literal
        raise EvidenceError(f"unittest result rejected: {e}") from e
    if not isinstance(obj, dict) or set(obj) != set(RESULT_KEYS):
        raise EvidenceError(f"unittest result keys must be {', '.join(RESULT_KEYS)}")
    if obj["schema"] != RESULT_SCHEMA:
        raise EvidenceError(f"unittest result schema must be {RESULT_SCHEMA}")
    if not all(is_text(obj[k]) and obj[k] for k in ("runner", "python")) or not isinstance(obj["argv"], list) \
            or not all(is_text(a) for a in obj["argv"]):
        raise EvidenceError("unittest result runner, python and argv must be strings")
    problems = check_results(obj, "result")
    if problems:
        raise EvidenceError("inconsistent unittest result: " + "; ".join(problems))
    return TestEvidence(source, classification, obj["runner"], obj["python"], obj["status"],
                        *(obj[k] for k in TEST_COUNTS), tuple(obj["started"]),
                        tuple(TestRecord(**r) for r in obj["records"]))
