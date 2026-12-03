"""Nonblocking process lock for experiments on this workstation.

The lock file must never be deleted while processes may be using it.
Crash recovery and unresolved-resource checks belong to the session journal.
"""
from contextlib import contextmanager
import fcntl
from pathlib import Path


@contextmanager
def experiment_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                "Another experiment holds the shared live lock"
            ) from exc
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
