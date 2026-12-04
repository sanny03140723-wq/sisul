"""Process-scoped writer locks for the archive."""
from contextlib import contextmanager
import os
from pathlib import Path


class FileLockBusy(RuntimeError):
    pass


@contextmanager
def exclusive_file_lock(path):
    """Keep the lock file in place. Closing the handle releases its OS lock."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if stream.seek(0, 2) == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise FileLockBusy(path) from exc
        else:
            import fcntl
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise FileLockBusy(path) from exc
        yield
