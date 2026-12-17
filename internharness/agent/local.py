"""Local write primitives shared by the agent commands."""

import fcntl
import json
import os
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

DIRECTORY_FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW
SEARCH_FLAGS = DIRECTORY_FLAGS | getattr(os, "O_SEARCH", getattr(os, "O_PATH", os.O_RDONLY))
WRITER_LOCK_TIMEOUT = 2.0
WRITER_LOCK_POLL = 0.025


def canonical_root(root: Path) -> Path:
    # On macOS /tmp and /var are system aliases. Leave all user-controlled
    # components unresolved so the descriptor walk can reject symbolic links.
    path = Path(root).expanduser().absolute()
    for alias in (Path("/tmp"), Path("/var")):
        target = Path("/private") / alias.name
        if alias.is_symlink() and alias.resolve() == target and path.is_relative_to(alias):
            return target / path.relative_to(alias)
    return path


@contextmanager
def open_directory(parent, parts, *, create=False):
    """Open each directory relative to its pinned parent, without following links."""
    fd = os.dup(parent)
    try:
        for index, part in enumerate(parts):
            # Traversal needs search access. The final directory is used for reads and fsync.
            flags = SEARCH_FLAGS if index < len(parts) - 1 else DIRECTORY_FLAGS | os.O_RDONLY
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def open_absolute_directory(path: Path, *, create=False):
    parts = path.parts[1:]
    flags = SEARCH_FLAGS if parts else DIRECTORY_FLAGS | os.O_RDONLY
    anchor = os.open(path.anchor, flags)
    try:
        with open_directory(anchor, parts, create=create) as fd:
            yield fd
    finally:
        os.close(anchor)


def read_regular(parent, name, *, limit=None):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Expected a regular file.")
        data = stream.read() if limit is None else stream.read(limit + 1)
        if limit is not None and len(data) > limit:
            raise ValueError("File exceeds size limit.")
        return data


def replace_regular(parent, name, data):
    try:
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        mode = 0o600
    else:
        if not stat.S_ISREG(current.st_mode):
            raise ValueError("Expected a regular file.")
        mode = stat.S_IMODE(current.st_mode)
    temporary = f".{name}.{uuid4().hex}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(temporary, flags, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
    finally:
        try:
            os.unlink(temporary, dir_fd=parent)
        except FileNotFoundError:
            pass


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


@contextmanager
def writer_lock(parent: int, name: str):
    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=parent)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Writer lock must be a regular file.")
        deadline = time.monotonic() + WRITER_LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(max(0, min(WRITER_LOCK_POLL, deadline - time.monotonic())))
                if time.monotonic() >= deadline:
                    raise ValueError("LOCK_TIMEOUT: Another InternHarness write is in progress.") from None
        yield
    finally:
        os.close(fd)
