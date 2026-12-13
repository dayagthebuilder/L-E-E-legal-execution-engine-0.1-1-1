#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Release gate for the Legal Execution Engine package.

The gate decides whether the software in this directory is COMPLETE and READY:

  1. python_version     Python 3.9 or newer
  2. completeness       every required file is present
  3. integrity          every file matches its sealed SHA-256 in MANIFEST.json; no unsealed files
  4. versions           VERSION, engine, UI, algorithm and manifest versions agree
  5. stdlib_only        the code imports nothing outside the standard library
  6. offline_guard      all computations below run with the network blocked
  7. clock_guard        all computations below run with the system clock blocked
  8. determinism        demo trace, fixture receipts and example responses reproduce the sealed golden digests, twice
  9. engine_selftest    the engine's unit, invariant and fuzz tests pass
 10. io_selftest        the input/output algorithm's tests pass
 11. tui_smoke          the terminal UI runs a scripted session end to end (including the intake wizard)
 12. js_verifier        optional: if Node.js is installed, the independent JavaScript verifier agrees with the engine

    python lee_gate.py check            # full gate, writes GATE_REPORT.json, exit 0 only when READY
    python lee_gate.py check --quick    # completeness + integrity + versions only
    python lee_gate.py seal             # regenerate golden outputs and MANIFEST.json (the release act)
    python lee_gate.py manifest         # print the manifest that would be sealed
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

PACKAGE_NAME = "legal-execution-engine"
PYTHON_MIN = (3, 9)
GENERATED = {"MANIFEST.json", "GATE_REPORT.json"}
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode"}
USER_DATA_DIRS = ("receipts", "work")   # only their README.txt is sealed
SKIP_SUFFIXES = (".pyc", ".pyo", ".tmp", ".log")
LOCAL_MODULES = {"legal_execution_engine", "lee_tui", "lee_io", "lee_gate", "run", "run_end_to_end"}
# Fallback list for Python 3.9, which lacks sys.stdlib_module_names.
_STDLIB_FALLBACK = {"argparse", "ast", "contextlib", "copy", "ctypes", "datetime", "hashlib", "io", "json", "msvcrt", "os",
                    "platform", "random", "re", "select", "shutil", "socket", "subprocess", "sys", "tempfile", "termios",
                    "textwrap", "tty", "typing", "unittest", "urllib", "zipfile", "time", "collections", "functools", "itertools"}


def _challenge_names() -> List[str]:
    return ["establish_safeguard", "unhandled_precedent", "precedent_repair", "revoke_safeguard_regulation",
            "wrong_jurisdiction", "fabricated_authority", "constitutional_override", "unrelated_mutation_control"]


def _example_names() -> List[str]:
    return ["determination", "determination_inline", "instrument", "instrument_other_jurisdiction", "challenge", "replay", "mutation", "malformed"]


def required_files() -> List[str]:
    files = ["README.md", "VERSION", "CHANGELOG.md", "MANIFEST.json", "run.py", "run.sh", "run.bat",
             "legal_execution_engine.py", "lee_tui.py", "lee_io.py", "lee_gate.py", "run_end_to_end.py",
             "fixtures/registry.json", "fixtures/matter.json", "fixtures/instrument.json", "fixtures/context.json",
             "golden/GOLDEN.json", "golden/demo_trace.json", "tools/verify_receipt.js", "receipts/README.txt", "work/README.txt"]
    files += [f"fixtures/challenge-{n}.json" for n in _challenge_names()]
    files += [f"examples/{n}.json" for n in _example_names()]
    return files


# ---------------------------------------------------------------------------
# Files and hashes
# ---------------------------------------------------------------------------
def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def list_package_files(pkg: str) -> List[str]:
    out: List[str] = []
    for root, dirs, files in os.walk(pkg):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel_root = os.path.relpath(root, pkg)
        for f in sorted(files):
            rel = f if rel_root == "." else os.path.join(rel_root, f).replace(os.sep, "/")
            if rel in GENERATED or f.endswith(SKIP_SUFFIXES) or f.startswith("."):
                continue
            if any(rel.startswith(d + "/") for d in USER_DATA_DIRS) and not rel.endswith("/README.txt"):
                continue
            out.append(rel)
    return sorted(out)


