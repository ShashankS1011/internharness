"""Local write primitives shared by the agent commands."""

import json
import os
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

try:
    import fcntl
except ImportError:
    fcntl = None

DIRECTORY_FLAGS = getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
SEARCH_FLAGS = DIRECTORY_FLAGS | getattr(os, "O_SEARCH", getattr(os, "O_PATH", os.O_RDONLY))
WRITER_LOCK_TIMEOUT = 2.0
WRITER_LOCK_POLL = 0.025


def require_local_platform():
    if sys.platform not in {"darwin", "linux"} or fcntl is None:
        raise ValueError("UNSUPPORTED_PLATFORM: The InternHarness agent requires macOS or Linux. "
                         "On Windows, run it inside WSL.")


def canonical_root(root: Path) -> Path:
    # On macOS /tmp and /var are system aliases. Leave all user-controlled
    # components unresolved so the descriptor walk can reject symbolic links.
    path = Path(root).expanduser().absolute()
    for alias in (Path("/tmp"), Path("/var")):
        target = Path("/private") / alias.name
        if alias.is_symlink() and alias.resolve() == target and path.is_relative_to(alias):
            return target / path.relative_to(alias)
    return path


def check_private_root(path: Path) -> None:
    """Keep student files outside repositories and common publication and sync locations."""
    home = Path.home()
    path = Path(os.path.abspath(path))
    message = ("INVALID_INPUT: Choose a dedicated private student folder outside Git repositories, "
               "web roots, and synced folders.")
    if path == path.parent or str(path).casefold() == str(canonical_root(home)).casefold():
        raise ValueError(message)
    known_roots = (
        home / "Public", home / "Sites", home / "Library/CloudStorage",
        home / "Library/Mobile Documents", Path("/var/www"), Path("/srv/www"),
        Path("/usr/local/var/www"), Path("/opt/homebrew/var/www"), Path("/Library/WebServer/Documents"),
    )
    known_roots = {str(canonical_root(root)).casefold() for root in known_roots}
    sync_names = ("dropbox", "onedrive", "google drive", "icloud drive", "box sync")
    for ancestor in (path, *path.parents):
        name = ancestor.name.casefold()
        if (
            str(ancestor).casefold() in known_roots
            or name in {".git", "public_html", "wwwroot"}
            or any(name == provider or name.startswith((f"{provider} - ", f"{provider}-"))
                   for provider in sync_names)
            or (ancestor / ".git").exists() or (ancestor / ".git").is_symlink()
            or ((ancestor / "HEAD").is_file() and (ancestor / "objects").is_dir() and (ancestor / "refs").is_dir())
        ):
            raise ValueError(message)


@contextmanager
def open_directory(parent, parts, *, create=False):
    """Open each directory relative to its pinned parent, without following links."""
    require_local_platform()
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
    require_local_platform()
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
def lock_descriptor(fd: int, *, shared=False):
    require_local_platform()
    mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    deadline = time.monotonic() + WRITER_LOCK_TIMEOUT
    while True:
        try:
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(max(0, min(WRITER_LOCK_POLL, deadline - time.monotonic())))
            if time.monotonic() >= deadline:
                raise ValueError("LOCK_TIMEOUT: Another InternHarness operation is in progress.") from None
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def writer_lock(parent: int, name: str):
    require_local_platform()
    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=parent)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Writer lock must be a regular file.")
        with lock_descriptor(fd):
            yield
    finally:
        os.close(fd)
