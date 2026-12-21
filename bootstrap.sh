#!/bin/sh
set -eu
find_python() {
    for exe in python3 python \
        "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"; do
        if "$exe" -I -B -X utf8 -c 'import sys; sys.exit(1) if sys.version_info < (3,10) else print(sys.executable)' 2>/dev/null; then
            return 0
        fi
    done
    if command -v brew >/dev/null && prefix=$(brew --prefix python@3.12); then
        "$prefix/bin/python3.12" -I -B -c 'import sys; print(sys.executable)' 2>/dev/null && return 0
    fi
    return 1
}
install=no
if [ "${1:-}" = --install-python ]; then
    install=yes
    shift
fi
if ! exe=$(find_python); then
    if [ "$(uname -s)" = Linux ]; then
        echo 'Python 3.10+ unavailable. Install python3 (3.10 or newer) with your Linux distribution package manager and retry.' >&2
        exit 1
    fi
    if [ "$install" != yes ]; then
        echo 'Python 3.10+ unavailable. Run sh bootstrap.sh --install-python to install with Homebrew.' >&2
        exit 1
    fi
    command -v brew >/dev/null || { echo 'Install Python 3.12 from python.org and retry.' >&2; exit 1; }
    brew install python@3.12
    exe="$(brew --prefix python@3.12)/bin/python3.12"
    "$exe" -I -B -c 'import sys; sys.exit(sys.version_info < (3,10))'
fi
if [ "$#" -eq 0 ]; then
    printf '%s\n' "$exe"
    exit 0
fi
exec "$exe" -B -X utf8 "$(dirname "$0")/setup.py" "$@"
