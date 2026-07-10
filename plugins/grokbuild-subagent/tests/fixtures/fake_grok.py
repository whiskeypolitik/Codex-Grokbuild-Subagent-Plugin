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


def _write_json(path: str, payload: object) -> None:
    if not path:
        return
    Path(path).write_text(json.dumps(payload), encoding="utf-8")


def main() -> int:
    if "--version" in sys.argv[1:]:
        print(os.environ.get("FAKE_GROK_VERSION", "grok fake 9.9.9"), flush=True)
        return int(os.environ.get("FAKE_GROK_VERSION_EXIT", "0"))

    _write_json(os.environ.get("FAKE_GROK_ARGV_FILE", ""), sys.argv[1:])
    mode = os.environ.get("FAKE_GROK_MODE", "valid")
    if mode == "timeout" or mode == "cancel":
        child = os.environ.get("FAKE_GROK_CHILD_PID_FILE", "")
        if child:
            sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            Path(child).write_text(str(sleeper.pid), encoding="ascii")
        time.sleep(float(os.environ.get("FAKE_GROK_SLEEP", "2")))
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