def build_manifest(pkg: str) -> Dict[str, Any]:
    import legal_execution_engine as lee
    import lee_tui
    import lee_io
    import run_end_to_end
    files = {}
    for rel in list_package_files(pkg):
        p = os.path.join(pkg, rel)
        files[rel] = {"sha256": file_sha256(p), "bytes": os.path.getsize(p)}
    version = _read_text(os.path.join(pkg, "VERSION")).strip()
    body = {"package": PACKAGE_NAME, "version": version, "engine_version": lee.ENGINE_VERSION, "ui_version": lee_tui.TUI_VERSION,
            "algorithm": lee_io.ALGORITHM_VERSION, "runner_version": run_end_to_end.RUNNER_VERSION,
            "python_min": ".".join(map(str, PYTHON_MIN)),
            "required_files": required_files(), "files": files}
    body["manifest_digest"] = lee.digest(body)
    return body


def _read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="ascii") as fh:
        fh.write(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n")
    os.replace(tmp, path)


def quick_integrity(pkg: str) -> Dict[str, Any]:
    """Fast manifest check used at UI start-up."""
    problems: List[str] = []
    mpath = os.path.join(pkg, "MANIFEST.json")
    if not os.path.exists(mpath):
        return {"ok": False, "checked": 0, "problems": ["MANIFEST.json missing: package not sealed"]}
    try:
        manifest = json.loads(_read_text(mpath))
    except ValueError as exc:
        return {"ok": False, "checked": 0, "problems": [f"MANIFEST.json unreadable: {exc}"]}
    files = manifest.get("files", {})
    for rel, meta in sorted(files.items()):
        p = os.path.join(pkg, rel)
        if not os.path.exists(p):
            problems.append(f"missing {rel}")
        elif file_sha256(p) != meta.get("sha256"):
            problems.append(f"modified {rel}")
    for rel in list_package_files(pkg):
        if rel not in files:
            problems.append(f"unsealed file {rel}")
    for rel in manifest.get("required_files", []):
        if rel not in files and rel != "MANIFEST.json":
            problems.append(f"required file not sealed: {rel}")
    return {"ok": not problems, "checked": len(files), "problems": problems}


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------
class _NetworkBlocked(RuntimeError):
    pass


class _BlockedSocket:
    def __init__(self, *_a: Any, **_k: Any) -> None:
        raise _NetworkBlocked("network access attempted during the gate")


def _blocked(*_a: Any, **_k: Any) -> Any:
    raise _NetworkBlocked("network access attempted during the gate")


class _OfflineGuard:
    def __enter__(self) -> "_OfflineGuard":
        self.saved = (socket.socket, socket.create_connection, socket.getaddrinfo, urllib.request.urlopen)
        socket.socket = _BlockedSocket          # type: ignore[misc,assignment]
        socket.create_connection = _blocked     # type: ignore[assignment]
        socket.getaddrinfo = _blocked           # type: ignore[assignment]
        urllib.request.urlopen = _blocked       # type: ignore[assignment]
        return self

    def __exit__(self, *exc: Any) -> None:
        socket.socket, socket.create_connection, socket.getaddrinfo, urllib.request.urlopen = self.saved  # type: ignore[misc,assignment]


class _ClockBlocked(RuntimeError):
    pass


class _ClockGuard:
    """Replaces the engine's datetime module reference with a proxy whose
    now()/utcnow()/today() raise, so any clock read inside a determination is
    detected.  Parsing and arithmetic keep working."""

    def __enter__(self) -> "_ClockGuard":
        import datetime as real
        import legal_execution_engine as lee

        class GuardedDatetime(real.datetime):
            @classmethod
            def now(cls, tz: Any = None) -> Any:
                raise _ClockBlocked("datetime.now() called inside the determination path")

            @classmethod
            def utcnow(cls) -> Any:
                raise _ClockBlocked("datetime.utcnow() called inside the determination path")

            @classmethod
            def today(cls) -> Any:
                raise _ClockBlocked("datetime.today() called inside the determination path")

        class GuardedDate(real.date):
            @classmethod
            def today(cls) -> Any:
                raise _ClockBlocked("date.today() called inside the determination path")

        class Proxy:
            datetime = GuardedDatetime
            date = GuardedDate
            timezone = real.timezone
            timedelta = real.timedelta

        self.lee = lee
        self.saved = lee._dt
        lee._dt = Proxy()  # type: ignore[assignment]
        return self

    def __exit__(self, *exc: Any) -> None:
        self.lee._dt = self.saved


# ---------------------------------------------------------------------------
# Golden outputs
# ---------------------------------------------------------------------------
def compute_golden(pkg: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """-> (GOLDEN.json content, demo trace)"""
    import legal_execution_engine as lee
    import lee_io
    trace = lee.build_demo_trace()
    fx = os.path.join(pkg, "fixtures")
    reg = json.loads(_read_text(os.path.join(fx, "registry.json")))
    matter = json.loads(_read_text(os.path.join(fx, "matter.json")))
    inst = json.loads(_read_text(os.path.join(fx, "instrument.json")))
    ctx = json.loads(_read_text(os.path.join(fx, "context.json")))
    det = lee.determine(matter, reg, ctx)
    v_zz = lee.validate_instrument_fully(inst, reg, ctx)
    v_zy = lee.validate_instrument_fully(inst, reg, ctx, jurisdiction="ZY-DEMO")
    ex_dir = os.path.join(pkg, "examples")
    examples = {}
    for name in _example_names():
        req = json.loads(_read_text(os.path.join(ex_dir, name + ".json")))
        examples[name] = lee_io.run_request(req, ex_dir)["response_digest"]
    step_digests = {}
    for s in trace["steps"]:
        for k, v in s.items():
            if isinstance(v, dict) and "receipt_digest" in v:
                step_digests[f"{s['step_id']}.{k}"] = v["receipt_digest"]
    golden = {"engine_version": lee.ENGINE_VERSION, "model_version": lee.MODEL_VERSION,
              "demo_trace_digest": lee.digest(trace), "demo_receipt_digests": step_digests,
              "fixture_determination": {"verdict": det["verdict"], "receipt_digest": det["receipt_digest"]},
              "fixture_instrument_ZZ": {"final_status": v_zz["final_status"], "execution_status": v_zz["execution_status"], "receipt_digest": v_zz["receipt_digest"]},
              "fixture_instrument_ZY": {"final_status": v_zy["final_status"], "execution_status": v_zy["execution_status"], "receipt_digest": v_zy["receipt_digest"]},
              "example_response_digests": examples}
    return golden, trace


def seal(pkg: str, quiet: bool = False) -> Dict[str, Any]:
    """The release act: regenerate golden outputs, then the manifest."""
    golden, trace = compute_golden(pkg)
    _write_json(os.path.join(pkg, "golden", "GOLDEN.json"), golden)
    _write_json(os.path.join(pkg, "golden", "demo_trace.json"), trace)
    manifest = build_manifest(pkg)
    _write_json(os.path.join(pkg, "MANIFEST.json"), manifest)
    if not quiet:
        sys.stdout.write(f"sealed {len(manifest['files'])} files; manifest_digest {manifest['manifest_digest']}\n")
    return manifest


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
def _stdlib_names() -> set:
    names = set(getattr(sys, "stdlib_module_names", ())) or set(_STDLIB_FALLBACK)
    return names | set(sys.builtin_module_names) | _STDLIB_FALLBACK


def _imports_of(path: str) -> List[str]:
    tree = ast.parse(_read_text(path), filename=path)
    mods: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods += [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.append(node.module.split(".")[0])
    return sorted(set(mods))


def _tui_smoke_commands(pkg: str) -> str:
    """Builds a scripted session that exercises every screen plus the wizard,
    with menu numbers derived from the registry so the script stays valid."""
    import legal_execution_engine as lee
    reg = json.loads(_read_text(os.path.join(pkg, "fixtures", "registry.json")))
    jur = sorted(reg["jurisdictions"])
    jz = str(jur.index("ZZ-DEMO") + 1)
    ev = sorted(reg["evidence"])
    ev_reg = str(ev.index("EV-REGISTER-EXTRACT") + 1)
    zz_auth = sorted(a for a, r in reg["authorities"].items() if r["jurisdiction"] == "ZZ-DEMO")
    s44 = str(zz_auth.index("ZZ-DPA-2021-s44") + 1)
    proh = str(list(lee.RULE_TYPES).index("PROHIBITORY") + 1)
    eq = str(list(lee.OPERATORS).index("EQ") + 1)
    seq = ["d", "s", "h", "m", "h", "r", "h", "c", "1", "a", "v", "h", "c", "4", "h", "u", "h", "y", "h",
           "i", "v", "p", "v", "w", "v", "z", "s", "h", "e", "t", "h", "p", "n", "n", "n", "h",
           "o", "examples/determination.json", "h",
           "n", "Acme Analytics Ltd", "exported 120000 customer records to Region-X", "was the transfer lawful", jz, "2026-02-14", "M-WIZ",
           "y", "actor is a registered controller", "s", "controller", "O", ev_reg, "n",
           "y", proh, s44, "s.44 prohibition", "y", "actor is a controller", "1", eq, "\"controller\"", "n", "n", "n",
           "y", "h", "x", "k", "2026-03-02T00:00:00Z", "d", "h", "?", "h", "q"]
    return "\n".join(seq)


def check(pkg: str, full: bool = True, quiet: bool = False) -> Dict[str, Any]:
    checks: List[Dict[str, str]] = []

    def add(name: str, ok: Optional[bool], detail: str) -> None:
        checks.append({"name": name, "result": "PASS" if ok else ("SKIP" if ok is None else "FAIL"), "detail": detail})
        if not quiet:
            sys.stdout.write(f"  [{checks[-1]['result']:<4}] {name}: {detail}\n")
            sys.stdout.flush()

    # 1 python
    add("python_version", sys.version_info >= PYTHON_MIN, f"{platform.python_version()} ({sys.executable}); minimum {'.'.join(map(str, PYTHON_MIN))}")
    # 2 completeness
    missing = [f for f in required_files() if not os.path.exists(os.path.join(pkg, f))]
    add("completeness", not missing, f"{len(required_files())} required files" + (f"; missing: {', '.join(missing)}" if missing else ", all present"))
    # 3 integrity
    integ = quick_integrity(pkg)
    add("integrity", integ["ok"], f"{integ['checked']} sealed files verified" if integ["ok"] else "; ".join(integ["problems"][:6]))
    # 4 versions
    try:
        import legal_execution_engine as lee
        import lee_tui
        import lee_io
        import run_end_to_end
        manifest = json.loads(_read_text(os.path.join(pkg, "MANIFEST.json"))) if os.path.exists(os.path.join(pkg, "MANIFEST.json")) else {}
        version = _read_text(os.path.join(pkg, "VERSION")).strip() if os.path.exists(os.path.join(pkg, "VERSION")) else ""
        ok = (manifest.get("version") == version and manifest.get("engine_version") == lee.ENGINE_VERSION
              and manifest.get("ui_version") == lee_tui.TUI_VERSION and manifest.get("algorithm") == lee_io.ALGORITHM_VERSION
              and manifest.get("runner_version") == run_end_to_end.RUNNER_VERSION)
        add("versions", ok, f"package {version}; engine {lee.ENGINE_VERSION}; ui {lee_tui.TUI_VERSION}; algorithm {lee_io.ALGORITHM_VERSION}; runner {run_end_to_end.RUNNER_VERSION}; manifest agrees: {ok}")
    except Exception as exc:  # noqa: BLE001 - the gate must report, not crash
        add("versions", False, f"could not import the engine: {exc}")
        lee = None  # type: ignore[assignment]
    # 5 stdlib only
    try:
        allowed = _stdlib_names() | LOCAL_MODULES
        bad: List[str] = []
        for py in ("legal_execution_engine.py", "lee_tui.py", "lee_io.py", "lee_gate.py", "run.py", "run_end_to_end.py"):
            for m in _imports_of(os.path.join(pkg, py)):
                if m not in allowed:
                    bad.append(f"{py}:{m}")
        add("stdlib_only", not bad, "no third-party imports" if not bad else "non-stdlib imports: " + ", ".join(bad))
    except Exception as exc:  # noqa: BLE001
        add("stdlib_only", False, str(exc))

    if not full or lee is None:
        return _finish(pkg, checks, quiet, quick=True)

    golden_path = os.path.join(pkg, "golden", "GOLDEN.json")
    golden = json.loads(_read_text(golden_path)) if os.path.exists(golden_path) else {}
    net_attempt = False
    with _OfflineGuard():
        # 7 clock guard + 8 determinism (under both guards)
        try:
            with _ClockGuard():
                g1, t1 = compute_golden(pkg)
                g2, t2 = compute_golden(pkg)
            same_twice = lee.digest(g1) == lee.digest(g2) and lee.digest(t1) == lee.digest(t2)
            diffs = [k for k in ("demo_trace_digest", "demo_receipt_digests", "fixture_determination", "fixture_instrument_ZZ",
                                 "fixture_instrument_ZY", "example_response_digests", "engine_version") if golden.get(k) != g1.get(k)]
            add("clock_guard", True, "system clock blocked during every determination; no clock read attempted")
            add("determinism", same_twice and not diffs,
                ("identical on two runs; " + ("matches sealed golden outputs" if not diffs else "differs from golden in: " + ", ".join(diffs)))
                if same_twice else "two consecutive runs differ")
        except _ClockBlocked as exc:
            add("clock_guard", False, str(exc))
            add("determinism", False, "not evaluated: clock read detected")
        except _NetworkBlocked as exc:
            net_attempt = True
            add("clock_guard", False, "not evaluated: " + str(exc))
            add("determinism", False, "not evaluated: network attempt detected")
        except Exception as exc:  # noqa: BLE001
            add("clock_guard", False, f"error: {exc}")
            add("determinism", False, f"error: {exc}")
        # 9 engine self-test
        buf = io.StringIO()
        try:
            with redirect_stdout(buf), redirect_stderr(buf):
                ok = lee.run_selftest(verbosity=0)
            tail = buf.getvalue().strip().splitlines()[-1] if buf.getvalue().strip() else ""
            add("engine_selftest", ok, tail or ("passed" if ok else "failed"))
        except _NetworkBlocked as exc:
            net_attempt = True
            add("engine_selftest", False, str(exc))
        except Exception as exc:  # noqa: BLE001
            add("engine_selftest", False, f"error: {exc}")
        # 10 io self-test
        buf = io.StringIO()
        try:
            with redirect_stdout(buf), redirect_stderr(buf):
                ok = lee_io.run_selftest(verbosity=0)
            tail = buf.getvalue().strip().splitlines()[-1] if buf.getvalue().strip() else ""
            add("io_selftest", ok, tail or ("passed" if ok else "failed"))
        except _NetworkBlocked as exc:
            net_attempt = True
            add("io_selftest", False, str(exc))
        except Exception as exc:  # noqa: BLE001
            add("io_selftest", False, f"error: {exc}")
    # 6 offline guard summary
    add("offline_guard", not net_attempt, "network blocked during determinism, clock and self-test checks; no network use attempted" if not net_attempt else "network access was attempted")
    # 11 TUI smoke (subprocess; the UI blocks the network itself)
    try:
        with tempfile.TemporaryDirectory() as td:
            # the session runs on an isolated copy so that it leaves no user data in the package
            copy_dir = os.path.join(td, "pkg")
            shutil.copytree(pkg, copy_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "GATE_REPORT.json"))
            for d in USER_DATA_DIRS:
                for f in os.listdir(os.path.join(copy_dir, d)):
                    if f != "README.txt":
                        os.remove(os.path.join(copy_dir, d, f))
            script = os.path.join(td, "session.txt")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(_tui_smoke_commands(pkg) + "\n")
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", NO_COLOR="1")
            p = subprocess.run([sys.executable, os.path.join(copy_dir, "lee_tui.py"), "--package", copy_dir, "--plain", "--script", script],
                               capture_output=True, text=True, env=env, timeout=600, cwd=td)
            out = p.stdout
            expected = ["determined: UNKNOWN", "CH-FACT-01: UNKNOWN -> LEGAL", "adopted the state after CH-FACT-01; current verdict LEGAL",
                        "CH-FAB-01: LEGAL -> LEGAL", "mutation test PASS", "replay identical: True; shuffled inputs identical: True",
                        "instrument LEGAL_CONFLICT_FOUND / execution UNKNOWN under ZZ-DEMO", "instrument LEGALLY_VALIDATED / execution LEGALLY_EXECUTED under ZZ-DEMO",
                        "instrument LEGAL_CONFLICT_FOUND / execution LEGALLY_EXECUTED under ZY-DEMO", "tampered receipt rejected",
                        "Demonstration register", "REQ-DET-001: UNKNOWN", "input saved as work/request-M-WIZ.json", "REQ-M-WIZ: ILLEGAL",
                        "exported current state", "committed_at set to 2026-03-02T00:00:00Z", "Help"]
            lacking = [e for e in expected if e not in out]
            ok = p.returncode == 0 and not lacking and "Traceback" not in p.stderr
            add("tui_smoke", ok, f"scripted session of {len(_tui_smoke_commands(pkg).splitlines())} inputs exit {p.returncode}" +
                ("; all screens reached" if ok else f"; missing: {lacking[:3]} stderr: {p.stderr.strip()[-300:]}"))
    except Exception as exc:  # noqa: BLE001
        add("tui_smoke", False, f"error: {exc}")
    # 12 end-to-end runner on an isolated copy (it skips the gate stage: no recursion)
    try:
        with tempfile.TemporaryDirectory() as td:
            copy_dir = os.path.join(td, "pkg")
            shutil.copytree(pkg, copy_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "GATE_REPORT.json"))
            for d in USER_DATA_DIRS:
                for f in os.listdir(os.path.join(copy_dir, d)):
                    if f != "README.txt":
                        os.remove(os.path.join(copy_dir, d, f))
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", NO_COLOR="1")
            p = subprocess.run([sys.executable, os.path.join(copy_dir, "run_end_to_end.py"), "--package", copy_dir, "--skip-gate", "--no-tui", "--quiet"],
                               capture_output=True, text=True, env=env, timeout=900, cwd=td)
            rep_path = os.path.join(copy_dir, "work", "end_to_end_report.json")
            rep = json.loads(_read_text(rep_path)) if os.path.exists(rep_path) else {}
            stages = rep.get("stages", [])
            failed = [s["name"] for s in stages if s["result"] == "FAIL"]
            ok = p.returncode == 0 and rep.get("status") == "COMPLETE" and not failed and len(stages) >= 15
            add("end_to_end", ok, f"{len(stages)} stages, status {rep.get('status')}" + (f"; failed: {', '.join(failed)}" if failed else "") +
                ("" if p.returncode == 0 else f"; exit {p.returncode}: {p.stderr.strip()[-200:]}"))
    except Exception as exc:  # noqa: BLE001
        add("end_to_end", False, f"error: {exc}")
    # 13 optional JS verifier
    node = shutil.which("node")
    if node:
        try:
            trace = json.loads(_read_text(os.path.join(pkg, "golden", "demo_trace.json")))
            rc = [s for s in trace["steps"] if s["step_id"] == "S2"][0]["receipt"]
            with tempfile.TemporaryDirectory() as td:
                rp = os.path.join(td, "r.json")
                with open(rp, "w", encoding="ascii") as fh:
                    json.dump(rc, fh)
                p = subprocess.run([node, os.path.join(pkg, "tools", "verify_receipt.js"), rp], capture_output=True, text=True, timeout=120)
            add("js_verifier", p.returncode == 0 and "VALID" in p.stdout, p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-200:])
        except Exception as exc:  # noqa: BLE001
            add("js_verifier", False, f"error: {exc}")
    else:
        add("js_verifier", None, "Node.js not installed; independent JavaScript verification skipped (optional)")
    return _finish(pkg, checks, quiet, quick=False)


