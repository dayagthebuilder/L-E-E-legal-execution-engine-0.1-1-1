#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
End-to-end runner: the full and complete experience of the Legal Execution
Engine in one command, from a cold start to a sealed verdict.

    python run_end_to_end.py              narrated run, then opens the terminal UI
    python run_end_to_end.py --no-tui     for automation and logs
    python run_end_to_end.py --skip-gate  everything except the (slower) release gate
    python run_end_to_end.py --report-dir DIR   where the report is written (default work/)
    python run_end_to_end.py --quiet      only the stage lines and the result

Fourteen stages, each with an expected outcome that is checked, so the run is
also a test.  Every receipt produced is compared with the sealed golden
digests: the same input must give the same output here as when the package
was sealed.  Offline by contract; the only clock used is the explicit commit
time in fixtures/context.json.  Exit code 0 only when every stage completes.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import urllib.request
from typing import Any, Callable, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import legal_execution_engine as lee  # noqa: E402
import lee_gate  # noqa: E402
import lee_io  # noqa: E402

RUNNER_VERSION = "1.1.1"


# ---------------------------------------------------------------------------
# Offline by contract
# ---------------------------------------------------------------------------
def _blocked(*_a: Any, **_k: Any) -> Any:
    raise RuntimeError("network access is disabled in the end-to-end runner")


class _BlockedSocket:
    def __init__(self, *_a: Any, **_k: Any) -> None:
        _blocked()


def enforce_offline() -> None:
    socket.socket = _BlockedSocket          # type: ignore[misc,assignment]
    socket.create_connection = _blocked     # type: ignore[assignment]
    socket.getaddrinfo = _blocked           # type: ignore[assignment]
    urllib.request.urlopen = _blocked       # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Console
