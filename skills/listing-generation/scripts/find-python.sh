#!/bin/sh
# Probe installed interpreters only; stdout is the selected absolute path.
probe() {
    "$1" -I -B -X utf8 -c 'import sys; sys.exit(1) if sys.version_info < (3, 8) else print(sys.executable)' 2>/dev/null
}
for candidate in python3 python /opt/homebrew/bin/python3 /usr/local/bin/python3 \
    "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"; do
    if command -v "$candidate" >/dev/null 2>&1 && probe "$candidate"; then
        exit 0
    fi
done
if command -v uv >/dev/null 2>&1 && candidate=$(uv python find --offline --no-python-downloads '>=3.8' 2>/dev/null); then
    probe "$candidate" && exit 0
fi
echo 'No working Python 3 found. Check the client runtime or install Python.' >&2
exit 1