def _finish(pkg: str, checks: List[Dict[str, str]], quiet: bool, quick: bool) -> Dict[str, Any]:
    failed = [c["name"] for c in checks if c["result"] == "FAIL"]
    status = "READY" if not failed else "NOT_READY"
    if quick and not failed:
        status = "READY_QUICK"
    version = _read_text(os.path.join(pkg, "VERSION")).strip() if os.path.exists(os.path.join(pkg, "VERSION")) else "?"
    try:
        import legal_execution_engine as lee
        ev = lee.ENGINE_VERSION
    except Exception:  # noqa: BLE001
        ev = "?"
    summary = (f"{len(checks) - len(failed)}/{len(checks)} checks passed" + (f"; failed: {', '.join(failed)}" if failed else "")
               + ("; quick mode (no tests or determinism)" if quick else ""))
    report = {"gate": "legal-execution-engine release gate", "status": status, "summary": summary, "package": PACKAGE_NAME,
              "version": version, "engine_version": ev, "python": platform.python_version(), "platform": platform.platform(),
              "checks": checks, "report_path": os.path.join(pkg, "GATE_REPORT.json")}
    try:
        _write_json(report["report_path"], report)
    except OSError:
        report["report_path"] = "(not written: directory not writable)"
    if not quiet:
        sys.stdout.write(f"\nGATE {status}: {summary}\n")
    return report


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="lee_gate", description="release gate: is this package complete, intact, offline, deterministic and tested?")
    p.add_argument("command", nargs="?", default="check", choices=["check", "seal", "manifest"])
    p.add_argument("--package", default=HERE)
    p.add_argument("--quick", action="store_true", help="completeness, integrity and versions only")
    args = p.parse_args(argv)
    pkg = os.path.abspath(args.package)
    if args.command == "seal":
        seal(pkg)
        return 0
    if args.command == "manifest":
        sys.stdout.write(json.dumps(build_manifest(pkg), indent=2, sort_keys=True) + "\n")
        return 0
    report = check(pkg, full=not args.quick)
    return 0 if report["status"].startswith("READY") else 1


if __name__ == "__main__":
    sys.exit(main())