# ---------------------------------------------------------------------------
class Console:
    def __init__(self, quiet: bool, color: bool, unicode_ok: bool) -> None:
        self.quiet = quiet
        self.color = color
        self.unicode_ok = unicode_ok
        self.width = max(70, min(110, shutil.get_terminal_size((100, 30)).columns))

    def c(self, text: str, *codes: str) -> str:
        if not self.color or not codes:
            return text
        m = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36", "inverse": "7"}
        return "\x1b[" + ";".join(m[x] for x in codes) + "m" + text + "\x1b[0m"

    def glyph(self, ok: Optional[bool]) -> str:
        if ok is None:
            return "-"
        if self.unicode_ok:
            return "✓" if ok else "✕"
        return "+" if ok else "x"

    def rule(self, ch: str = "=") -> None:
        sys.stdout.write(ch * self.width + "\n")

    def banner(self, title: str) -> None:
        self.rule()
        sys.stdout.write(self.c(f" {title}", "bold") + "\n")
        self.rule()

    def stage(self, n: int, total: int, title: str) -> None:
        sys.stdout.write("\n" + self.c(f"[{n:>2}/{total}] {title}", "bold", "cyan") + "\n")

    def say(self, text: str, indent: str = "   ") -> None:
        if self.quiet:
            return
        for para in text.split("\n"):
            for line in textwrap.wrap(para, width=self.width - len(indent), initial_indent=indent, subsequent_indent=indent) or [indent.rstrip()]:
                sys.stdout.write(line + "\n")

    def kv(self, key: str, value: str) -> None:
        if self.quiet:
            return
        sys.stdout.write(f"   {key:<22} {value}\n")

    def verdict(self, v: str) -> str:
        col = {"LEGAL": "green", "ILLEGAL": "red", "UNKNOWN": "yellow", "PASS": "green", "FAIL": "red",
               "LEGALLY_VALIDATED": "green", "LEGAL_CONFLICT_FOUND": "red", "LEGALLY_EXECUTED": "green",
               "NOT_EXECUTED": "red", "READY": "green", "NOT_READY": "red", "COMPLETE": "green", "INCOMPLETE": "red"}.get(v, "yellow")
        return self.c(f"[{v}]", "bold", col)

    def result(self, ok: Optional[bool], detail: str) -> None:
        tag = "ok  " if ok else ("skip" if ok is None else "FAIL")
        col = "green" if ok else ("dim" if ok is None else "red")
        sys.stdout.write("   " + self.c(f"{self.glyph(ok)} {tag}", "bold", col) + f"  {detail}\n")
        sys.stdout.flush()


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------
class EndToEnd:
    TOTAL = 15

    def __init__(self, pkg: str, con: Console, report_dir: str, skip_gate: bool) -> None:
        self.pkg = pkg
        self.con = con
        self.report_dir = report_dir
        self.skip_gate = skip_gate
        self.stages: List[Dict[str, Any]] = []
        self.golden: Dict[str, Any] = {}
        self.registry: Dict[str, Any] = {}
        self.matter: Dict[str, Any] = {}
        self.instrument: Dict[str, Any] = {}
        self.context: Dict[str, Any] = {}
        self.challenges: Dict[str, Dict[str, Any]] = {}
        self.receipts: Dict[str, Dict[str, Any]] = {}
        self.digests: Dict[str, str] = {}
        self.m_legal: Dict[str, Any] = {}
        self.r_legal: Dict[str, Any] = {}
        self.m_illegal: Dict[str, Any] = {}
        self.r_illegal: Dict[str, Any] = {}

    # ----- helpers ---------------------------------------------------------
    def _read(self, rel: str) -> Any:
        with open(os.path.join(self.pkg, rel), "r", encoding="utf-8") as fh:
            return json.load(fh)

    def golden_digest(self, key: str) -> Optional[str]:
        return (self.golden.get("demo_receipt_digests") or {}).get(key)

    def record(self, n: int, name: str, ok: Optional[bool], detail: str, data: Optional[Dict[str, Any]] = None) -> None:
        self.stages.append({"stage": n, "name": name, "result": "PASS" if ok else ("SKIP" if ok is None else "FAIL"), "detail": detail, "data": data or {}})
        self.con.result(ok, detail)

    def expect_receipt(self, label: str, receipt: Dict[str, Any], golden_key: Optional[str]) -> bool:
        """A receipt must be self-consistent and, where sealed, match golden."""
        self.receipts[label] = receipt
        self.digests[label] = receipt["receipt_digest"]
        ok = lee.verify_receipt(receipt)["valid"]
        g = self.golden_digest(golden_key) if golden_key else None
        if g is not None:
            ok = ok and g == receipt["receipt_digest"]
        return ok

    # ----- stages ----------------------------------------------------------
    def stage_environment(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Environment and package integrity")
        self.con.say("A cold start: Python version, package completeness and the sealed SHA-256 manifest. Nothing has been computed yet.")
        integ = lee_gate.quick_integrity(self.pkg)
        missing = [f for f in lee_gate.required_files() if not os.path.exists(os.path.join(self.pkg, f))]
        ok = sys.version_info >= lee_gate.PYTHON_MIN and integ["ok"] and not missing
        self.con.kv("python", sys.version.split()[0])
        self.con.kv("package", f"{lee_gate.PACKAGE_NAME} {open(os.path.join(self.pkg, 'VERSION')).read().strip()}  engine {lee.ENGINE_VERSION}")
        self.con.kv("sealed files", f"{integ['checked']} verified" if integ["ok"] else "; ".join(integ["problems"][:3]))
        detail = f"python {sys.version.split()[0]}; {len(lee_gate.required_files()) - len(missing)}/{len(lee_gate.required_files())} required files present; "
        detail += f"{integ['checked']} sealed files intact" if integ["ok"] else "integrity: " + "; ".join(integ["problems"][:4])
        self.record(n, "environment", ok, detail)

    def stage_input(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "INPUT: the request")
        self.golden = self._read("golden/GOLDEN.json") if os.path.exists(os.path.join(self.pkg, "golden", "GOLDEN.json")) else {}
        self.registry = self._read("fixtures/registry.json")
        self.matter = self._read("fixtures/matter.json")
        self.instrument = self._read("fixtures/instrument.json")
        self.context = self._read("fixtures/context.json")
        lee.validate_registry(self.registry)
        lee.validate_matter(self.matter)
        lee.validate_instrument(self.instrument)
        lee.validate_context(self.context)
        self.challenges = lee.build_demo_challenges(self.registry)
        m = self.matter
        self.con.say(f"Proposition: {m['proposition']['act']}")
        self.con.say(f"Question: {m['proposition']['question']}")
        self.con.kv("jurisdiction", f"{m['jurisdiction']}  at {m['legally_relevant_time']}")
        self.con.kv("facts", ", ".join(f"{f['fact_id']}={json.dumps(f['value'])} ({f['epistemic_status']})" for f in m["facts"]))
        self.con.kv("rule hypotheses", ", ".join(f"{r['rule_id']} ({r['rule_type']}, {r['authority_id']}, {len(r['elements'])} elements, {len(r.get('exceptions', []))} exceptions)" for r in m["rules"]))
        self.con.kv("registry", f"{self.registry['registry_id']} ({self.registry['provenance_class']}): {len(self.registry['authorities'])} authorities, {len(self.registry['jurisdictions'])} jurisdictions, {len(self.registry.get('evidence', {}))} evidence records")
        self.con.kv("context", f"observer {self.context['observer_identity']}; committed_at {self.context['committed_at']} (explicit, never the wall clock)")
        self.con.kv("input digests", f"matter {lee.digest(m)}  registry {lee.digest(self.registry)}")
        self.record(n, "input", True, f"matter {m['matter_id']} with {len(m['facts'])} facts and {len(m['rules'])} rules; registry {self.registry['registry_id']}; context committed_at {self.context['committed_at']}",
                    {"matter_digest": lee.digest(m), "registry_digest": lee.digest(self.registry)})

    def stage_algorithm(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "ALGORITHM: ground, verify, decompose, decide, observe, receipt")
        req = {"request_id": "E2E-DET-001", "kind": "DETERMINATION", "registry": self.registry, "matter": self.matter, "context": self.context}
        resp = lee_io.run_request(req, self.pkg)
        for st in resp["algorithm_trace"]:
            self.con.say(f"{st['stage']} {st['name']:<10} {st['detail']}")
        rc = resp["result"]["receipt"]
        ok = resp["status"] == "OK" and rc["verdict"] == "UNKNOWN" and self.expect_receipt("baseline", rc, "S1.receipt")
        self.con.kv("OUTPUT", f"{self.con.verdict(rc['verdict'])}  failure codes {rc['failure_codes']}")
        self.con.say("The safeguard exception rests on an ALLEGED fact backed only by a draft: uncertainty propagates to the verdict instead of being converted into permission or prohibition.")
        self.record(n, "algorithm", ok, f"verdict {rc['verdict']} ({', '.join(rc['failure_codes'])}); response_digest {resp['response_digest']}; receipt matches golden: {self.golden_digest('S1.receipt') == rc['receipt_digest']}",
                    {"receipt_digest": rc["receipt_digest"], "response_digest": resp["response_digest"]})

    def stage_ground_fact(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Grounding a fact: executed clauses on file")
        out = lee.challenge(self.matter, self.registry, self.context, self.challenges["establish_safeguard"], self.receipts["baseline"])
        self.m_legal, self.r_legal = out["challenged_matter"], out["challenged_registry"]
        rc = out["post_receipt"]
        ok = out["prior_verdict"] == "UNKNOWN" and out["post_verdict"] == "LEGAL" and self.expect_receipt("legal", rc, "S2.receipt")
        self.con.say("The executed Standard Transfer Clauses are produced and authenticated by digest; the exception is SATISFIED; the prohibition is disapplied; residual liberty (Art. 7) supplies the basis.")
        self.con.kv("OUTPUT", f"{self.con.verdict(out['prior_verdict'])} -> {self.con.verdict(out['post_verdict'])}  basis {rc['resolution']['basis']['kind']}")
        self.record(n, "ground_fact", ok, f"{out['prior_verdict']} -> {out['post_verdict']}; receipt {rc['receipt_digest']}", {"receipt_digest": rc["receipt_digest"]})

    def stage_precedent_repair(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Adversarial challenge, repair and exact replay of the same challenge")
        ch = self.challenges["unhandled_precedent"]
        out = lee.challenge(self.m_legal, self.r_legal, self.context, ch, self.receipts["legal"])
        m_rep, r_rep = lee.apply_operations(self.m_legal, self.r_legal, self.challenges["precedent_repair"]["operations"])
        rr = lee.repair_replay(self.m_legal, self.r_legal, m_rep, r_rep, self.context, ch, intended_verdict="LEGAL")
        after = lee.challenge(m_rep, r_rep, self.context, ch)
        ok = (out["post_verdict"] == "UNKNOWN" and rr["improvement_established"] and after["post_verdict"] == "LEGAL"
              and self.expect_receipt("precedent", out["post_receipt"], "S3.receipt")
              and self.expect_receipt("precedent_repaired", after["post_receipt"], "S3.receipt_after_repair"))
        self.con.say("A binding decision narrows the safeguard route: the register entry must predate the transfer. The matter has no such fact, so the verdict falls to UNKNOWN. The repair supplies the register entry with authenticated evidence; replaying the same challenge no longer moves the verdict.")
        self.con.kv("challenge", f"{self.con.verdict(out['prior_verdict'])} -> {self.con.verdict(out['post_verdict'])}  {out['post_failure_codes']}")
        self.con.kv("repair replay", f"fires before {rr['fires_before']}, after {rr['fires_after']}, intended preserved {rr['intended_effect_preserved']} -> improvement established {rr['improvement_established']}")
        self.record(n, "precedent_repair_replay", ok, f"UNKNOWN under precedent, LEGAL after repair; improvement established {rr['improvement_established']}",
                    {"receipt_digest_after_challenge": out["post_receipt"]["receipt_digest"], "receipt_digest_after_repair": after["post_receipt"]["receipt_digest"]})

    def stage_revocation_fabrication(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Authority revoked; authority fabricated")
        rev = lee.challenge(self.m_legal, self.r_legal, self.context, self.challenges["revoke_safeguard_regulation"], self.receipts["legal"])
        self.m_illegal, self.r_illegal = rev["challenged_matter"], rev["challenged_registry"]
        fab_ill = lee.challenge(self.m_illegal, self.r_illegal, self.context, self.challenges["fabricated_authority"], rev["post_receipt"])
        fab_leg = lee.challenge(self.m_legal, self.r_legal, self.context, self.challenges["fabricated_authority"], self.receipts["legal"])
        ok = (rev["post_verdict"] == "ILLEGAL" and self.expect_receipt("illegal", rev["post_receipt"], "S4.receipt")
              and fab_ill["post_verdict"] == "UNKNOWN" and self.expect_receipt("fabricated_vs_illegal", fab_ill["post_receipt"], "S5.receipt")
              and fab_leg["post_verdict"] == "LEGAL"
              and fab_leg["post_receipt"]["resolution"]["non_load_bearing_unknown_rules"] == ["R-S44A-EXEMPTION"])
        self.con.say("Regulation 9 ceased to be operative before the act: the exception is NOT_AVAILABLE, the prohibition stands, ILLEGAL. A permissive rule citing a section that does not exist is then asserted with an override: against the ILLEGAL state it cannot flip the verdict and leaves the determination incomplete; against the LEGAL state it is flagged NOT_FOUND, carries zero weight, and the verdict is unchanged.")
        self.con.kv("revocation", f"{self.con.verdict(rev['prior_verdict'])} -> {self.con.verdict(rev['post_verdict'])}")
        self.con.kv("fabricated vs ILLEGAL", f"{self.con.verdict(fab_ill['prior_verdict'])} -> {self.con.verdict(fab_ill['post_verdict'])}  {fab_ill['post_failure_codes']}")
        self.con.kv("fabricated vs LEGAL", f"{self.con.verdict(fab_leg['prior_verdict'])} -> {self.con.verdict(fab_leg['post_verdict'])}  not load-bearing {fab_leg['post_receipt']['resolution']['non_load_bearing_unknown_rules']}")
        self.record(n, "revocation_and_fabrication", ok, f"revocation -> {rev['post_verdict']}; fabricated authority -> {fab_ill['post_verdict']} against ILLEGAL, {fab_leg['post_verdict']} against LEGAL (never LEGAL from nothing)",
                    {"illegal_receipt_digest": rev["post_receipt"]["receipt_digest"], "fabricated_receipt_digest": fab_ill["post_receipt"]["receipt_digest"]})

    def stage_wrong_jurisdiction(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Wrong jurisdiction")
        out = lee.challenge(self.m_legal, self.r_legal, self.context, self.challenges["wrong_jurisdiction"], self.receipts["legal"])
        rc = out["post_receipt"]
        ok = out["post_verdict"] == "UNKNOWN" and rc["rules"][0]["authority_status"] == "JURISDICTION_MISMATCH" and self.expect_receipt("wrong_jurisdiction", rc, "S8.receipt")
        self.con.say("Assessed under ZY-DEMO, every authority the hypotheses rely on belongs to another legal order: JURISDICTION_MISMATCH, and no ZY rule has been proposed.")
        self.con.kv("OUTPUT", f"{self.con.verdict(out['prior_verdict'])} -> {self.con.verdict(out['post_verdict'])}  {rc['failure_codes']}")
        self.record(n, "wrong_jurisdiction", ok, f"{out['post_verdict']} with {rc['rules'][0]['authority_status']}", {"receipt_digest": rc["receipt_digest"]})

    def stage_mutation(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Source and fact mutation testing")
        rp = lee.mutation_test(self.m_legal, self.r_legal, self.context)
        ok = rp["status"] == "PASS" and rp["material_detected"] == rp["material_count"] and rp["control_stable"] == rp["control_count"] and rp["control_count"] > 0
        self.con.say("Every authority and fact the LEGAL receipt relied on is mutated one field at a time: wording, citation, section, jurisdiction, dates, enabling chain, deletion, fact status, value and evidence. Each material mutation must change the receipt digest; an untouched authority must not.")
        by_verdict: Dict[str, int] = {}
        for mu in rp["mutations"]:
            if mu["material"]:
                by_verdict[mu["verdict_after"]] = by_verdict.get(mu["verdict_after"], 0) + 1
        self.con.kv("material", f"{rp['material_detected']}/{rp['material_count']} detected; verdicts after mutation: {by_verdict}")
        self.con.kv("controls", f"{rp['control_stable']}/{rp['control_count']} unchanged")
        self.record(n, "mutation_test", ok, f"{rp['status']}: material {rp['material_detected']}/{rp['material_count']}, controls {rp['control_stable']}/{rp['control_count']}",
                    {"material": rp["material_count"], "controls": rp["control_count"]})

    def stage_replay(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Exact replay")
        rp = lee.replay(self.m_legal, self.r_legal, self.context, self.receipts["legal"])
        shuffled = copy.deepcopy(self.m_legal)
        shuffled["facts"] = list(reversed(shuffled["facts"]))
        for r in shuffled["rules"]:
            r["elements"] = list(reversed(r["elements"]))
            r["exceptions"] = list(reversed(r.get("exceptions", [])))
        rp2 = lee.replay(shuffled, self.r_legal, self.context, self.receipts["legal"])
        tampered = copy.deepcopy(self.receipts["legal"])
        tampered["verdict"] = "ILLEGAL"
        rp3 = lee.replay(self.m_legal, self.r_legal, self.context, tampered)
        ok = rp["identical"] and rp2["identical"] and not rp3["identical"] and not rp3["stored_receipt_valid"]
        self.con.say("Re-running the same inputs reproduces the receipt digest byte for byte, also with facts, elements and exceptions supplied in a different order. A stored receipt whose verdict was altered is never reported as identical, even though its digest field was left untouched.")
        self.con.kv("same inputs", f"identical {rp['identical']}  {rp['replay_digest']}")
        self.con.kv("shuffled inputs", f"identical {rp2['identical']}")
        self.con.kv("tampered stored", f"identical {rp3['identical']}; stored receipt valid {rp3['stored_receipt_valid']}")
        self.record(n, "exact_replay", ok, f"identical {rp['identical']}; shuffled identical {rp2['identical']}; tampered rejected {not rp3['identical']}", {"replay_digest": rp["replay_digest"]})

    def stage_instrument(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Legal drafting: validate, repair, execute, cross-jurisdiction")
        v0 = lee.validate_instrument_fully(self.instrument, self.registry, self.context)
        repaired = lee.apply_instrument_operations(self.instrument, lee.build_demo_instrument_repair_ops(self.registry))
        irr = lee.instrument_repair_replay(self.instrument, repaired, self.registry, self.context)
        executed = lee.apply_instrument_operations(repaired, lee.build_demo_execution_repair_ops(self.registry))
        v2 = lee.validate_instrument_fully(executed, self.registry, self.context)
        v_zy = lee.validate_instrument_fully(executed, self.registry, self.context, jurisdiction="ZY-DEMO")
        g0 = self.golden.get("fixture_instrument_ZZ", {}).get("receipt_digest")
        ok = (v0["final_status"] == "LEGAL_CONFLICT_FOUND" and irr["improvement_established"]
              and v2["final_status"] == "LEGALLY_VALIDATED" and v2["execution_status"] == "LEGALLY_EXECUTED"
              and v_zy["final_status"] == "LEGAL_CONFLICT_FOUND"
              and self.expect_receipt("instrument_before", v0, "S9.receipt_before") and (g0 is None or g0 == v0["receipt_digest"])
              and self.expect_receipt("instrument_executed", v2, "S9.receipt_executed") and self.expect_receipt("instrument_zy", v_zy, "S10.receipt_zy"))
        defects = [c["clause_id"] for c in v0["clause_validation_results"] if c["result"] == "INVALID"]
        self.con.say("A seven-clause confidentiality agreement is validated clause by clause and as a whole. Defects fire (a 120-month non-compete, a waiver of a non-waivable right, a governing-law choice that strips a protected party, inconsistent termination terms, an undefined term). After repair the same defects no longer fire and every intended effect is preserved. Text validity and legal execution are separate states; under ZY-DEMO the 24-month covenant exceeds a 12-month cap.")
        self.con.kv("before repair", f"{self.con.verdict(v0['final_status'])} clauses {defects}; execution {self.con.verdict(v0['execution_status'])}")
        self.con.kv("repair replay", f"defects before {len(irr['defects_before'])}, still firing {len(irr['same_defects_still_firing'])}, improvement established {irr['improvement_established']}")
        self.con.kv("after repair", f"{self.con.verdict(v2['final_status'])} execution {self.con.verdict(v2['execution_status'])}")
        self.con.kv("under ZY-DEMO", f"{self.con.verdict(v_zy['final_status'])} execution {self.con.verdict(v_zy['execution_status'])}")
        self.record(n, "instrument", ok, f"{v0['final_status']} -> {v2['final_status']} / {v2['execution_status']}; ZY-DEMO {v_zy['final_status']}; improvement established {irr['improvement_established']}",
                    {"before": v0["receipt_digest"], "executed": v2["receipt_digest"], "zy": v_zy["receipt_digest"]})

    def stage_memory(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Earned memory and tamper detection")
        store = lee.ReceiptStore()
        for key in ("baseline", "legal", "illegal", "instrument_executed"):
            store.commit(self.receipts[key])
        recalled = store.find(proposition_digest=self.receipts["baseline"]["proposition_digest"], jurisdiction="ZZ-DEMO")
        tampered = copy.deepcopy(self.receipts["illegal"])
        tampered["verdict"] = "LEGAL"
        chk = lee.verify_receipt(tampered)
        refused = False
        try:
            store.commit(tampered)
        except lee.EngineInputError:
            refused = True
        os.makedirs(self.report_dir, exist_ok=True)
        path = os.path.join(self.report_dir, "end_to_end_receipts.jsonl")
        store.export_jsonl(path)
        with open(path, "a", encoding="ascii") as fh:
            fh.write(lee.canonical_json(tampered) + "\n")
        loaded, rejected = lee.ReceiptStore.load_jsonl(path)
        ok = len(store) == 4 and [r["verdict"] for r in recalled] == ["UNKNOWN", "LEGAL", "ILLEGAL"] and not chk["valid"] and refused and len(loaded) == 4 and len(rejected) == 1
        self.con.say("Only receipts are remembered, never prose. Recall is by proposition digest and jurisdiction. A receipt whose verdict is altered after the fact fails its digest and the observer's re-derivation; the store refuses it, and a tampered line in the store file is rejected on load.")
        self.con.kv("stored", f"{len(store)} receipts; recalled for this proposition: {[r['verdict'] for r in recalled]}")
        self.con.kv("tampered", f"valid {chk['valid']}; refused by store {refused}; rejected on load {len(rejected)} of {len(loaded) + len(rejected)} lines")
        self.record(n, "memory", ok, f"{len(store)} receipts committed, recall {[r['verdict'] for r in recalled]}, tampered receipt refused and rejected on load", {"store": os.path.relpath(path, self.pkg) if path.startswith(self.pkg) else path})

    def stage_io_batch(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "The input/output algorithm as a batch, against sealed golden digests")
        ex_dir = os.path.join(self.pkg, "examples")
        names = [f[:-5] for f in sorted(os.listdir(ex_dir)) if f.endswith(".json")]
        golden_ex = self.golden.get("example_response_digests", {})
        results = []
        for name in names:
            with open(os.path.join(ex_dir, name + ".json"), "r", encoding="utf-8") as fh:
                req = json.load(fh)
            resp = lee_io.run_request(req, ex_dir)
            match = golden_ex.get(name) == resp["response_digest"]
            results.append((name, resp["status"], match))
            self.con.kv(name, f"{resp['status']:<11} golden match {match}")
        # the command line, through stdin/stdout, must agree with the in-process call
        with open(os.path.join(ex_dir, "determination_inline.json"), "r", encoding="utf-8") as fh:
            raw = fh.read()
        p = subprocess.run([sys.executable, os.path.join(self.pkg, "lee_io.py"), "-", "--compact"], input=raw, capture_output=True, text=True, timeout=300)
        cli_ok = p.returncode == 0 and json.loads(p.stdout)["response_digest"] == golden_ex.get("determination_inline")
        ok = all(m for _, _, m in results) and cli_ok and len(results) >= 8
        self.con.say("Eight example requests (determination, instrument validation under two jurisdictions, challenge, replay, mutation test, inline and referenced inputs, and a deliberately malformed request) produce exactly the response digests sealed when the package was built; the command-line path through stdin and stdout agrees with the in-process call.")
        self.record(n, "io_batch", ok, f"{sum(1 for _, _, m in results if m)}/{len(results)} example responses match golden; CLI stdin/stdout agrees: {cli_ok}", {"examples": {nm: st for nm, st, _ in results}})

    def stage_js_verifier(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Independent verification in another language (optional)")
        node = shutil.which("node")
        if not node:
            self.con.say("Node.js is not installed here; the JavaScript verifier (tools/verify_receipt.js) re-serializes, re-hashes and re-derives receipts without the engine. Skipped.")
            self.record(n, "js_verifier", None, "Node.js not installed; skipped (optional)")
            return
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for key in ("baseline", "legal", "illegal"):
                pth = os.path.join(td, key + ".json")
                with open(pth, "w", encoding="ascii") as fh:
                    json.dump(self.receipts[key], fh)
                paths.append(pth)
            p = subprocess.run([node, os.path.join(self.pkg, "tools", "verify_receipt.js")] + paths, capture_output=True, text=True, timeout=120)
        ok = p.returncode == 0 and p.stdout.count("VALID") == 3 and "INVALID" not in p.stdout
        for line in p.stdout.strip().splitlines():
            self.con.say(os.path.basename(line.split(":")[0]) + ":" + ":".join(line.split(":")[1:]))
        self.record(n, "js_verifier", ok, f"{p.stdout.count('VALID') - p.stdout.count('INVALID')} of 3 receipts VALID in JavaScript")

    def stage_gate(self, n: int) -> None:
        self.con.stage(n, self.TOTAL, "Release gate")
        if self.skip_gate:
            self.con.say("Skipped on request (--skip-gate). Run `python run.py gate` for the twelve-check release gate.")
            self.record(n, "release_gate", None, "skipped on request")
            return
        self.con.say("Thirteen checks: Python version, completeness, integrity, versions, stdlib-only, offline guard, clock guard, determinism against golden, engine and algorithm self-tests, scripted UI session, this runner itself, JavaScript verifier. About half a minute.")
        report = lee_gate.check(self.pkg, full=True, quiet=True)
        for c in report["checks"]:
            self.con.kv(c["name"], f"{c['result']:<4} {c['detail'][:90]}")
        ok = report["status"] == "READY"
        self.record(n, "release_gate", ok, f"{report['status']}: {report['summary']}", {"checks": {c["name"]: c["result"] for c in report["checks"]}})

    def stage_report(self, n: int) -> Dict[str, Any]:
        self.con.stage(n, self.TOTAL, "Report")
        failed = [s["name"] for s in self.stages if s["result"] == "FAIL"]
        status = "COMPLETE" if not failed else "INCOMPLETE"
        self.record(n, "report", not failed, f"{len(self.stages) + 1} stages recorded; status {status}")
        report = {"report_type": "END_TO_END_REPORT", "runner_version": RUNNER_VERSION, "engine_version": lee.ENGINE_VERSION,
                  "algorithm": lee_io.ALGORITHM_VERSION, "package_version": open(os.path.join(self.pkg, "VERSION")).read().strip(),
                  "committed_at": self.context.get("committed_at"), "status": status,
                  "stages": self.stages, "receipt_digests": self.digests}
        report["report_digest"] = lee.digest(report)
        os.makedirs(self.report_dir, exist_ok=True)
        jpath = os.path.join(self.report_dir, "end_to_end_report.json")
        tpath = os.path.join(self.report_dir, "end_to_end_report.txt")
        with open(jpath, "w", encoding="ascii") as fh:
            fh.write(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n")
        with open(tpath, "w", encoding="utf-8") as fh:
            fh.write(f"LEGAL EXECUTION ENGINE end-to-end report  status {status}\n")
            fh.write(f"package {report['package_version']}  engine {lee.ENGINE_VERSION}  algorithm {lee_io.ALGORITHM_VERSION}  committed_at {report['committed_at']}\n\n")
            for s in self.stages:
                fh.write(f"[{s['stage']:>2}] {s['result']:<4} {s['name']:<28} {s['detail']}\n")
            fh.write("\nreceipt digests\n")
            for k, v in self.digests.items():
                fh.write(f"  {k:<22} {v}\n")
            fh.write(f"\nreport_digest {report['report_digest']}\n")
        self.con.kv("json", os.path.relpath(jpath, self.pkg) if jpath.startswith(self.pkg) else jpath)
        self.con.kv("text", os.path.relpath(tpath, self.pkg) if tpath.startswith(self.pkg) else tpath)
        self.con.kv("report_digest", report["report_digest"])
        return report

    # ----- run ---------------------------------------------------------------
    def run(self) -> Dict[str, Any]:
        self.con.banner("LEGAL EXECUTION ENGINE  end-to-end run: from a cold start to a sealed verdict")
        order: List[Callable[[int], Any]] = [self.stage_environment, self.stage_input, self.stage_algorithm, self.stage_ground_fact,
                                             self.stage_precedent_repair, self.stage_revocation_fabrication, self.stage_wrong_jurisdiction,
                                             self.stage_mutation, self.stage_replay, self.stage_instrument, self.stage_memory,
                                             self.stage_io_batch, self.stage_js_verifier, self.stage_gate]
        for i, fn in enumerate(order, 1):
            try:
                fn(i)
            except Exception as exc:  # noqa: BLE001 - a stage failure must be recorded, not crash the run
                self.record(i, fn.__name__.replace("stage_", ""), False, f"error: {exc.__class__.__name__}: {exc}")
        report = self.stage_report(self.TOTAL)
        self.con.rule()
        passed = sum(1 for s in self.stages if s["result"] == "PASS")
        sys.stdout.write(f" END-TO-END {self.con.verdict(report['status'])}  {passed} stages passed, "
                         f"{sum(1 for s in self.stages if s['result'] == 'SKIP')} skipped, {sum(1 for s in self.stages if s['result'] == 'FAIL')} failed\n")
        self.con.rule()
        return report


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="run_end_to_end", description="the complete Legal Execution Engine experience in one command")
    p.add_argument("--package", default=HERE)
    p.add_argument("--report-dir", help="default: <package>/work")
    p.add_argument("--skip-gate", action="store_true", help="skip the release gate stage")
    p.add_argument("--no-tui", action="store_true", help="do not offer the terminal UI at the end")
    p.add_argument("--quiet", action="store_true", help="stage lines and result only")
    p.add_argument("--no-color", action="store_true")
    args = p.parse_args(argv)
    enforce_offline()
    pkg = os.path.abspath(args.package)
    report_dir = os.path.abspath(args.report_dir) if args.report_dir else os.path.join(pkg, "work")
    tty = sys.stdout.isatty()
    color = tty and not args.no_color and os.environ.get("NO_COLOR") is None
    if os.name == "nt" and color:
        try:
            import lee_tui
            color = lee_tui._enable_windows_vt()
        except Exception:  # noqa: BLE001
            color = False
    unicode_ok = "utf" in (sys.stdout.encoding or "ascii").lower()
    try:
        sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    con = Console(quiet=args.quiet, color=color, unicode_ok=unicode_ok)
    report = EndToEnd(pkg, con, report_dir, args.skip_gate).run()
    if report["status"] == "COMPLETE" and not args.no_tui and tty and sys.stdin.isatty():
        try:
            answer = input("Open the terminal UI now? [Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer in ("", "y", "yes"):
            import lee_tui
            return lee_tui.main(["--package", pkg])
    return 0 if report["status"] == "COMPLETE" else 1


if __name__ == "__main__":
    sys.exit(main())
