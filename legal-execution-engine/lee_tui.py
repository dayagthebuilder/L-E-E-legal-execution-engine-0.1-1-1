#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Terminal UI for the Reality-Grounded Legal Execution Engine.

Standard library only. Runs offline by contract (network access is blocked at
start-up) and deterministically: nothing in a receipt comes from the wall clock;
the commit time is an explicit, visible input taken from fixtures/context.json
and changed only on request.

    python run.py                     interactive terminal UI
    python lee_tui.py --plain --commands "d,m,q"
                                      scripted, non-interactive run (used by the gate)

The UI is a front end to the input/output algorithm in lee_io.py:
INPUT (request document) -> ALGORITHM (ground, verify, decompose, decide,
observe, receipt) -> OUTPUT (response document).  The dashboard shows the
three in that order; n builds a new input with the intake wizard, d runs the
loaded input, o runs a request file.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import textwrap
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import legal_execution_engine as lee  # noqa: E402
import lee_gate  # noqa: E402
import lee_io  # noqa: E402

TUI_VERSION = "1.1.0"


# ---------------------------------------------------------------------------
# Offline by contract: the UI never needs the network, so it refuses it.
# ---------------------------------------------------------------------------
def _blocked(*_a: Any, **_k: Any) -> Any:
    raise RuntimeError("network access is disabled in the Legal Execution Engine terminal UI")


class _BlockedSocket:
    def __init__(self, *_a: Any, **_k: Any) -> None:
        _blocked()


def enforce_offline() -> None:
    socket.socket = _BlockedSocket          # type: ignore[misc,assignment]
    socket.create_connection = _blocked     # type: ignore[assignment]
    socket.getaddrinfo = _blocked           # type: ignore[assignment]
    urllib.request.urlopen = _blocked       # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Terminal primitives
# ---------------------------------------------------------------------------
def _enable_windows_vt() -> bool:
    if os.name != "nt":
        return True
    try:
        import ctypes  # stdlib
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)) == 0:
            return False
        return kernel32.SetConsoleMode(handle, mode.value | 0x0004) != 0
    except Exception:  # pragma: no cover - platform specific
        return False


class Term:
    COLORS = {"bold": "1", "dim": "2", "inverse": "7", "red": "31", "green": "32", "yellow": "33",
              "blue": "34", "magenta": "35", "cyan": "36", "white": "37"}

    def __init__(self, plain: bool, color: bool, unicode_ok: bool) -> None:
        self.plain = plain
        self.color = color and not plain
        self.unicode_ok = unicode_ok

    def style(self, text: str, *names: str) -> str:
        if not self.color or not names:
            return text
        codes = ";".join(self.COLORS[n] for n in names if n in self.COLORS)
        return f"\x1b[{codes}m{text}\x1b[0m"

    def size(self) -> Tuple[int, int]:
        c = shutil.get_terminal_size((100, 32))
        return max(60, c.columns), max(16, c.lines)

    def clear(self) -> str:
        return "" if self.plain else "\x1b[2J\x1b[H"

    def glyph(self, name: str) -> str:
        table = {"ok": ("✓", "+"), "no": ("✕", "x"), "unk": ("?", "?"), "h": ("─", "-"),
                 "v": ("│", "|"), "bullet": ("•", "*"), "ellipsis": ("…", "...")}
        u, a = table[name]
        return u if self.unicode_ok else a

    def verdict(self, v: str) -> str:
        v = str(v)
        g = {"LEGAL": ("ok", "green"), "ILLEGAL": ("no", "red"), "UNKNOWN": ("unk", "yellow"),
             "LEGALLY_VALIDATED": ("ok", "green"), "LEGAL_CONFLICT_FOUND": ("no", "red"),
             "LEGALLY_EXECUTED": ("ok", "green"), "NOT_EXECUTED": ("no", "red"),
             "PASS": ("ok", "green"), "FAIL": ("no", "red"), "READY": ("ok", "green"), "NOT_READY": ("no", "red"),
             "VALIDATED": ("ok", "green"), "INVALID": ("no", "red"), "SATISFIED": ("ok", "green"),
             "NOT_SATISFIED": ("no", "red"), "VERIFIED": ("ok", "green")}
        if v in g:
            glyph, color = g[v]
            return self.style(f"[{self.glyph(glyph)} {v}]", "bold", color)
        return self.style(f"[{v}]", "bold", "yellow") if v == "UNKNOWN" else f"[{v}]"

    def status(self, s: str) -> str:
        return self.verdict(s)


# ---------------------------------------------------------------------------
# Input: single keys on a TTY, lines otherwise or when scripted
# ---------------------------------------------------------------------------
class Input:
    def __init__(self, script: Optional[List[str]], echo: bool) -> None:
        self.script = list(script) if script is not None else None
        self.echo = echo
        self.tty = script is None and sys.stdin.isatty() and sys.stdout.isatty()

    def key(self) -> str:
        if self.script is not None:
            if not self.script:
                return "q"
            k = self.script.pop(0)
            if self.echo:
                sys.stdout.write(f"> {k}\n")
            return k
        if self.tty:
            try:
                return self._getch()
            except Exception:
                self.tty = False
        line = sys.stdin.readline()
        if not line:
            return "q"
        return line.strip() or "enter"

    def text(self, prompt: str) -> str:
        if self.script is not None:
            if not self.script:
                return ""
            v = self.script.pop(0)
            if self.echo:
                sys.stdout.write(f"{prompt}{v}\n")
            return v
        try:
            return input(prompt)
        except EOFError:
            return ""

    @staticmethod
    def _getch() -> str:
        if os.name == "nt":
            import msvcrt  # type: ignore[import-not-found]
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                ch2 = msvcrt.getwch()
                return {"H": "up", "P": "down", "K": "left", "M": "right", "I": "pgup", "Q": "pgdn"}.get(ch2, "")
            return {"\r": "enter", "\n": "enter", "\x1b": "esc"}.get(ch, ch)
        import termios
        import tty
        import select
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            # read the raw descriptor, not sys.stdin: the text wrapper would buffer the
            # rest of an escape sequence where select() cannot see it
            b = os.read(fd, 1)
            if b == b"\x1b":
                seq = b""
                while len(seq) < 8 and select.select([fd], [], [], 0.05)[0]:
                    seq += os.read(fd, 1)
                    if seq[-1:] in (b"A", b"B", b"C", b"D", b"~", b"H", b"F"):
                        break
                return {b"[A": "up", b"[B": "down", b"[C": "right", b"[D": "left", b"[5~": "pgup", b"[6~": "pgdn",
                        b"OA": "up", b"OB": "down", b"OC": "right", b"OD": "left"}.get(seq, "esc")
            if b and b[0] >= 0x80:               # multi-byte UTF-8 character
                need = 1 if b[0] >> 5 == 0b110 else (2 if b[0] >> 4 == 0b1110 else 3)
                while need and select.select([fd], [], [], 0.05)[0]:
                    b += os.read(fd, 1)
                    need -= 1
            ch = b.decode("utf-8", "replace")
            return {"\r": "enter", "\n": "enter", "\x7f": "backspace"}.get(ch, ch)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
def _visible_len(s: str) -> int:
    out, i, n = 0, 0, len(s)
    while i < n:
        if s[i] == "\x1b":
            j = s.find("m", i)
            i = j + 1 if j >= 0 else n
            continue
        out += 1
        i += 1
    return out


def _cut(s: str, width: int, ell: str = "...") -> str:
    if len(s) <= width:
        return s
    if width <= len(ell):
        return s[:width]
    return s[: width - len(ell)] + ell


def table(rows: List[List[str]], headers: List[str], width: int, t: Term, maxw: Optional[List[int]] = None) -> List[str]:
    cols = len(headers)
    widths = [len(h) for h in headers]
    for r in rows:
        for i in range(cols):
            widths[i] = max(widths[i], min(len(str(r[i])), (maxw[i] if maxw else 60)))
    total = sum(widths) + 2 * (cols - 1)
    if total > width:
        # shrink the widest columns first
        excess = total - width
        order = sorted(range(cols), key=lambda i: -widths[i])
        for i in order:
            if excess <= 0:
                break
            take = min(excess, max(0, widths[i] - 8))
            widths[i] -= take
            excess -= take
    def fmt(cells: List[str], head: bool = False) -> str:
        parts = []
        for i in range(cols):
            c = _cut(str(cells[i]), widths[i], t.glyph("ellipsis"))
            parts.append(c.ljust(widths[i]))
        line = "  ".join(parts).rstrip()
        return t.style(line, "dim") if head else line
    out = [fmt(headers, True), t.style(t.glyph("h") * min(width, sum(widths) + 2 * (cols - 1)), "dim")]
    out += [fmt(r) for r in rows]
    return out


