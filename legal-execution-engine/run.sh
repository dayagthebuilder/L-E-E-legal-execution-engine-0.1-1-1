#!/bin/sh
# Launch the Legal Execution Engine (terminal UI by default, or a subcommand:
# e2e, io, gate, selftest, demo, engine, help) with the system Python 3.
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  exec python3 run.py "$@"
else
  exec python run.py "$@"
fi
