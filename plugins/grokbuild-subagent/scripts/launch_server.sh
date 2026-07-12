#!/bin/sh
set -eu
version_check='import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'
is_compatible() {
    candidate=$1
    [ -x "$candidate" ] || return 1
    "$candidate" -c "$version_check" >/dev/null 2>&1
}
python=
if [ "${GROKBUILD_PYTHON+x}" = x ]; then
    case "$GROKBUILD_PYTHON" in
        /*) is_compatible "$GROKBUILD_PYTHON" && python=$GROKBUILD_PYTHON ;;
    esac
fi
if [ -z "$python" ]; then
    for candidate in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        if is_compatible "$candidate"; then
            python=$candidate
            break
        fi
    done
fi
if [ -z "$python" ]; then
    candidate=$(command -v python3 2>/dev/null || true)
    if [ -n "$candidate" ] && is_compatible "$candidate"; then
        python=$candidate
    fi
fi
if [ -z "$python" ]; then
    printf '%s\n' 'grokbuild-subagent: no executable Python 3.10+ found; set GROKBUILD_PYTHON to an absolute interpreter' >&2
    exit 1
fi
exec "$python" -m bridge.server
