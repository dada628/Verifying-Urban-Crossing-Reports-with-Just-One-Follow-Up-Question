"""Run serially after dependency installation and production build, never during another suite."""
import _thread
from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
import sys
from urllib.request import urlopen

import judge


@contextmanager
def must_raise(kind, stage):
    try:
        yield
    except kind:
        print("PASS", stage, kind.__name__)
    else:
        raise AssertionError(stage)


def main():
    judge.isolate()
    import r20
    judge.precheck()
    for n in (3000, 8000):
        with socket.socket() as mine:
            mine.bind(("127.0.0.1", n))
            mine.listen()
            with must_raise(RuntimeError, f"busy {n}"):
                judge.precheck()
            with socket.create_connection(mine.getsockname(), 2):
                mine.accept()[0].close()
    for argv in (["--online"], ["--mode", "online"]):
        p = subprocess.run([sys.executable, "scripts/judge.py", *argv])
        assert p.returncode == 2
    orig = r20.DEV["PY"]
    launch = r20.DEV["launch"]
    try:
        r20.DEV["PY"] = Path("missing-backend-for-preflight")
        with must_raise(FileNotFoundError, "missing backend"):
            with r20.services("offline"):
                raise AssertionError()
        # A real started API must also be reaped if Next cannot be launched.
        r20.DEV["PY"] = orig
        def fail(*args):
            raise OSError("injected frontend failure")
        r20.DEV["launch"] = fail
        with must_raise(OSError, "frontend injection"):
            with r20.services("offline"):
                raise AssertionError()
    finally:
        r20.DEV["PY"] = orig
        r20.DEV["launch"] = launch
    with must_raise(KeyboardInterrupt, "interrupt running servers"):
        with r20.services("offline") as old:
            with must_raise(SystemExit, "duplicate service"):
                with r20.services("offline"):
                    raise AssertionError()
            assert urlopen("http://127.0.0.1:3000/", timeout=15).status == 200
            _thread.interrupt_main()
    assert not old.parent.exists()
    r20.require_ports()
    with r20.services("offline") as new:
        assert old != new
        for url in ("http://127.0.0.1:8000/api/health", "http://127.0.0.1:3000/"):
            with urlopen(url, timeout=15) as response:
                assert response.status == 200
    assert not new.parent.exists()
    r20.require_ports()
    print("PASS actual restart, temporary databases cleaned, no listeners")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    main()
