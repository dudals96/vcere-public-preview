"""Atomic file writes confined to one directory tree (VC-QA-002, VC-QA-012).

The root is a directory descriptor. `vcere` and `vcere.runtests` pass one that git confirmed, from inside that very
descriptor, as the worktree top level (evidence.anchor_worktree), so a root replaced before it was opened is refused
there. A caller that passes only a path gets open_root's check that the path still names the opened directory.

From the root descriptor every output directory is reached with O_NOFOLLOW at each step and created one component
at a time. Each file is a new private temporary file (O_CREAT | O_EXCL | O_NOFOLLOW) renamed over the destination,
so no existing inode is ever opened for writing and a symlink or hard link at the destination is replaced, not
written through. Before every system call that creates or writes something (each mkdir, the temporary file
creation, each write, the rename) the root and the directory chain are re-walked and compared by (device, inode);
a directory found moved or replaced at a check is refused and the temporary file removed.

Threat model (contract v0.4, DTAUQ; wording corrected in v0.5, VC-QA-032): a process with
concurrent write access to the repository is out of scope. By renaming a directory between a check and the single
system call that follows it (one mkdir, the temporary file open, one write or the rename) it can still redirect that
call. A completed mkdir or rename is never undone. A later check notices a move that persists only if another
guarded call follows; after the last rename of a write nothing checks again, the write reports success and the
renamed file stays where the move put it. A hard link made to the new temporary file keeps a second name for capsule
output.
"""
from __future__ import annotations

import os
import secrets

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _identity(st: os.stat_result) -> tuple[int, int]:
    return st.st_dev, st.st_ino


def open_root(root: str) -> int:
    """Descriptor of the plain directory realpath(root); refused unless that path still names it once open."""
    real_root = os.path.realpath(root)
    try:
        fd = os.open(real_root, _DIR_FLAGS)
    except OSError as e:
        raise ValueError(f"repository root is not a plain directory: {e.strerror}") from e
    try:
        check_root(real_root, fd)
    except BaseException:
        os.close(fd)
        raise
    return fd


def check_root(real_root: str, root_fd: int) -> None:
    try:
        moved = (os.path.realpath(real_root) != real_root
                 or _identity(os.stat(real_root, follow_symlinks=False)) != _identity(os.fstat(root_fd)))
    except OSError:
        moved = True
    if moved:
        raise ValueError("repository root was replaced during the write")


def _walk(real_root: str, root_fd: int, parts: list[str], create: bool) -> int:
    fd = os.dup(root_fd)
    try:
        for i, part in enumerate(parts):
            if create:
                _verify_chain(real_root, root_fd, parts[:i], fd, "mkdir")
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                nxt = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except OSError as e:
                raise ValueError(f"output directory component {part!r} is not a plain directory") from e
            os.close(fd)
            fd = nxt
        if create:
            _verify_chain(real_root, root_fd, parts, fd, "the first file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _verify_chain(real_root: str, root_fd: int, parts: list[str], dir_fd: int, before: str) -> None:
    """The root path still names root_fd, and walking parts from it still reaches dir_fd; checked before `before`."""
    check_root(real_root, root_fd)
    try:
        fd = _walk(real_root, root_fd, parts, create=False)
    except ValueError as e:
        raise ValueError(f"output directory was moved or replaced before {before}") from e
    try:
        same = _identity(os.fstat(fd)) == _identity(os.fstat(dir_fd))
    finally:
        os.close(fd)
    if not same:
        raise ValueError(f"output directory was moved or replaced before {before}")


def _replace(real_root: str, root_fd: int, parts: list[str], dir_fd: int, name: str, data: bytes) -> None:
    _verify_chain(real_root, root_fd, parts, dir_fd, "create")
    tmp = temp_name(name)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dir_fd)
    except OSError as e:
        raise ValueError(f"refusing to write {name}: {e.strerror}") from e
    try:
        try:
            view = memoryview(data)
            while view:
                _verify_chain(real_root, root_fd, parts, dir_fd, "write")
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)   # a failing close is still inside the cleanup below (VC-QA-027)
        _verify_chain(real_root, root_fd, parts, dir_fd, "rename")
        try:
            os.rename(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        except OSError as e:
            raise ValueError(f"refusing to write {name}: {e.strerror}") from e
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dir_fd)
        except FileNotFoundError:
            pass
        raise


def temp_name(name: str) -> str:
    """The private temporary name a write of `name` uses before its rename, 22 characters longer than `name`.

    vcere.runtests asks the file system whether it accepts a name of this length before any test runs (VC-QA-045)."""
    return f".{name}.{secrets.token_hex(8)}.tmp"


def bad_file_name(name: str) -> bool:
    """True for a name write_files refuses: empty, starting with a dot (".", ".." included) or holding a separator.

    vcere.runtests checks --out with the same rule before any test runs (VC-QA-042)."""
    return not name or name.startswith(".") or os.sep in name or bool(os.altsep and os.altsep in name)


def write_files(root: str, out_dir: str, texts: dict[str, str], root_fd: int | None = None) -> dict[str, str]:
    """Write each {name: text} into out_dir (created if missing) inside root; returns {name: path}.

    root_fd, when given, must be an open descriptor of root (the anchored worktree); otherwise root is opened here.
    """
    real_root = os.path.realpath(root)
    real_out = os.path.realpath(out_dir)
    if os.path.commonpath([real_root, real_out]) != real_root:
        raise ValueError("output directory must stay inside the repository")
    for name in texts:
        if bad_file_name(name):
            raise ValueError(f"refusing output file name {name!r}")
    rel = os.path.relpath(real_out, real_root)
    parts = [] if rel == os.curdir else rel.split(os.sep)
    if root_fd is None:
        root_fd = open_root(real_root)
    else:
        check_root(real_root, root_fd)
        root_fd = os.dup(root_fd)
    try:
        dir_fd = _walk(real_root, root_fd, parts, create=True)
        try:
            for name, text in texts.items():
                _replace(real_root, root_fd, parts, dir_fd, name, text.encode("utf-8"))
        finally:
            os.close(dir_fd)
    finally:
        os.close(root_fd)
    return {name: os.path.join(real_out, name) for name in texts}
