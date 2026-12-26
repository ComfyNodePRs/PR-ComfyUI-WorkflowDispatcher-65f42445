# SPDX-License-Identifier: GPL-3.0-only
"""File queue shared by the node and Python publishers."""

import errno
import json
import os
import re
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

if os.name == "nt":
    import msvcrt
else:
    import fcntl


DATA_DIR = Path(__file__).resolve().parent / "data"
INSTRUCTION_NAME = re.compile(r"[0-9]{20}_[0-9a-f]{32}\.json")


def _is_plain_entry(info, expected_type):
    attributes = getattr(info, "st_file_attributes", 0)
    return expected_type(info.st_mode) and not (attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _check_entry(path, expected_type):
    if not _is_plain_entry(path.lstat(), expected_type):
        raise OSError(f"Unexpected file type or link: {path}")


def _prepare_directory(directory):
    directory.mkdir(exist_ok=True)
    _check_entry(directory, stat.S_ISDIR)


@contextmanager
def _queue_lock(directory, timeout):
    lock_path = directory / "queue.lock"
    try:
        _check_entry(lock_path, stat.S_ISREG)
    except FileNotFoundError:
        pass
    # Closing the handle releases the lock, including on process exit.
    with lock_path.open("a+b") as handle:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError("queue.lock is busy") from exc
                time.sleep(0.01)
        yield


def _candidates(directory):
    return [path for path in directory.iterdir() if INSTRUCTION_NAME.fullmatch(path.name)]


def snapshot(directory):
    _prepare_directory(directory)
    with _queue_lock(directory, timeout=0.25):
        paths = _candidates(directory)
    return sorted(paths, key=lambda path: path.name)


def read_instruction(path):
    info = path.lstat()
    if not _is_plain_entry(info, stat.S_ISREG) or info.st_nlink > 1:
        return None
    return path.read_text(encoding="utf-8-sig")


@contextmanager
def _staged_text(directory, text):
    handle = tempfile.NamedTemporaryFile(
        dir=directory, suffix=".tmp", mode="w", encoding="utf-8", delete=False
    )
    path = Path(handle.name)
    try:
        with handle:
            handle.write(text)
        yield path
    finally:
        path.unlink(missing_ok=True)


def _reserve_number(directory):
    sequence = directory / "queue.seq"
    try:
        _check_entry(sequence, stat.S_ISREG)
    except FileNotFoundError:
        if _candidates(directory):
            raise ValueError("Missing queue.seq with pending instructions")
        previous = 0
    else:
        value = sequence.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[0-9]{1,20}", value):
            raise ValueError("Invalid queue.seq")
        previous = int(value)

    number = previous + 1
    if number >= 10**20:
        raise OverflowError("Queue sequence exhausted")
    with _staged_text(directory, str(number)) as temporary:
        temporary.replace(sequence)
    return number


def publish(instruction, directory=DATA_DIR):
    """Publish one JSON object. An interrupted publication can leave a sequence gap."""
    directory = Path(directory)
    _prepare_directory(directory)
    text = json.dumps(instruction, ensure_ascii=False, allow_nan=False)
    with _staged_text(directory, text) as temporary:
        with _queue_lock(directory, timeout=5):
            number = _reserve_number(directory)
            target = directory / f"{number:020d}_{uuid4().hex}.json"
            if os.name == "nt":
                temporary.rename(target)
            else:
                # POSIX rename can overwrite a target. A hard link creates it exclusively.
                os.link(temporary, target)
                temporary.unlink()
            return target
