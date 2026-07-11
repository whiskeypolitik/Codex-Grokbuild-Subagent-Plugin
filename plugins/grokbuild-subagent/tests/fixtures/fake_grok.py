#!/opt/homebrew/bin/python3
"""Offline fake Grok child used by bounded runner tests.

The executable intentionally has no dependency on the bridge.  Test behavior
is selected by environment variables so no test invokes the installed Grok
binary or performs network work.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


_descendant: subprocess.Popen[bytes] | None = None


def _record_descendant_status(returncode: int | None) -> None:
    path = os.environ.get("FAKE_GROK_DESCENDANT_STATUS_FILE", "")
    if not path:
        return
    _write_json(
        path,
        {
            "descendant_returncode": returncode,
            "parent_pid": os.getpid(),
        },
    )


def _handle_term(signum: int, _frame: object) -> None:
    global _descendant
    if _descendant is not None:
        _descendant.terminate()
        try:
            _descendant.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            _descendant.kill()
            _descendant.wait(timeout=2.0)
        _record_descendant_status(_descendant.returncode)
    raise SystemExit(128 + signum)


def _write_json(path: str, payload: object) -> None:
    if not path:
        return
    Path(path).write_text(json.dumps(payload), encoding="utf-8")


def main() -> int:
    if "--version" in sys.argv[1:]:
        version_mode = os.environ.get("FAKE_GROK_VERSION_MODE", "")
        if version_mode == "stdout_over":
            os.write(1, b"v" * (262144 + 1))
            return 0
        if version_mode == "stderr_over":
            os.write(2, b"e" * (262144 + 1))
            return 0
        print(os.environ.get("FAKE_GROK_VERSION", "grok fake 9.9.9"), flush=True)
        return int(os.environ.get("FAKE_GROK_VERSION_EXIT", "0"))

    _write_json(os.environ.get("FAKE_GROK_ARGV_FILE", ""), sys.argv[1:])
    mode = os.environ.get("FAKE_GROK_MODE", "valid")
    if mode == "timeout" or mode == "cancel":
        global _descendant
        signal.signal(signal.SIGTERM, _handle_term)
        child = os.environ.get("FAKE_GROK_CHILD_PID_FILE", "")
        if child:
            _descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            Path(child).write_text(str(_descendant.pid), encoding="ascii")
        else:
            _descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        sleep_seconds = float(os.environ.get("FAKE_GROK_SLEEP", "2"))
        time.sleep(sleep_seconds)
    elif mode == "leader_exits":
        child = os.environ.get("FAKE_GROK_CHILD_PID_FILE", "")
        ready = os.environ.get("FAKE_GROK_DESCENDANT_READY_FILE", "")
        _descendant = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import os,signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                "p=os.environ.get('FAKE_GROK_DESCENDANT_READY_FILE'); "
                "open(p,'w').write('ready') if p else None; time.sleep(60)",
            ]
        )
        if ready:
            deadline = time.monotonic() + 2.0
            while not Path(ready).exists() and time.monotonic() < deadline:
                time.sleep(0.005)
        if child:
            Path(child).write_text(str(_descendant.pid), encoding="ascii")
        time.sleep(float(os.environ.get("FAKE_GROK_SLEEP", "5")))
    elif mode == "post_exit_over":
        report = (
            "STATUS: DONE\n"
            "FILES_CHANGED: fake.txt\n"
            "TESTS_RUN: fake-check\n"
            "RESULT: fake child completed\n"
            "CONCERNS:\n"
        ).encode("utf-8")
        os.write(2, b"e" * (262144 + 1))
        os.write(1, report)
        os._exit(0)
    elif mode == "stderr_over":
        sys.stderr.write("e" * (262144 + 1))
        sys.stderr.flush()
    elif mode == "stdout_over":
        sys.stdout.write("o" * (262144 + 1))
        sys.stdout.flush()
    elif mode == "warning":
        sys.stderr.write("prefix: Sandbox could not be applied, continuing without sandbox: suffix\n")
        sys.stderr.flush()
    elif mode == "secret":
        sys.stderr.write("PRIVATE_FAKE_SECRET_DO_NOT_RETURN\n")
        sys.stderr.flush()

    if mode == "malformed":
        sys.stdout.write("not a terminal report\n")
    else:
        sys.stdout.write(
            "STATUS: DONE\n"
            "FILES_CHANGED: fake.txt\n"
            "TESTS_RUN: fake-check\n"
            "RESULT: fake child completed\n"
            "CONCERNS:\n"
        )
    sys.stdout.flush()
    return int(os.environ.get("FAKE_GROK_EXIT", "1" if mode == "exit" else "0"))


if __name__ == "__main__":
    raise SystemExit(main())
