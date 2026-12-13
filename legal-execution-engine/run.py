#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Launcher for the Legal Execution Engine package.

    python run.py                 terminal UI (INPUT -> ALGORITHM -> OUTPUT)
    python run.py e2e             the complete experience, end to end, then the UI (run_end_to_end.py)
    python run.py io REQUEST.json [-o RESPONSE.json]     the input/output algorithm
    python run.py io - < request.json > response.json
    python run.py gate [check|seal] [--quick]            release gate
    python run.py selftest                               engine + algorithm tests
    python run.py demo [--out trace.json]                the eleven-entry demonstration
    python run.py engine <subcommand> ...                the engine's own command line
    python run.py help

Standard library only. No network. No clock inside determinations.
"""
import os
import sys

if sys.version_info < (3, 9):
    sys.stderr.write("Python 3.9 or newer is required; found %s\n" % sys.version.split()[0])
    sys.exit(2)

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def main(argv):
    if argv and argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(__doc__.strip() + "\n")
        return 0
    if not argv or argv[0].startswith("-"):
        from lee_tui import main as tui_main
        return tui_main(argv)                 # UI options such as --plain --commands pass through
    if argv[0] in ("tui", "ui"):
        from lee_tui import main as tui_main
        return tui_main(argv[1:])
    cmd, rest = argv[0], argv[1:]
    if cmd in ("e2e", "end-to-end", "experience"):
        from run_end_to_end import main as e2e_main
        return e2e_main(rest)
    if cmd == "io":
        from lee_io import main as io_main
        return io_main(rest)
    if cmd == "gate":
        from lee_gate import main as gate_main
        return gate_main(rest or ["check"])
    if cmd == "engine":
        from legal_execution_engine import main as engine_main
        return engine_main(rest)
    if cmd == "demo":
        from legal_execution_engine import main as engine_main
        return engine_main(["demo"] + rest)
    if cmd == "selftest":
        from legal_execution_engine import run_selftest
        from lee_io import run_selftest as io_selftest
        ok = run_selftest(1)
        ok = io_selftest(1) and ok
        sys.stdout.write("ALL TESTS PASSED\n" if ok else "TESTS FAILED\n")
        return 0 if ok else 1
    sys.stderr.write("unknown command %r\n\n%s\n" % (cmd, __doc__.strip()))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