def wrap(text: str, width: int, indent: str = "") -> List[str]:
    return textwrap.wrap(text, width=width, initial_indent=indent, subsequent_indent=indent) or [indent.rstrip()]


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------
class App:
    def __init__(self, pkg_dir: str, term: Term, inp: Input, state_dir: Optional[str] = None) -> None:
        self.pkg = pkg_dir
        self.t = term
        self.inp = inp
        self.state_dir = state_dir or os.path.join(pkg_dir, "receipts")
        self.screen = "home"
        self.offset = 0
        self.quit = False
        self.messages: List[str] = []
        self.log: List[str] = []
        self.registry: Dict[str, Any] = {}
        self.matter: Dict[str, Any] = {}
        self.instrument: Dict[str, Any] = {}
        self.context: Dict[str, Any] = {}
        self.names = {"registry": "", "matter": "", "instrument": "", "context": ""}
        self.challenges: Dict[str, Dict[str, Any]] = {}
        self.last_receipt: Optional[Dict[str, Any]] = None
        self.last_instrument_receipt: Optional[Dict[str, Any]] = None
        self.last_challenge: Optional[Dict[str, Any]] = None
        self.last_mutation: Optional[Dict[str, Any]] = None
        self.last_replay: Optional[Dict[str, Any]] = None
        self.last_response: Optional[Dict[str, Any]] = None
        self.trace: Optional[Dict[str, Any]] = None
        self.trace_pos = 0
        self.gate_report: Optional[Dict[str, Any]] = None
        self.integrity: Optional[Dict[str, Any]] = None
        self.store = lee.ReceiptStore()
        self.store_path = os.path.join(self.state_dir, "receipts.jsonl")
        self.load_fixtures()
        self.load_store()
        self.integrity = lee_gate.quick_integrity(self.pkg)

    # ----- state ---------------------------------------------------------
    def say(self, msg: str) -> None:
        self.messages.append(msg)
        self.log.append(msg)

    def load_fixtures(self) -> None:
        fx = os.path.join(self.pkg, "fixtures")
        try:
            self.registry = self._read(os.path.join(fx, "registry.json"))
            self.matter = self._read(os.path.join(fx, "matter.json"))
            self.instrument = self._read(os.path.join(fx, "instrument.json"))
            self.context = self._read(os.path.join(fx, "context.json"))
            lee.validate_registry(self.registry)
            lee.validate_matter(self.matter)
            lee.validate_instrument(self.instrument)
            lee.validate_context(self.context)
            self.names = {"registry": "fixtures/registry.json", "matter": "fixtures/matter.json",
                          "instrument": "fixtures/instrument.json", "context": "fixtures/context.json"}
        except (OSError, ValueError, lee.EngineInputError) as exc:
            self.say(f"fixtures could not be loaded: {exc}; falling back to the built-in fixtures")
            self.registry = lee.build_fixture_registry()
            self.matter = lee.build_demo_matter(self.registry)
            self.instrument = lee.build_demo_instrument(self.registry)
            self.context = lee.build_demo_context()
            self.names = {k: "built-in" for k in self.names}
        self.challenges = {}
        for name in sorted(os.listdir(fx)) if os.path.isdir(fx) else []:
            if name.startswith("challenge-") and name.endswith(".json"):
                try:
                    ch = self._read(os.path.join(fx, name))
                    if "challenge_id" in ch:
                        lee.validate_challenge(ch)
                    self.challenges[name[len("challenge-"):-5]] = ch
                except (OSError, ValueError, lee.EngineInputError) as exc:
                    self.say(f"{name}: {exc}")
        if not self.challenges:
            self.challenges = lee.build_demo_challenges(self.registry)
        order = ["establish_safeguard", "unhandled_precedent", "revoke_safeguard_regulation", "fabricated_authority",
                 "wrong_jurisdiction", "constitutional_override", "unrelated_mutation_control"]
        ranked = sorted(self.challenges, key=lambda n: (order.index(n) if n in order else len(order), n))
        self.challenges = {n: self.challenges[n] for n in ranked}

    def load_store(self) -> None:
        if os.path.exists(self.store_path):
            try:
                self.store, rejected = lee.ReceiptStore.load_jsonl(self.store_path)
                if rejected:
                    self.say(f"memory: {len(rejected)} stored receipt(s) rejected on load (tampered or malformed)")
            except OSError as exc:
                self.say(f"memory could not be read: {exc}")

    def _display_path(self, path: str) -> str:
        rel = os.path.relpath(path, self.pkg)
        return rel if not rel.startswith("..") else path

    @staticmethod
    def _read(path: str) -> Any:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _write(self, path: str, obj: Any) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="ascii") as fh:
            fh.write(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n")

    # ----- rendering -----------------------------------------------------
    def draw(self, title: str, lines: List[str], keys: List[Tuple[str, str]]) -> None:
        t = self.t
        cols, rows = t.size()
        width = cols - 2
        gate = "NOT RUN"
        if self.gate_report:
            gate = self.gate_report["status"]
        integ = "OK" if (self.integrity and self.integrity["ok"]) else "MODIFIED/INCOMPLETE"
        head = f" Legal Execution Engine  engine {lee.ENGINE_VERSION}  ui {TUI_VERSION}   integrity {integ}   gate {gate}"
        out = [t.clear()]
        out.append(t.style(_cut(head, cols).ljust(cols), "inverse"))
        out.append(t.style(f" {title}", "bold"))
        out.append(t.style(" " + t.glyph("h") * (cols - 2), "dim"))
        body_rows = max(5, rows - 8)
        if self.t.plain:
            body = lines
        else:
            self.offset = max(0, min(self.offset, max(0, len(lines) - body_rows)))
            body = lines[self.offset:self.offset + body_rows]
        for ln in body:
            out.append(" " + ln)
        if not self.t.plain:
            for _ in range(body_rows - len(body)):
                out.append("")
            if len(lines) > body_rows:
                out.append(t.style(f" lines {self.offset + 1}-{min(len(lines), self.offset + body_rows)} of {len(lines)}  (j/k or arrows scroll, n/p page)", "dim"))
            else:
                out.append("")
        keyline = "  ".join(f"{t.style(k, 'bold', 'cyan')} {label}" for k, label in keys)
        out.append(" " + keyline)
        msg = self.messages[-1] if self.messages else ""
        out.append(t.style(" " + _cut(msg, width), "yellow") if msg else "")
        sys.stdout.write("\n".join(out) + "\n")
        sys.stdout.flush()
        if self.t.plain:
            sys.stdout.write(t.glyph("h") * 20 + "\n")

    # ----- screens -------------------------------------------------------
    def build(self) -> Tuple[str, List[str], List[Tuple[str, str]], Dict[str, Callable[[], None]]]:
        fn = getattr(self, "screen_" + self.screen, None)
        if fn is None:
            self.screen = "home"
            fn = self.screen_home
        return fn()

    def screen_home(self):
        t = self.t
        cols, _ = t.size()
        w = cols - 4
        r = self.registry
        lines: List[str] = []
        lines += wrap("One request document in, one response document out. Offline, deterministic, standard library only.", w)
        lines.append("")
        lines.append(t.style("INPUT", "bold") + "   (what the algorithm is asked)")
        lines.append(f"  matter      {self.names['matter']}")
        lines.append(f"              {self.matter.get('matter_id')}  jurisdiction {self.matter.get('jurisdiction')}  time {self.matter.get('legally_relevant_time')}  {len(self.matter.get('facts', []))} facts  {len(self.matter.get('rules', []))} rules")
        lines += wrap("question: " + str(self.matter.get("proposition", {}).get("question", "")), w, "              ")
        lines.append(f"  registry    {self.names['registry']}")
        lines.append(f"              {r.get('registry_id')} ({r.get('provenance_class')})  {len(r.get('authorities', {}))} authorities  {len(r.get('jurisdictions', {}))} jurisdictions  {len(r.get('evidence', {}))} evidence records")
        lines.append(f"  context     observer {self.context.get('observer_identity')}  committed_at {self.context.get('committed_at')}  (explicit input, never the wall clock)")
        lines.append(f"  instrument  {self.names['instrument']}  ({self.instrument.get('instrument_id')}, {len(self.instrument.get('clauses', []))} clauses)")
        lines.append("")
        lines.append(t.style("ALGORITHM", "bold") + "   1 ground  >  2 verify  >  3 decompose  >  4 decide  >  5 observe  >  6 receipt")
        lines += wrap("ground the facts and the jurisdiction; verify every authority (text digest, jurisdiction, chain to the root, operative at the time) and every fact against evidence; decompose rules into elements and exceptions; decide with three-valued logic and declared precedence; re-derive independently from the receipt; seal the receipt under one digest.", w, "  ")
        lines.append("")
        lines.append(t.style("OUTPUT", "bold") + "   (what comes back)")
        if self.last_receipt:
            rc = self.last_receipt
            lines.append(f"  verdict     {t.verdict(rc['verdict'])}   failure codes {rc['failure_codes'] or 'none'}")
            lines.append(f"  receipt     {rc['receipt_digest']}")
            lines.append(f"  observer    {rc['observation']['recomputed_verdict']} ({'agrees' if rc['observation']['agrees'] else 'DISAGREES'})   view with v")
        else:
            lines.append("  not run yet: press d to run the loaded input, n to build a new input, o to run a request file")
        if self.last_response:
            lines.append(f"  last response {self.last_response['request_id']} {self.last_response['status']}  response_digest {self.last_response['response_digest']}")
        lines.append(f"  memory      {len(self.store)} receipt(s) committed in {self._display_path(self.store_path)}")
        lines.append("")
        if self.integrity:
            if self.integrity["ok"]:
                lines.append(t.style(f"Package integrity: all {self.integrity['checked']} manifest files match their sealed SHA-256.", "green"))
            else:
                lines.append(t.style("Package integrity: " + "; ".join(self.integrity["problems"][:3]), "red"))
        if self.gate_report:
            lines.append(f"Release gate: {t.verdict(self.gate_report['status'])}  {self.gate_report['summary']}")
        else:
            lines.append("Release gate: not run in this session; g runs it (tests, determinism, offline and clock guards).")
        lines += wrap(str(r.get("notice", lee.FIXTURE_NOTICE)) + " An engine determination is not a court judgment, a regulatory order or legal advice.", w, "  ")
        keys = [("d", "run"), ("n", "new input"), ("o", "run request file"), ("v", "output"), ("m", "matter"), ("r", "registry"), ("c", "challenge"),
                ("u", "mutate"), ("y", "replay"), ("i", "instrument"), ("e", "memory"), ("p", "play demo"), ("g", "gate"), ("l", "load"), ("x", "export"), ("k", "clock"), ("?", "help"), ("q", "quit")]
        handlers = {"d": self.do_determine, "n": self.do_new_input, "o": self.do_run_request, "v": lambda: self.goto("receipt"),
                    "m": lambda: self.goto("matter"), "r": lambda: self.goto("registry"),
                    "c": lambda: self.goto("challenge"), "u": self.do_mutate, "y": self.do_replay,
                    "i": lambda: self.goto("instrument"), "e": lambda: self.goto("memory"), "p": self.do_play,
                    "g": self.do_gate, "l": self.do_load, "x": self.do_export, "k": self.do_clock,
                    "?": lambda: self.goto("help"), "q": self.do_quit}
        return "INPUT -> ALGORITHM -> OUTPUT", lines, keys, handlers

    def screen_help(self):
        w = self.t.size()[0] - 4
        txt = [
            "Keys are single letters; on a terminal they act immediately, in scripted mode they are read one per line.",
            "",
            "d  run the algorithm on the loaded input (matter + registry + context) and show the output receipt",
            "n  new input: the intake wizard builds a matter step by step (proposition, jurisdiction, time, facts with evidence, rules bound to registry authorities), saves it as a request file in work/ and runs it",
            "o  run a request file through the input/output algorithm (lee_io.py) and write the response next to it",
            "v  show the last output receipt with its six-stage algorithm trace",
            "m  matter: proposition, facts, rules and elements; f edits a fact (status, value, evidence) and re-determines",
            "r  registry: jurisdictions, authorities with effective dates and lifecycle, evidence records",
            "c  challenge: apply one of the adversarial challenges (fact, precedent, revocation, fabricated authority, jurisdiction, control); a adopts the challenged state",
            "u  mutation test: mutate every authority and fact the receipt relied on; material mutations must change the digest, controls must not",
            "y  replay: re-run the current matter and compare with the last receipt (byte-identical digest expected)",
            "i  instrument: clause-by-clause and whole-document validation, execution requirements; p applies the fixture repair, z validates under the other jurisdiction",
            "e  memory: receipts committed in this package's receipts/ store; every receipt is re-verified on load",
            "p  play: step through the eleven-entry demonstration register (S1..S11)",
            "g  gate: run the release gate (completeness, integrity, stdlib-only, offline guard, clock guard, determinism, self-tests, UI smoke)",
            "l  load: point the UI at other matter / registry / instrument / context JSON files",
            "x  export: write the current matter, registry, instrument and context to work/",
            "k  set clock: change the explicit commit time used in receipts (never read from the system clock)",
            "s  on a receipt screen: commit the receipt to memory and write it as JSON",
            "j/k or arrows scroll one line; ] / [ (or page keys; n / p where the screen does not use them) scroll a page;  h or esc  back to the dashboard;  q  quit",
        ]
        lines: List[str] = []
        for line in txt:
            lines += wrap(line, w) if line else [""]
        return "Help", lines, [("h", "home")], {"h": self.go_home, "esc": self.go_home}

    def screen_matter(self):
        t = self.t
        cols, _ = t.size()
        w = cols - 4
        m = self.matter
        lines: List[str] = [t.style(f"{m['matter_id']}  {m['jurisdiction']}  legally relevant time {m['legally_relevant_time']}", "bold")]
        lines += wrap("act: " + m["proposition"]["act"], w, "  ")
        lines += wrap("question: " + m["proposition"]["question"], w, "  ")
        if m.get("foreign_elements"):
            lines += wrap("foreign elements: " + "; ".join(m["foreign_elements"]), w, "  ")
        lines.append("")
        lines.append(t.style("Facts", "bold"))
        rows = []
        for i, f in enumerate(sorted(m["facts"], key=lambda f: f["fact_id"]), 1):
            fr = lee.fact_receipt(self.registry, f)
            rows.append([str(i), f["fact_id"], f["description"], json.dumps(f["value"]), f["epistemic_status"], f.get("evidence_id") or "-", fr["status"]])
        lines += table(rows, ["#", "fact", "description", "value", "epistemic", "evidence", "grounding"], w, t, [3, 28, 60, 12, 10, 24, 14])
        lines.append("")
        lines.append(t.style("Rules (candidate hypotheses bound to sources)", "bold"))
        for r in sorted(m["rules"], key=lambda r: r["rule_id"]):
            bound = "bound" if r.get("bound_content_digest") else "UNBOUND"
            lines += wrap(f"{r['rule_id']}  {r['rule_type']}  authority {r['authority_id']} ({bound})  {r['description']}", w, "  ")
            for e in r["elements"]:
                lines += wrap(f"{e['element_id']}  {e['description']}  [{e['fact_id']} {e['operator']} {json.dumps(e.get('value')) if e.get('value') is not None else ''}]".rstrip(), w, "      ")
            for x in r.get("exceptions", []):
                lines += wrap(f"exception {x['exception_id']}  authority {x['authority_id']}  {x['description']}", w, "      ")
                for e in x["elements"]:
                    lines += wrap(f"{e['element_id']}  {e['description']}  [{e['fact_id']} {e['operator']}]", w, "          ")
            if r.get("overrides") or r.get("subject_to"):
                lines.append(f"      overrides {r.get('overrides', [])}  subject_to {r.get('subject_to', [])}")
        keys = [("f", "edit fact"), ("d", "determine"), ("h", "home")]
        return "Matter", lines, keys, {"f": self.do_edit_fact, "d": self.do_determine, "h": self.go_home, "esc": self.go_home}

    def screen_registry(self):
        t = self.t
        cols, _ = t.size()
        w = cols - 4
        r = self.registry
        lines: List[str] = [t.style(f"{r['registry_id']}  provenance {r['provenance_class']}", "bold")]
        lines += wrap(str(r.get("notice", "")), w, "  ")
        lines.append("")
        for code, j in sorted(r["jurisdictions"].items()):
            lines.append(t.style(f"{code}  {j['name']}", "bold"))
            lines += wrap("hierarchy: " + " > ".join(j["hierarchy"]), w, "  ")
            lines.append(f"  root {j['root_authority']}   residual liberty {j.get('residual_liberty_authority')}   precedence {j.get('precedence_policy', 'HIERARCHY')}")
            cl = j.get("contract_law") or {}
            if cl:
                lines.append(f"  contract law: {len(cl.get('mandatory_rules', []))} mandatory rules, formalities for {', '.join(sorted((cl.get('formalities') or {}).keys())) or 'none'}, protected roles {cl.get('protected_party_roles', [])}")
            lines.append("")
        lines.append(t.style("Authorities", "bold"))
        rows = []
        for aid, a in sorted(r["authorities"].items()):
            rows.append([aid, a["jurisdiction"], a["level"], f"{a['citation']} {a.get('section') or ''}".strip(), a.get("effective_from") or "-", a.get("effective_until") or "-", a["lifecycle_status"], a.get("parent_authority") or "(root)"])
        lines += table(rows, ["id", "jur", "level", "citation", "from", "until", "status", "parent"], w, t, [22, 8, 24, 48, 10, 10, 10, 22])
        lines.append("")
        lines.append(t.style("Evidence", "bold"))
        rows = [[eid, e["description"], e["source_location"], lee.evidence_digest(e)[:23] + t.glyph("ellipsis")] for eid, e in sorted(r.get("evidence", {}).items())]
        lines += table(rows, ["id", "description", "location", "digest"], w, t, [24, 44, 44, 26])
        return "Registry (external legal reality)", lines, [("h", "home")], {"h": self.go_home, "esc": self.go_home}

    def receipt_lines(self, rc: Dict[str, Any], w: int) -> List[str]:
        t = self.t
        lines: List[str] = []
        lines.append(f"{t.verdict(rc['verdict'])}   basis: {rc['resolution']['basis']['kind']} {rc['resolution']['basis']['rule_ids'] or ''}".rstrip())
        if rc["failure_codes"]:
            lines.append(t.style("failure codes: " + ", ".join(rc["failure_codes"]), "yellow"))
        nlb = rc["resolution"].get("non_load_bearing_unknown_rules") or []
        if nlb:
            lines.append(f"flagged, not load-bearing: {', '.join(nlb)}")
        for note in rc["resolution"].get("notes", []):
            lines += wrap("note: " + note, w)
        lines.append(f"observer: {rc['observation']['method']} -> {rc['observation']['recomputed_verdict']} ({'agrees' if rc['observation']['agrees'] else 'DISAGREES'})")
        lines.append("")
        for rule in rc["rules"]:
            lines.append(t.style(f"rule {rule['rule_id']} ({rule['rule_type'].lower()})  authority {rule['authority_id']}: {rule['authority_status']}  result {rule['result']}", "bold"))
            for e in rule["elements"]:
                lines += wrap(f"{e['element_id']:<5} {t.verdict(e['result'])}  {e['description']}  ({e['fact_id']})", w, "  ")
            for x in rule["exceptions"]:
                lines += wrap(f"exception {x['exception_id']}  {t.verdict(x['result']) if x['result'] in ('SATISFIED', 'NOT_SATISFIED', 'UNKNOWN') else '[' + x['result'] + ']'}  {x['description']}  (authority {x['authority_id']}: {x['authority_status']})", w, "  ")
            lines.append("")
        lines.append(t.style("Authorities relied on", "bold"))
        rows = [[a["authority_id"], f"{a['citation'] or '(no record)'} {a['section'] or ''}".strip(), a["effective_from"] or "-", a["effective_until"] or "-", a["authority_status"]] for a in rc["legal_authorities"]]
        lines += table(rows, ["id", "citation", "from", "until", "status"], w, t, [22, 50, 10, 10, 22])
        lines.append("")
        lines.append(t.style("Facts", "bold"))
        rows = [[f["fact_id"], json.dumps(f["value"]), f["epistemic_status"], f["source"] or "-", f["status"]] for f in rc["fact_receipts"]]
        lines += table(rows, ["fact", "value", "epistemic", "evidence", "grounding"], w, t, [30, 14, 10, 24, 14])
        lines.append("")
        lines.append(f"proposition_digest   {rc['proposition_digest']}")
        lines.append(f"authority_chain      {rc['authority_chain_digest']}")
        lines.append(f"commit_point         {rc['commit_point']}")
        lines.append(t.style(f"receipt_digest       {rc['receipt_digest']}", "bold"))
        return lines

    def screen_receipt(self):
        w = self.t.size()[0] - 4
        rc = self.last_receipt
        if rc is None:
            return "Receipt", ["No determination yet. Press d."], [("d", "determine"), ("h", "home")], {"d": self.do_determine, "h": self.go_home}
        lines = [f"{rc['matter_id']}  {rc['jurisdiction']} @ {rc['legally_relevant_time']}   registry {rc['registry_id']} ({rc['registry_provenance_class']})"]
        lines += wrap("question: " + rc["proposition"]["question"], w, "  ")
        lines.append("")
        lines.append(self.t.style("Algorithm trace", "bold"))
        for st in lee_io.algorithm_trace(rc):
            lines += wrap(f"{st['stage']} {st['name']:<10} {st['detail']}", w, "  ")
        lines.append("")
        lines += self.receipt_lines(rc, w)
        keys = [("s", "save to memory"), ("c", "challenge"), ("u", "mutate"), ("y", "replay"), ("m", "matter"), ("h", "home")]
        return "OUTPUT: determination receipt", lines, keys, {"s": self.do_save_receipt, "c": lambda: self.goto("challenge"), "u": self.do_mutate,
                                                     "y": self.do_replay, "m": lambda: self.goto("matter"), "h": self.go_home, "esc": self.go_home}

    def screen_challenge(self):
        t = self.t
        w = t.size()[0] - 4
        lines: List[str] = []
        names = [n for n in self.challenges if "challenge_id" in self.challenges[n]]
        lines.append(t.style("Adversarial challenges (Section 21). Each applies declared operations to a copy of the state and re-determines.", "bold"))
        for i, n in enumerate(names, 1):
            ch = self.challenges[n]
            lines += wrap(f"{i}. {ch['challenge_id']} [{ch['challenge_class']}]  {ch.get('assertion', '')}", w, "  ")
        lines.append("")
        if self.last_challenge:
            o = self.last_challenge
            lines.append(t.style(f"Last: {o['challenge_id']} ({o['challenge_class']})", "bold"))
            lines.append(f"  {t.verdict(o['prior_verdict'])} -> {t.verdict(o['post_verdict'])}   digest changed: {o['digest_changed']}")
            if o["post_failure_codes"]:
                lines.append("  post failure codes: " + ", ".join(o["post_failure_codes"]))
            lines.append(f"  prior {o['prior_receipt_digest']}")
            lines.append(f"  post  {o['post_receipt_digest']}")
            lines.append("")
            lines += self.receipt_lines(o["post_receipt"], w)
        keys = [("1-9", "run challenge"), ("a", "adopt challenged state"), ("v", "view post receipt"), ("h", "home")]
        handlers: Dict[str, Callable[[], None]] = {"a": self.do_adopt, "h": self.go_home, "esc": self.go_home, "v": self.do_view_post}
        for i, n in enumerate(names, 1):
            handlers[str(i)] = (lambda name=n: self.do_challenge(name))
        return "Challenge", lines, keys, handlers

    def screen_mutation(self):
        t = self.t
        w = t.size()[0] - 4
        rp = self.last_mutation
        if rp is None:
            return "Mutation test", ["No report yet."], [("u", "run"), ("h", "home")], {"u": self.do_mutate, "h": self.go_home}
        lines = [f"{t.verdict(rp['status'])}  material {rp['material_detected']}/{rp['material_count']} detected by a changed digest; controls {rp['control_stable']}/{rp['control_count']} unchanged",
                 f"base verdict {rp['base_verdict']}  base digest {rp['base_receipt_digest']}", ""]
        rows = [[m["target"], m["field"], "material" if m["material"] else "control", f"{m['verdict_before']} -> {m['verdict_after']}", "changed" if m["digest_changed"] else "unchanged", "ok" if m["expectation_met"] else "UNEXPECTED"] for m in rp["mutations"]]
        lines += table(rows, ["target", "field", "kind", "verdict", "digest", "expectation"], w, t, [26, 18, 9, 22, 10, 12])
        return "Mutation test (Sections 23-25)", lines, [("u", "re-run"), ("h", "home")], {"u": self.do_mutate, "h": self.go_home, "esc": self.go_home}

    def screen_replay(self):
        t = self.t
        rp = self.last_replay
        if rp is None:
            return "Replay", ["No replay yet."], [("y", "run"), ("h", "home")], {"y": self.do_replay, "h": self.go_home}
        lines = [f"identical: {t.verdict('PASS') if rp['identical'] else t.verdict('FAIL')}   stored receipt valid: {rp['stored_receipt_valid']}",
                 f"original  {rp['original_digest']}", f"replay    {rp['replay_digest']}", f"verdict   {rp['verdict']}"]
        if rp.get("shuffled") is not None:
            lines.append(f"shuffled inputs identical: {rp['shuffled']}")
        return "Exact replay (Section 12/22)", lines, [("y", "re-run"), ("h", "home")], {"y": self.do_replay, "h": self.go_home, "esc": self.go_home}

    def screen_instrument(self):
        t = self.t
        w = t.size()[0] - 4
        inst = self.instrument
        lines: List[str] = [t.style(f"{inst['instrument_id']}  {inst['instrument_type']} v{inst['version']}  governing {inst['governing_jurisdiction']}  relevant {inst.get('relevant_jurisdictions', [])}  validation time {inst['validation_time']}", "bold")]
        for p in inst["parties"]:
            lines.append(f"  party {p['party_id']}  {p['name']}  role {p['role']}  {p['capacity']}  habitual {p.get('habitual_jurisdiction')}")
        lines.append("")
        rows = [[c["clause_id"], c["purpose"], c["effect"]["type"], json.dumps({k: v for k, v in c["effect"].items() if k != "type"})] for c in inst["clauses"]]
        lines += table(rows, ["clause", "purpose", "effect", "parameters"], w, t, [8, 34, 26, 70])
        lines.append("")
        rc = self.last_instrument_receipt
        if rc:
            lines.append(t.style(f"Validation under {rc['governing_jurisdiction']}: {t.verdict(rc['final_status'])}  execution {t.verdict(rc['execution_status'])}", "bold"))
            rows = []
            for c in rc["clause_validation_results"]:
                tt = c["tests"]
                rows.append([c["clause_id"], c["purpose"], tt.get("legal_basis", "-"), tt.get("mandatory_law_conflict", "-"), tt.get("formal_requirements", "-"), tt.get("public_policy", "-"), tt.get("enforceability_conditions", "-"), tt.get("temporal_validity", "-"), c["result"]])
            lines += table(rows, ["clause", "purpose", "basis", "mandatory", "formal", "policy", "enforce", "temporal", "result"], w, t, [7, 30, 8, 10, 8, 8, 8, 8, 10])
            for c in rc["clause_validation_results"]:
                for x in c["test_details"]:
                    if x["result"] != "PASS":
                        lines += wrap(f"{c['clause_id']} {x['test']} {x['result']}: {x['detail']}", w, "    ")
            iss = rc["whole_document_validation"]["issues"]
            lines.append("  whole-instrument issues: " + (", ".join(f"{i['category']} {i['clause_ids']}" for i in iss) if iss else "none"))
            for o in rc["overriding_mandatory_rules"]:
                lines += wrap(f"overriding rule of {o['jurisdiction']} on {o['clause_id']}: {o['result']} ({o['rule_id']})", w, "  ")
            gl = rc["governing_law_analysis"]
            lines += wrap(f"governing law: choice effective {gl['choice_effective']}; {gl['detail']}", w, "  ")
            for q in rc["execution_requirements"]["requirements"]:
                lines.append(f"  execution {q['requirement']:<28} {q['result']:<8} {q['detail']}")
            lines.append(t.style(f"  receipt_digest {rc['receipt_digest']}", "bold"))
        keys = [("v", "validate"), ("p", "apply fixture repair"), ("w", "evidence signatory authority"), ("z", "validate under other jurisdiction"), ("s", "save receipt"), ("h", "home")]
        return "Instrument (Sections 13-19)", lines, keys, {"v": self.do_validate, "p": self.do_repair, "w": self.do_exec_repair, "z": self.do_validate_other,
                                                            "s": self.do_save_instrument_receipt, "h": self.go_home, "esc": self.go_home}

    def screen_memory(self):
        t = self.t
        w = t.size()[0] - 4
        lines = [t.style(f"{len(self.store)} receipt(s) in {self._display_path(self.store_path)}; only receipts are remembered, never prose; each is re-verified on load.", "bold")]
        rows = []
        for d in list(self.store._order):  # ordered digests
            r = self.store.get(d) or {}
            kind = "determination" if r.get("receipt_type") == "LEGAL_DETERMINATION_RECEIPT" else "instrument"
            rows.append([kind, r.get("matter_id") or r.get("instrument_id", ""), r.get("jurisdiction") or r.get("governing_jurisdiction", ""), r.get("legally_relevant_time") or r.get("validation_time", ""), r.get("verdict") or r.get("final_status", ""), d])
        lines += table(rows, ["kind", "subject", "jur", "time", "result", "receipt digest"], w, t, [13, 16, 8, 10, 20, 71])
        if self.last_receipt:
            hits = self.store.find(proposition_digest=self.last_receipt["proposition_digest"], jurisdiction=self.last_receipt["jurisdiction"])
            lines.append("")
            lines.append(f"recall for the current proposition: {len(hits)} receipt(s): " + ", ".join(h["verdict"] for h in hits))
        keys = [("t", "tamper test"), ("h", "home")]
        return "Earned memory (layer 19)", lines, keys, {"t": self.do_tamper_test, "h": self.go_home, "esc": self.go_home}

    def screen_play(self):
        t = self.t
        w = t.size()[0] - 4
        if not self.trace:
            return "Demo", ["Building the demonstration trace..."], [("h", "home")], {"h": self.go_home}
        steps = self.trace["steps"]
        s = steps[self.trace_pos]
        lines = [t.style(f"{s['step_id']}  {s['title']}   ({self.trace_pos + 1}/{len(steps)})", "bold")]
        lines += wrap(s["narrative"], w)
        lines.append("")
        rc = s.get("receipt")
        if rc and rc.get("receipt_type") == "LEGAL_DETERMINATION_RECEIPT":
            if "outcome" in s:
                o = s["outcome"]
                lines.append(f"challenge {o['challenge_id']} ({o['challenge_class']}): {t.verdict(o['prior_verdict'])} -> {t.verdict(o['post_verdict'])}; digest changed {o['digest_changed']}")
            if "outcome_on_legal_state" in s:
                o = s["outcome_on_legal_state"]
                lines.append(f"against the LEGAL state: {t.verdict(o['prior_verdict'])} -> {t.verdict(o['post_verdict'])}; not load-bearing: {s['non_load_bearing_on_legal_state']}")
            lines += self.receipt_lines(rc, w)
            if "repair_replay" in s:
                rr = s["repair_replay"]
                lines.append("")
                lines.append(f"repair replay: fires before {rr['fires_before']}, after {rr['fires_after']}, intended preserved {rr['intended_effect_preserved']} -> improvement established {t.verdict('PASS') if rr['improvement_established'] else t.verdict('FAIL')}")
                lines.append(f"receipt after repair: {t.verdict(s['receipt_after_repair']['verdict'])} {s['receipt_after_repair']['receipt_digest']}")
        elif "report" in s:
            rp = s["report"]
            lines.append(f"{t.verdict(rp['status'])} material {rp['material_detected']}/{rp['material_count']}, controls {rp['control_stable']}/{rp['control_count']}")
            rows = [[m["target"], m["field"], f"{m['verdict_before']}->{m['verdict_after']}", "changed" if m["digest_changed"] else "unchanged"] for m in rp["mutations"]]
            lines += table(rows, ["target", "field", "verdict", "digest"], w, t, [26, 18, 20, 10])
        elif "replay" in s:
            lines.append(f"same inputs identical: {s['replay']['identical']}   shuffled inputs identical: {s['replay_shuffled']['identical']}")
            lines.append(f"digest {s['replay']['replay_digest']}")
        elif "receipt_before" in s:
            for key in ("receipt_before", "receipt_after", "receipt_executed"):
                r = s[key]
                lines.append(f"{key:<17} {t.verdict(r['final_status'])} execution {t.verdict(r['execution_status'])}  {r['receipt_digest']}")
            rr = s["repair_replay"]
            lines.append(f"repair replay: defects before {len(rr['defects_before'])}, still firing after {len(rr['same_defects_still_firing'])}, improvement established {rr['improvement_established']}")
        elif "receipt_zy" in s:
            r = s["receipt_zy"]
            lines.append(f"under ZY-DEMO: {t.verdict(r['final_status'])} execution {t.verdict(r['execution_status'])}  {r['receipt_digest']}")
            for c in r["clause_validation_results"]:
                if c["result"] != "VALIDATED":
                    lines += wrap(f"{c['clause_id']} {c['result']}: " + "; ".join(x["detail"] for x in c["test_details"] if x["result"] != "PASS"), w, "  ")
        elif "tamper_check" in s:
            lines.append(f"stored {s['stored']}  recalled {s['recalled_verdicts']}  tampered receipt valid: {s['tamper_check']['valid']}")
            for p in s["tamper_check"]["problems"]:
                lines.append("  " + p)
        keys = [("right/space", "next"), ("left", "previous"), ("h", "home")]
        return "Demonstration register", lines, keys, {"right": self.play_next, " ": self.play_next, "enter": self.play_next, "n": self.play_next,
                                                    "left": self.play_prev, "b": self.play_prev, "h": self.go_home, "esc": self.go_home}

    def screen_gate(self):
        t = self.t
        w = t.size()[0] - 4
        rp = self.gate_report
        if rp is None:
            return "Release gate", ["Not run."], [("g", "run"), ("h", "home")], {"g": self.do_gate, "h": self.go_home}
        lines = [t.style(f"{t.verdict(rp['status'])}  {rp['summary']}", "bold"), f"package {rp['package']} {rp['version']}  engine {rp['engine_version']}  python {rp['python']}  platform {rp['platform']}", ""]
        for c in rp["checks"]:
            lines += wrap(f"{t.verdict(c['result'])}  {c['name']}: {c['detail']}", w)
        lines.append("")
        lines.append(f"report written to {rp['report_path']}")
        return "Release gate", lines, [("g", "re-run"), ("h", "home")], {"g": self.do_gate, "h": self.go_home, "esc": self.go_home}

    # ----- actions -------------------------------------------------------
    def goto(self, screen: str) -> None:
        self.screen = screen
        self.offset = 0

    def go_home(self) -> None:
        self.goto("home")

    def do_quit(self) -> None:
        self.quit = True

    def do_determine(self) -> None:
        try:
            self.last_receipt = lee.determine(self.matter, self.registry, self.context)
        except lee.EngineInputError as exc:
            self.say(f"input error: {exc}")
            return
        self.say(f"determined: {self.last_receipt['verdict']}  {self.last_receipt['receipt_digest']}")
        self.goto("receipt")

    def do_save_receipt(self) -> None:
        if not self.last_receipt:
            return
        self._commit(self.last_receipt)

    def do_save_instrument_receipt(self) -> None:
        if not self.last_instrument_receipt:
            self.say("validate first (v)")
            return
        self._commit(self.last_instrument_receipt)

    def _commit(self, rc: Dict[str, Any]) -> None:
        try:
            d = self.store.commit(rc)
            os.makedirs(self.state_dir, exist_ok=True)
            self.store.export_jsonl(self.store_path)
            path = os.path.join(self.state_dir, "receipt-" + d[7:23] + ".json")
            self._write(path, rc)
            self.say(f"committed {d[:30]}... ({len(self.store)} in memory); written {self._display_path(path)}")
        except (lee.EngineInputError, OSError) as exc:
            self.say(f"could not store receipt: {exc}")

    def do_challenge(self, name: str) -> None:
        ch = self.challenges[name]
        try:
            self.last_challenge = lee.challenge(self.matter, self.registry, self.context, ch, self.last_receipt)
        except lee.EngineInputError as exc:
            self.say(f"challenge not applicable to the current state: {exc}")
            return
        o = self.last_challenge
        self.say(f"{o['challenge_id']}: {o['prior_verdict']} -> {o['post_verdict']} (digest changed: {o['digest_changed']}); press a to adopt the challenged state")
        self.offset = 0

    def do_adopt(self) -> None:
        if not self.last_challenge:
            self.say("run a challenge first")
            return
        self.matter = self.last_challenge["challenged_matter"]
        self.registry = self.last_challenge["challenged_registry"]
        self.names["matter"] = f"{self.names['matter']} + {self.last_challenge['challenge_id']}"
        self.names["registry"] = f"{self.names['registry']} + {self.last_challenge['challenge_id']}"
        self.last_receipt = self.last_challenge["post_receipt"]
        self.say(f"adopted the state after {self.last_challenge['challenge_id']}; current verdict {self.last_receipt['verdict']}")

    def do_view_post(self) -> None:
        if self.last_challenge:
            self.last_receipt = self.last_challenge["post_receipt"]
            self.goto("receipt")

    def do_mutate(self) -> None:
        try:
            self.last_mutation = lee.mutation_test(self.matter, self.registry, self.context)
        except lee.EngineInputError as exc:
            self.say(f"input error: {exc}")
            return
        rp = self.last_mutation
        self.say(f"mutation test {rp['status']}: material {rp['material_detected']}/{rp['material_count']}, controls {rp['control_stable']}/{rp['control_count']}")
        self.goto("mutation")

    def do_replay(self) -> None:
        if not self.last_receipt:
            self.do_determine()
            if not self.last_receipt:
                return
        try:
            rp = lee.replay(self.matter, self.registry, self.context, self.last_receipt)
            shuffled = lee.copy.deepcopy(self.matter)
            shuffled["facts"] = list(reversed(shuffled["facts"]))
            shuffled["rules"] = list(reversed(shuffled["rules"]))
            rp2 = lee.replay(shuffled, self.registry, self.context, self.last_receipt)
        except lee.EngineInputError as exc:
            self.say(f"input error: {exc}")
            return
        self.last_replay = {k: rp[k] for k in ("identical", "stored_receipt_valid", "original_digest", "replay_digest", "verdict")}
        self.last_replay["shuffled"] = rp2["identical"]
        self.say(f"replay identical: {rp['identical']}; shuffled inputs identical: {rp2['identical']}")
        self.goto("replay")

    def do_validate(self, jurisdiction: Optional[str] = None) -> None:
        try:
            self.last_instrument_receipt = lee.validate_instrument_fully(self.instrument, self.registry, self.context, jurisdiction)
        except lee.EngineInputError as exc:
            self.say(f"input error: {exc}")
            return
        rc = self.last_instrument_receipt
        self.say(f"instrument {rc['final_status']} / execution {rc['execution_status']} under {rc['governing_jurisdiction']}  {rc['receipt_digest']}")
        self.offset = 0

    def do_validate_other(self) -> None:
        others = [j for j in sorted(self.registry["jurisdictions"]) if j != self.instrument["governing_jurisdiction"]]
        if not others:
            self.say("no other jurisdiction in the registry")
            return
        choice = others[0] if len(others) == 1 else self.inp.text(f"jurisdiction {others}: ").strip()
        if choice not in self.registry["jurisdictions"]:
            self.say("unknown jurisdiction")
            return
        self.do_validate(choice)

    def do_repair(self) -> None:
        try:
            ops = lee.build_demo_instrument_repair_ops(self.registry)
            self.instrument = lee.apply_instrument_operations(self.instrument, ops)
            lee.validate_instrument(self.instrument)
        except (lee.EngineInputError, KeyError) as exc:
            self.say(f"repair not applicable: {exc}")
            return
        self.names["instrument"] += " + repair"
        self.say(f"applied {len(ops)} repair operations; validate again with v")

    def do_exec_repair(self) -> None:
        try:
            ops = lee.build_demo_execution_repair_ops(self.registry)
            self.instrument = lee.apply_instrument_operations(self.instrument, ops)
            lee.validate_instrument(self.instrument)
        except (lee.EngineInputError, KeyError) as exc:
            self.say(f"not applicable: {exc}")
            return
        self.names["instrument"] += " + signatory authority"
        self.say("bound board-resolution evidence to the corporate signatory; validate again with v")

    def do_tamper_test(self) -> None:
        if not self.last_receipt:
            self.do_determine()
            if not self.last_receipt:
                return
        tampered = lee.copy.deepcopy(self.last_receipt)
        tampered["verdict"] = "LEGAL" if tampered["verdict"] != "LEGAL" else "ILLEGAL"
        chk = lee.verify_receipt(tampered)
        try:
            self.store.commit(tampered)
            self.say("UNEXPECTED: the store accepted a tampered receipt")
        except lee.EngineInputError as exc:
            self.say(f"tampered receipt rejected: {'; '.join(chk['problems'])} | store: {str(exc)[:60]}")

    def do_play(self) -> None:
        if self.trace is None:
            self.trace = lee.build_demo_trace()
        self.trace_pos = 0
        self.goto("play")

    def play_next(self) -> None:
        if self.trace and self.trace_pos < len(self.trace["steps"]) - 1:
            self.trace_pos += 1
            self.offset = 0

    def play_prev(self) -> None:
        if self.trace_pos > 0:
            self.trace_pos -= 1
            self.offset = 0

    def do_gate(self) -> None:
        self.say("running the release gate (about ten seconds)...")
        if not self.t.plain:
            sys.stdout.write(self.t.style("\n running the release gate: completeness, integrity, stdlib-only, offline guard, clock guard, determinism, self-tests, UI smoke...\n", "yellow"))
            sys.stdout.flush()
        self.gate_report = lee_gate.check(self.pkg, full=True, quiet=True)
        self.integrity = lee_gate.quick_integrity(self.pkg)
        self.say(f"gate {self.gate_report['status']}: {self.gate_report['summary']}")
        self.goto("gate")

    def do_load(self) -> None:
        kind = self.inp.text("load which? [m]atter / [r]egistry / [i]nstrument / [c]ontext: ").strip().lower()[:1]
        if kind not in ("m", "r", "i", "c"):
            self.say("cancelled")
            return
        path = self.inp.text("path to JSON file: ").strip()
        if not path:
            self.say("cancelled")
            return
        try:
            obj = self._read(path)
            if kind == "m":
                lee.validate_matter(obj); self.matter = obj; self.names["matter"] = path
            elif kind == "r":
                lee.validate_registry(obj); self.registry = obj; self.names["registry"] = path
            elif kind == "i":
                lee.validate_instrument(obj); self.instrument = obj; self.names["instrument"] = path
            else:
                lee.validate_context(obj); self.context = obj; self.names["context"] = path
            self.last_receipt = None
            self.say(f"loaded {path}")
        except (OSError, ValueError, lee.EngineInputError) as exc:
            self.say(f"not loaded: {exc}")

    def do_export(self) -> None:
        work = os.path.join(self.pkg, "work")
        try:
            for name, obj in (("matter", self.matter), ("registry", self.registry), ("instrument", self.instrument), ("context", self.context)):
                self._write(os.path.join(work, f"{name}.json"), obj)
            self.say("exported current state to work/matter.json, registry.json, instrument.json, context.json")
        except OSError as exc:
            self.say(f"export failed: {exc}")

    def do_clock(self) -> None:
        v = self.inp.text(f"commit time (ISO-8601, currently {self.context['committed_at']}): ").strip()
        if not v:
            self.say("unchanged")
            return
        try:
            lee.parse_time(v)
        except lee.EngineInputError as exc:
            self.say(str(exc))
            return
        self.context = dict(self.context, committed_at=v)
        self.names["context"] += " (clock set)"
        self.say(f"committed_at set to {v}; receipts now carry this explicit time")

    def do_edit_fact(self) -> None:
        facts = sorted(self.matter["facts"], key=lambda f: f["fact_id"])
        sel = self.inp.text("fact number: ").strip()
        if not sel.isdigit() or not (1 <= int(sel) <= len(facts)):
            self.say("cancelled")
            return
        f = facts[int(sel) - 1]
        status = self.inp.text("epistemic status [O]bserved [S]upported [A]lleged [I]nferred [D]isputed [U]nknown (enter keeps): ").strip().upper()[:1]
        smap = {"O": "OBSERVED", "S": "SUPPORTED", "A": "ALLEGED", "I": "INFERRED", "D": "DISPUTED", "U": "UNKNOWN"}
        fields: Dict[str, Any] = {}
        if status in smap:
            fields["epistemic_status"] = smap[status]
        if isinstance(f["value"], bool):
            v = self.inp.text(f"value [t]rue/[f]alse (currently {f['value']}, enter keeps): ").strip().lower()[:1]
            if v in ("t", "f"):
                fields["value"] = (v == "t")
        elif isinstance(f["value"], str):
            v = self.inp.text(f"value (currently {f['value']!r}, enter keeps): ")
            if v:
                fields["value"] = v
        ev_ids = sorted(self.registry.get("evidence", {}))
        ev = self.inp.text(f"evidence id (one of {', '.join(ev_ids)}; '-' for none; enter keeps): ").strip()
        if ev == "-":
            fields["evidence_id"] = None
            fields["evidence_digest"] = None
        elif ev:
            if ev not in self.registry.get("evidence", {}):
                self.say("unknown evidence id; nothing changed")
                return
            fields["evidence_id"] = ev
            fields["evidence_digest"] = lee.evidence_digest(self.registry["evidence"][ev])
        if not fields:
            self.say("nothing changed")
            return
        try:
            self.matter, _ = lee.apply_operations(self.matter, self.registry, [{"op": "set_fact", "fact_id": f["fact_id"], "fields": fields}])
            lee.validate_matter(self.matter)
        except lee.EngineInputError as exc:
            self.say(f"rejected: {exc}")
            return
        self.names["matter"] += f" (edited {f['fact_id']})"
        self.say(f"{f['fact_id']} updated: {fields}")
        self.do_determine()

    # ----- the input side: intake wizard and request files -------------
    def _choose(self, prompt: str, options: List[str], allow_blank: bool = False) -> Optional[str]:
        """Numbered choice; accepts the number or the literal value."""
        for i, o in enumerate(options, 1):
            sys.stdout.write(f"    {i}. {o}\n")
        v = self.inp.text(prompt).strip()
        if not v:
            return None if allow_blank else None
        if v.isdigit() and 1 <= int(v) <= len(options):
            return options[int(v) - 1]
        return v if v in options else None

    def _yes(self, prompt: str) -> bool:
        return self.inp.text(prompt).strip().lower()[:1] == "y"

    def _wizard_elements(self, fact_ids: List[str], prefix: str) -> List[Dict[str, Any]]:
        elements: List[Dict[str, Any]] = []
        while self._yes(f"    add an element to {prefix}? [y/n]: "):
            desc = self.inp.text("      element description: ").strip() or f"element {len(elements) + 1}"
            fid = self._choose("      fact (number): ", fact_ids)
            if fid is None:
                sys.stdout.write("      no such fact\n")
                continue
            op = self._choose("      operator (number): ", list(lee.OPERATORS))
            if op is None:
                sys.stdout.write("      no such operator\n")
                continue
            el: Dict[str, Any] = {"element_id": f"{prefix}E{len(elements) + 1}", "description": desc, "fact_id": fid, "operator": op}
            if op not in ("IS_TRUE", "IS_FALSE", "PRESENT"):
                raw = self.inp.text("      expected value (JSON, e.g. \"controller\", 5, [\"a\",\"b\"]): ").strip()
                try:
                    el["value"] = json.loads(raw)
                except ValueError:
                    el["value"] = raw
            elements.append(el)
        return elements

    def do_new_input(self) -> None:
        """Intake wizard: builds a matter (the INPUT) from prompts, binds every
        rule to a registry authority by digest, saves the request and runs it."""
        sys.stdout.write("\n  New input. Enter leaves a default; a blank required field cancels.\n")
        actor = self.inp.text("  actor: ").strip()
        act = self.inp.text("  act (what happened): ").strip()
        question = self.inp.text("  legal question: ").strip()
        if not act or not question:
            self.say("cancelled: act and question are required")
            return
        jcode = self._choose("  jurisdiction (number): ", sorted(self.registry["jurisdictions"]))
        if jcode is None:
            self.say("cancelled: unknown jurisdiction")
            return
        when = self.inp.text("  legally relevant time (YYYY-MM-DD): ").strip()
        try:
            lee.parse_time(when)
        except lee.EngineInputError as exc:
            self.say(f"cancelled: {exc}")
            return
        matter_id = self.inp.text("  matter id [M-NEW]: ").strip() or "M-NEW"
        facts: List[Dict[str, Any]] = []
        ev_ids = sorted(self.registry.get("evidence", {}))
        smap = {"O": "OBSERVED", "S": "SUPPORTED", "A": "ALLEGED", "I": "INFERRED", "D": "DISPUTED", "U": "UNKNOWN"}
        while self._yes("  add a fact? [y/n]: "):
            desc = self.inp.text("    description: ").strip() or f"fact {len(facts) + 1}"
            kind = self.inp.text("    value type [b]ool/[i]nt/[s]tring: ").strip().lower()[:1]
            raw = self.inp.text("    value: ").strip()
            try:
                value: Any = (raw.lower() in ("true", "t", "yes", "y", "1")) if kind == "b" else (int(raw) if kind == "i" else raw)
            except ValueError:
                sys.stdout.write("    not an integer; fact skipped\n")
                continue
            status = smap.get(self.inp.text("    epistemic status [O]bserved [S]upported [A]lleged [I]nferred [D]isputed [U]nknown: ").strip().upper()[:1], "ALLEGED")
            ev = self._choose("    evidence record (number, blank for none): ", ev_ids, allow_blank=True)
            f: Dict[str, Any] = {"fact_id": f"F{len(facts) + 1}", "description": desc, "value": value, "epistemic_status": status,
                                 "evidence_id": ev, "evidence_digest": lee.evidence_digest(self.registry["evidence"][ev]) if ev else None,
                                 "observed_at": when}
            facts.append(f)
        fact_ids = [f["fact_id"] for f in facts]
        auth_ids = sorted(a for a, rec in self.registry["authorities"].items() if rec["jurisdiction"] == jcode)
        rules: List[Dict[str, Any]] = []
        while self._yes("  add a rule hypothesis? [y/n]: "):
            rtype = self._choose("    rule type (number): ", list(lee.RULE_TYPES))
            if rtype is None:
                continue
            aid = self._choose("    authority from the registry (number): ", auth_ids)
            if aid is None:
                sys.stdout.write("    no such authority; a rule must be bound to a registry record\n")
                continue
            desc = self.inp.text("    rule description: ").strip() or self.registry["authorities"][aid]["citation"]
            rid = f"R{len(rules) + 1}"
            rule: Dict[str, Any] = {"rule_id": rid, "rule_type": rtype, "authority_id": aid,
                                    "bound_content_digest": lee.authority_text_digest(self.registry["authorities"][aid]),
                                    "description": desc, "elements": self._wizard_elements(fact_ids, rid), "exceptions": [], "overrides": [], "subject_to": []}
            while self._yes("    add an exception to this rule? [y/n]: "):
                xa = self._choose("      exception authority (number): ", auth_ids)
                if xa is None:
                    continue
                xid = f"{rid}X{len(rule['exceptions']) + 1}"
                rule["exceptions"].append({"exception_id": xid, "authority_id": xa, "bound_content_digest": lee.authority_text_digest(self.registry["authorities"][xa]),
                                           "description": self.inp.text("      exception description: ").strip() or xid,
                                           "elements": self._wizard_elements(fact_ids, xid)})
            rules.append(rule)
        matter = {"matter_id": matter_id, "proposition": {"actor": actor, "act": act, "question": question}, "jurisdiction": jcode,
                  "legally_relevant_time": when, "foreign_elements": [], "conflict_of_laws_resolution": None, "facts": facts, "rules": rules}
        try:
            lee.validate_matter(matter)
        except lee.EngineInputError as exc:
            self.say(f"input rejected: {exc}")
            return
        request = {"request_id": f"REQ-{matter_id}", "kind": "DETERMINATION", "registry": self.registry, "matter": matter, "context": self.context}
        path = os.path.join(self.pkg, "work", f"request-{matter_id}.json")
        try:
            self._write(path, request)
        except OSError as exc:
            self.say(f"could not write request: {exc}")
        self.matter = matter
        self.names["matter"] = os.path.relpath(path, self.pkg)
        self.last_receipt = None
        sys.stdout.write(f"  input saved as {os.path.relpath(path, self.pkg)} ({len(facts)} facts, {len(rules)} rules)\n")
        if self._yes("  run the algorithm now? [y/n]: "):
            self._run_request_obj(request, os.path.join(self.pkg, "work", f"response-{matter_id}.json"))
        else:
            self.say(f"input ready: {len(facts)} facts, {len(rules)} rules; press d to run")

    def _run_request_obj(self, request: Dict[str, Any], out_path: str, base: Optional[str] = None) -> None:
        resp = lee_io.run_request(request, base or self.pkg)
        self.last_response = resp
        try:
            self._write(out_path, resp)
            where = os.path.relpath(out_path, self.pkg)
        except OSError as exc:
            where = f"(not written: {exc})"
        if resp["status"] != "OK":
            self.say(f"{resp['request_id']}: INPUT_ERROR {resp['error']['message']}; response {where}")
            return
        res = resp["result"]
        if resp["kind"] == "DETERMINATION":
            self.last_receipt = res["receipt"]
            self.say(f"{resp['request_id']}: {res['verdict']} {res['receipt_digest']}; response {where}")
            self.goto("receipt")
        elif resp["kind"] == "INSTRUMENT_VALIDATION":
            self.last_instrument_receipt = res["receipt"]
            self.say(f"{resp['request_id']}: {res['final_status']} / {res['execution_status']}; response {where}")
            self.goto("instrument")
        elif resp["kind"] == "CHALLENGE":
            self.last_receipt = res["post_receipt"]
            self.say(f"{resp['request_id']}: {res['prior_verdict']} -> {res['post_verdict']}; response {where}")
            self.goto("receipt")
        elif resp["kind"] == "REPLAY":
            self.last_replay = {k: res[k] for k in ("identical", "stored_receipt_valid", "original_digest", "replay_digest", "verdict")}
            self.say(f"{resp['request_id']}: identical {res['identical']}; response {where}")
            self.goto("replay")
        else:
            self.last_mutation = res
            self.say(f"{resp['request_id']}: {res['status']}; response {where}")
            self.goto("mutation")

    def do_run_request(self) -> None:
        path = self.inp.text("request file (JSON; examples in examples/): ").strip()
        if not path:
            self.say("cancelled")
            return
        full = path if os.path.isabs(path) else os.path.join(self.pkg, path)
        try:
            request = self._read(full)
        except (OSError, ValueError) as exc:
            self.say(f"not readable: {exc}")
            return
        stem = os.path.splitext(os.path.basename(full))[0]
        out = os.path.join(self.pkg, "work", f"{stem}.response.json")
        self._run_request_obj(request, out, base=os.path.dirname(os.path.abspath(full)))

    # ----- main loop -----------------------------------------------------
    def run(self) -> int:
        while not self.quit:
            title, lines, keys, handlers = self.build()
            self.draw(title, lines, keys)
            k = self.inp.key()
            page = max(5, self.t.size()[1] - 10)
            if k in handlers:                      # the screen's own keys win
                handlers[k]()
            elif k in ("j", "down"):
                self.offset += 1
            elif k in ("k", "up"):
                self.offset = max(0, self.offset - 1)
            elif k in ("n", "pgdn", "]", " "):
                self.offset += page
            elif k in ("p", "pgup", "["):
                self.offset = max(0, self.offset - page)
            elif k == "q":
                self.quit = True
            elif k in ("h", "esc"):
                self.go_home()
            elif k == "?":
                self.goto("help")
            elif k:
                self.say(f"unknown key {k!r}; ? for help")
        if not self.t.plain:
            sys.stdout.write(self.t.clear())
        sys.stdout.write("session log:\n" + "\n".join("  " + m for m in self.log[-12:]) + "\n")
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="lee_tui", description="Terminal UI for the Legal Execution Engine (offline, deterministic)")
    p.add_argument("--package", default=HERE, help="package directory (default: where this file lives)")
    p.add_argument("--plain", action="store_true", help="no screen clearing or colour; print screens sequentially")
    p.add_argument("--no-color", action="store_true", help="disable ANSI colour")
    p.add_argument("--commands", help="comma-separated keys/answers for a scripted run")
    p.add_argument("--script", help="file with one key/answer per line for a scripted run")
    p.add_argument("--receipts-dir", help="where receipts are stored (default: <package>/receipts)")
    args = p.parse_args(argv)
    enforce_offline()
    script: Optional[List[str]] = None
    if args.commands is not None:
        script = [c for c in args.commands.split(",")]
    elif args.script:
        with open(args.script, "r", encoding="utf-8") as fh:
            script = [ln.rstrip("\n") for ln in fh if ln.strip() and not ln.startswith("#")]
    plain = args.plain or script is not None or not sys.stdout.isatty()
    color = (not args.no_color) and not plain and os.environ.get("NO_COLOR") is None and _enable_windows_vt()
    enc = (sys.stdout.encoding or "ascii").lower()
    unicode_ok = "utf" in enc
    try:
        sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    term = Term(plain=plain, color=color, unicode_ok=unicode_ok)
    app = App(os.path.abspath(args.package), term, Input(script, echo=plain), args.receipts_dir)
    return app.run()


if __name__ == "__main__":
    sys.exit(main())
