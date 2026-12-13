#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
The input/output algorithm of the Legal Execution Engine.

    INPUT  (one request document: proposition + facts + jurisdiction + time +
            candidate rules, against a registry of verified authority, under an
            explicit execution context)
      |
    ALGORITHM  1 ground -> 2 verify -> 3 decompose -> 4 decide -> 5 observe -> 6 receipt
      |
    OUTPUT (one response document: verdict + failure codes + receipt + digests)

The algorithm is a pure function.  The same request bytes always produce the
same response digest, on any machine, offline.  Nothing is read from the
clock, the network or the environment.

    python lee_io.py request.json                     # response to stdout (pretty)
    python lee_io.py request.json -o response.json    # response to a file
    python lee_io.py - < request.json > response.json # stdin / stdout
    python lee_io.py requests.jsonl --jsonl -o responses.jsonl   # one request per line
    python lee_io.py --schema                          # the request/response schema
    python lee_io.py --examples DIR                    # write example requests
    python lee_io.py --selftest

Exit codes: 0 response produced (status OK), 3 response produced with status
INPUT_ERROR (single-request mode; a JSONL batch always exits 0 and reports per
line), 2 the input could not be read or is not JSON.

Request kinds: DETERMINATION, INSTRUMENT_VALIDATION, CHALLENGE, REPLAY, MUTATION_TEST.
Any component may be given inline ("matter": {...}) or by reference to a JSON
file ("matter_ref": "fixtures/matter.json", relative to --base or the request
file's directory).  Referenced files are digested into the response so the
output records exactly which inputs it answers.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import unittest
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import legal_execution_engine as lee  # noqa: E402

ALGORITHM_VERSION = "io/1"
KINDS = ("DETERMINATION", "INSTRUMENT_VALIDATION", "CHALLENGE", "REPLAY", "MUTATION_TEST")
COMPONENTS = {
    "DETERMINATION": (("registry", True), ("matter", True), ("context", True)),
    "INSTRUMENT_VALIDATION": (("registry", True), ("instrument", True), ("context", True)),
    "CHALLENGE": (("registry", True), ("matter", True), ("context", True), ("challenge", True), ("prior_receipt", False)),
    "REPLAY": (("registry", True), ("matter", True), ("context", True), ("expected_receipt", True)),
    "MUTATION_TEST": (("registry", True), ("matter", True), ("context", True), ("mutations", False)),
}
STAGES = ("ground", "verify", "decompose", "decide", "observe", "receipt")


class RequestError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Input resolution
# ---------------------------------------------------------------------------
def _load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def resolve_request(req: Dict[str, Any], base_dir: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Returns (resolved request with every component inline, provenance of
    referenced files).  A component is given either inline or as <name>_ref."""
    if not isinstance(req, dict):
        raise RequestError("request must be a JSON object")
    kind = req.get("kind")
    if kind not in KINDS:
        raise RequestError(f"kind must be one of {list(KINDS)}, got {kind!r}")
    rid = req.get("request_id")
    if not isinstance(rid, str) or not rid:
        raise RequestError("request_id must be a non-empty string")
    out: Dict[str, Any] = {"request_id": rid, "kind": kind}
    prov: Dict[str, Any] = {}
    for name, required in COMPONENTS[kind]:
        inline, ref = req.get(name), req.get(name + "_ref")
        if inline is not None and ref is not None:
            raise RequestError(f"give {name} inline or as {name}_ref, not both")
        if inline is not None:
            out[name] = copy.deepcopy(inline)
        elif ref is not None:
            if not isinstance(ref, str) or not ref:
                raise RequestError(f"{name}_ref must be a path")
            path = ref if os.path.isabs(ref) else os.path.join(base_dir, ref)
            try:
                obj = _load_json(path)
            except (OSError, ValueError) as exc:
                raise RequestError(f"{name}_ref {ref!r}: {exc}") from exc
            out[name] = obj
            prov[name] = {"ref": ref, "digest": lee.digest(obj)}
        elif required:
            raise RequestError(f"{name} is required for kind {kind} (inline or {name}_ref)")
    for opt in ("jurisdiction", "include_state", "include_receipts", "intended_verdict"):
        if opt in req:
            out[opt] = copy.deepcopy(req[opt])
    if "context" in out and isinstance(out["context"], dict) and "committed_at" not in out["context"]:
        raise RequestError("context.committed_at is required: the algorithm never reads the clock")
    return out, prov


# ---------------------------------------------------------------------------
# The algorithm
# ---------------------------------------------------------------------------
def algorithm_trace(receipt: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Six-stage account of a determination, read back from the receipt."""
    auth = receipt["legal_authorities"]
    facts = receipt["fact_receipts"]
    rules = receipt["rules"]
    n_el = sum(len(r["elements"]) for r in rules)
    n_ex = sum(len(r["exceptions"]) for r in rules)
    verified_a = sum(1 for a in auth if a["authority_status"] == "VERIFIED")
    verified_f = sum(1 for f in facts if f["status"] == "VERIFIED")
    res = receipt["resolution"]
    return [
        {"stage": 1, "name": "ground", "detail": f"{len(facts)} facts normalized; jurisdiction {receipt['jurisdiction']}; legally relevant time {receipt['legally_relevant_time']}; gating failures {res['gating_failures'] or 'none'}"},
        {"stage": 2, "name": "verify", "detail": f"{verified_a}/{len(auth)} authorities VERIFIED (text digest, jurisdiction, chain to root, operative at time); {verified_f}/{len(facts)} facts VERIFIED against evidence"},
        {"stage": 3, "name": "decompose", "detail": f"{len(rules)} rule(s), {n_el} element(s), {n_ex} exception(s); results " + ", ".join(f"{r['rule_id']}={r['result']}" for r in rules)},
        {"stage": 4, "name": "decide", "detail": f"basis {res['basis']['kind']} {res['basis']['rule_ids'] or ''}; precedence {res['precedence_policy']}; dispositions " + (", ".join(f"{d['rule_id']}={d['disposition']}" for d in res["dispositions"]) or "none")},
        {"stage": 5, "name": "observe", "detail": f"independent re-derivation -> {receipt['observation']['recomputed_verdict']} ({'agrees' if receipt['observation']['agrees'] else 'disagrees'})"},
        {"stage": 6, "name": "receipt", "detail": f"verdict {receipt['verdict']}; failure codes {receipt['failure_codes'] or 'none'}; receipt_digest {receipt['receipt_digest']}"},
    ]


def instrument_trace(receipt: Dict[str, Any]) -> List[Dict[str, Any]]:
    cl = receipt["clause_validation_results"]
    return [
        {"stage": 1, "name": "ground", "detail": f"instrument {receipt['instrument_id']} v{receipt['document_version']}; governing {receipt['governing_jurisdiction']}; relevant {receipt['relevant_jurisdictions']}; validation time {receipt['validation_time']}"},
        {"stage": 2, "name": "verify", "detail": f"{len(receipt['authorities_examined'])} authorities examined; " + ", ".join(f"{a['authority_id']}={a['status']}" for a in receipt["authorities_examined"])},
        {"stage": 3, "name": "decompose", "detail": f"{len(cl)} clauses: " + ", ".join(f"{c['clause_id']}={c['result']}" for c in cl)},
        {"stage": 4, "name": "decide", "detail": f"whole-document issues {[i['category'] for i in receipt['whole_document_validation']['issues']] or 'none'}; governing law {receipt['governing_law_analysis']['choice_effective']}; overriding rules {len(receipt['overriding_mandatory_rules'])}"},
        {"stage": 5, "name": "observe", "detail": f"execution {receipt['execution_status']}: " + ", ".join(f"{q['requirement']}={q['result']}" for q in receipt["execution_requirements"]["requirements"])},
        {"stage": 6, "name": "receipt", "detail": f"text {receipt['text_status']}; final {receipt['final_status']}; receipt_digest {receipt['receipt_digest']}"},
    ]


def run_request(request: Dict[str, Any], base_dir: str = ".") -> Dict[str, Any]:
    """INPUT -> OUTPUT.  Never raises for content problems: a malformed request
    yields status INPUT_ERROR with the reason, so a batch never stops."""
    response: Dict[str, Any] = {"response_type": "LEE_RESPONSE", "algorithm": ALGORITHM_VERSION,
                                "engine_version": lee.ENGINE_VERSION, "model_version": lee.MODEL_VERSION,
                                "request_id": request.get("request_id") if isinstance(request, dict) else None,
                                "kind": request.get("kind") if isinstance(request, dict) else None,
                                "status": "OK", "inputs": {}, "result": None, "algorithm_trace": [], "error": None}
    try:
        req, prov = resolve_request(request, base_dir)
        response["request_digest"] = lee.digest(req)
        response["inputs"] = {name: lee.digest(req[name]) for name, _ in COMPONENTS[req["kind"]] if name in req}
        response["inputs_referenced"] = prov
        kind = req["kind"]
        if kind == "DETERMINATION":
            rc = lee.determine(req["matter"], req["registry"], req["context"])
            response["result"] = {"verdict": rc["verdict"], "failure_codes": rc["failure_codes"],
                                  "basis": rc["resolution"]["basis"], "receipt_digest": rc["receipt_digest"], "receipt": rc}
            response["algorithm_trace"] = algorithm_trace(rc)
        elif kind == "INSTRUMENT_VALIDATION":
            rc = lee.validate_instrument_fully(req["instrument"], req["registry"], req["context"], req.get("jurisdiction"))
            response["result"] = {"final_status": rc["final_status"], "execution_status": rc["execution_status"],
                                  "unresolved_issues": rc["unresolved_issues"], "receipt_digest": rc["receipt_digest"], "receipt": rc}
            response["algorithm_trace"] = instrument_trace(rc)
        elif kind == "CHALLENGE":
            out = lee.challenge(req["matter"], req["registry"], req["context"], req["challenge"], req.get("prior_receipt"))
            result = {k: v for k, v in out.items() if k not in ("challenged_matter", "challenged_registry")}
            if req.get("include_state"):
                result["challenged_matter"] = out["challenged_matter"]
                result["challenged_registry"] = out["challenged_registry"]
            response["result"] = result
            response["algorithm_trace"] = algorithm_trace(out["post_receipt"])
        elif kind == "REPLAY":
            out = lee.replay(req["matter"], req["registry"], req["context"], req["expected_receipt"])
            result = {k: v for k, v in out.items() if k != "receipt"}
            if req.get("include_receipts"):
                result["receipt"] = out["receipt"]
            response["result"] = result
            response["algorithm_trace"] = algorithm_trace(out["receipt"])
        elif kind == "MUTATION_TEST":
            out = lee.mutation_test(req["matter"], req["registry"], req["context"], req.get("mutations"))
            response["result"] = out
            response["algorithm_trace"] = [{"stage": 0, "name": "mutation_test", "detail": f"{out['status']}: material {out['material_detected']}/{out['material_count']} detected, controls {out['control_stable']}/{out['control_count']} stable"}]
    except (RequestError, lee.EngineInputError) as exc:
        response["status"] = "INPUT_ERROR"
        response["error"] = {"type": exc.__class__.__name__, "message": str(exc)}
    response["response_digest"] = lee.digest(response)
    return response


def verify_response(response: Dict[str, Any]) -> bool:
    body = {k: v for k, v in response.items() if k != "response_digest"}
    return lee.digest(body) == response.get("response_digest")


# ---------------------------------------------------------------------------
# Schema and examples
# ---------------------------------------------------------------------------
def schema() -> Dict[str, Any]:
    return {
        "algorithm": ALGORITHM_VERSION,
        "request": {
            "request_id": "string, non-empty",
            "kind": list(KINDS),
            "components": {k: [{"name": n, "required": r, "inline": n, "reference": n + "_ref"} for n, r in v] for k, v in COMPONENTS.items()},
            "options": {"jurisdiction": "INSTRUMENT_VALIDATION: validate under another jurisdiction adapter",
                        "include_state": "CHALLENGE: include the challenged matter and registry in the result",
                        "include_receipts": "REPLAY: include the replayed receipt"},
            "matter": {"matter_id": "identifier", "proposition": {"act": "string", "question": "string", "...": "any canonical value"},
                       "jurisdiction": "identifier present in registry.jurisdictions", "legally_relevant_time": "ISO-8601 date or date-time",
                       "foreign_elements": ["string"], "conflict_of_laws_resolution": "null | {applicable_jurisdiction, authority_id, bound_content_digest, basis}",
                       "facts": [{"fact_id": "identifier", "description": "string", "value": "bool | int | string | list of those",
                                  "epistemic_status": list(lee.FACT_STATUSES), "evidence_id": "identifier | null", "evidence_digest": "sha256:... | null", "observed_at": "time | null"}],
                       "rules": [{"rule_id": "identifier", "rule_type": list(lee.RULE_TYPES), "authority_id": "identifier", "bound_content_digest": "sha256 of the authority text identity (see legal_execution_engine.authority_text_digest)",
                                  "description": "string", "elements": [{"element_id": "identifier", "description": "string", "fact_id": "identifier", "operator": list(lee.OPERATORS), "value": "required except for IS_TRUE / IS_FALSE / PRESENT"}],
                                  "exceptions": [{"exception_id": "identifier", "authority_id": "identifier", "bound_content_digest": "sha256", "description": "string", "elements": ["as above"]}],
                                  "overrides": ["rule_id"], "subject_to": ["rule_id"]}]},
            "registry": "see fixtures/registry.json: registry_id, provenance_class, jurisdictions{code: {name, hierarchy[], root_authority, residual_liberty_authority, precedence_policy, contract_law}}, authorities{id: {authority_id, authority_type, jurisdiction, level, citation, section, content, holding, official_source_location, retrieved_at, effective_from, effective_until, lifecycle_status, parent_authority}}, evidence{id: {evidence_id, description, source_location, content, recorded_at}}",
            "context": {"observer_identity": "string", "committed_at": "ISO-8601 (explicit; the algorithm never reads the clock)", "operator": "string | null"},
            "instrument": "see fixtures/instrument.json",
            "challenge": {"challenge_id": "identifier", "challenge_class": list(lee.CHALLENGE_CLASSES), "assertion": "string", "operations": "list of operations (see legal_execution_engine.apply_operations)"},
        },
        "response": {
            "response_type": "LEE_RESPONSE", "algorithm": ALGORITHM_VERSION, "engine_version": "string", "request_id": "echo", "kind": "echo",
            "request_digest": "sha256 of the fully resolved request", "inputs": {"component": "sha256"}, "inputs_referenced": {"component": {"ref": "path", "digest": "sha256"}},
            "status": ["OK", "INPUT_ERROR"], "error": "null | {type, message}",
            "result": {"DETERMINATION": {"verdict": list(lee.VERDICTS), "failure_codes": "list", "basis": "object", "receipt_digest": "sha256", "receipt": "LEGAL_DETERMINATION_RECEIPT"},
                       "INSTRUMENT_VALIDATION": {"final_status": list(lee.DOC_STATUSES), "execution_status": list(lee.EXECUTION_STATUSES), "receipt": "INSTRUMENT_VALIDATION_RECEIPT"},
                       "CHALLENGE": "challenge outcome with prior/post verdicts and digests and the post receipt",
                       "REPLAY": "identical, stored_receipt_valid, original_digest, replay_digest, verdict",
                       "MUTATION_TEST": "mutation report"},
            "algorithm_trace": [{"stage": "1..6", "name": list(STAGES), "detail": "string"}],
            "response_digest": "sha256 of the response body; identical requests give identical digests",
        },
    }


def example_requests() -> Dict[str, Dict[str, Any]]:
    reg = lee.build_fixture_registry()
    chs = lee.build_demo_challenges(reg)
    ctx = lee.build_demo_context()
    matter = lee.build_demo_matter(reg)
    expected = lee.determine(matter, reg, ctx)
    return {
        "determination": {"request_id": "REQ-DET-001", "kind": "DETERMINATION", "registry_ref": "../fixtures/registry.json",
                          "matter_ref": "../fixtures/matter.json", "context_ref": "../fixtures/context.json"},
        "determination_inline": {"request_id": "REQ-DET-002", "kind": "DETERMINATION", "registry": reg, "matter": matter, "context": ctx},
        "instrument": {"request_id": "REQ-INS-001", "kind": "INSTRUMENT_VALIDATION", "registry_ref": "../fixtures/registry.json",
                       "instrument_ref": "../fixtures/instrument.json", "context_ref": "../fixtures/context.json"},
        "instrument_other_jurisdiction": {"request_id": "REQ-INS-002", "kind": "INSTRUMENT_VALIDATION", "registry_ref": "../fixtures/registry.json",
                                          "instrument_ref": "../fixtures/instrument.json", "context_ref": "../fixtures/context.json", "jurisdiction": "ZY-DEMO"},
        "challenge": {"request_id": "REQ-CHA-001", "kind": "CHALLENGE", "registry_ref": "../fixtures/registry.json", "matter_ref": "../fixtures/matter.json",
                      "context_ref": "../fixtures/context.json", "challenge": chs["establish_safeguard"]},
        "replay": {"request_id": "REQ-REP-001", "kind": "REPLAY", "registry_ref": "../fixtures/registry.json", "matter_ref": "../fixtures/matter.json",
                   "context_ref": "../fixtures/context.json", "expected_receipt": expected},
        "mutation": {"request_id": "REQ-MUT-001", "kind": "MUTATION_TEST", "registry_ref": "../fixtures/registry.json", "matter_ref": "../fixtures/matter.json",
                     "context_ref": "../fixtures/context.json"},
        "malformed": {"request_id": "REQ-BAD-001", "kind": "DETERMINATION", "registry_ref": "../fixtures/registry.json",
                      "matter": {"matter_id": "M-BAD", "proposition": {"act": "x", "question": "y"}, "jurisdiction": "ZZ-DEMO",
                                 "legally_relevant_time": "not a date", "facts": [], "rules": []},
                      "context_ref": "../fixtures/context.json"},
    }


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------
class IOTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ex = example_requests()
        self.reg = lee.build_fixture_registry()

    def test_determination_is_deterministic(self) -> None:
        r1 = run_request(self.ex["determination_inline"])
        r2 = run_request(self.ex["determination_inline"])
        self.assertEqual(r1["status"], "OK")
        self.assertEqual(r1["result"]["verdict"], "UNKNOWN")
        self.assertEqual(r1["response_digest"], r2["response_digest"])
        self.assertTrue(verify_response(r1))
        self.assertEqual([s["name"] for s in r1["algorithm_trace"]], list(STAGES))

    def test_references_resolve_and_are_digested(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "fixtures"))
            for name, obj in (("registry", self.reg), ("matter", lee.build_demo_matter(self.reg)), ("context", lee.build_demo_context()),
                              ("instrument", lee.build_demo_instrument(self.reg))):
                with open(os.path.join(d, "fixtures", name + ".json"), "w") as fh:
                    json.dump(obj, fh)
            os.makedirs(os.path.join(d, "examples"))
            r = run_request(self.ex["determination"], os.path.join(d, "examples"))
            self.assertEqual(r["status"], "OK", r["error"])
            self.assertEqual(set(r["inputs_referenced"]), {"registry", "matter", "context"})
            self.assertEqual(r["inputs"]["registry"], lee.digest(self.reg))
            inline = run_request(self.ex["determination_inline"])
            self.assertEqual(r["result"]["receipt_digest"], inline["result"]["receipt_digest"])
            r = run_request(self.ex["instrument_other_jurisdiction"], os.path.join(d, "examples"))
            self.assertEqual(r["result"]["final_status"], "LEGAL_CONFLICT_FOUND")
            self.assertEqual(r["result"]["receipt"]["governing_jurisdiction"], "ZY-DEMO")
            r = run_request(self.ex["challenge"], os.path.join(d, "examples"))
            self.assertEqual((r["result"]["prior_verdict"], r["result"]["post_verdict"]), ("UNKNOWN", "LEGAL"))
            self.assertNotIn("challenged_matter", r["result"])
            r = run_request(dict(self.ex["challenge"], include_state=True), os.path.join(d, "examples"))
            self.assertIn("challenged_matter", r["result"])
            r = run_request(self.ex["replay"], os.path.join(d, "examples"))
            self.assertTrue(r["result"]["identical"])
            r = run_request(self.ex["mutation"], os.path.join(d, "examples"))
            self.assertEqual(r["result"]["status"], "PASS")
            r = run_request(self.ex["malformed"], os.path.join(d, "examples"))
            self.assertEqual(r["status"], "INPUT_ERROR")
            self.assertIn("legally_relevant_time", r["error"]["message"])
            self.assertTrue(verify_response(r))

    def test_request_errors_never_raise(self) -> None:
        for bad in ("not an object", {}, {"request_id": "x", "kind": "NOPE"}, {"request_id": "", "kind": "DETERMINATION"},
                    {"request_id": "x", "kind": "DETERMINATION"},
                    {"request_id": "x", "kind": "DETERMINATION", "registry": self.reg, "matter": lee.build_demo_matter(self.reg), "context": {"observer_identity": "o"}},
                    {"request_id": "x", "kind": "DETERMINATION", "registry": self.reg, "registry_ref": "a", "matter": {}, "context": {}},
                    {"request_id": "x", "kind": "DETERMINATION", "registry_ref": "/nonexistent/registry.json", "matter": {}, "context": {}}):
            r = run_request(bad)  # type: ignore[arg-type]
            self.assertEqual(r["status"], "INPUT_ERROR")
            self.assertTrue(verify_response(r))

    def test_cli_roundtrip(self) -> None:
        import tempfile
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            req = os.path.join(d, "req.json")
            with open(req, "w") as fh:
                json.dump(self.ex["determination_inline"], fh)
            out = os.path.join(d, "resp.json")
            p = subprocess.run([sys.executable, os.path.abspath(__file__), req, "-o", out], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(out) as fh:
                resp = json.load(fh)
            self.assertEqual(resp["result"]["verdict"], "UNKNOWN")
            p2 = subprocess.run([sys.executable, os.path.abspath(__file__), "-"], input=json.dumps(self.ex["determination_inline"]), capture_output=True, text=True)
            self.assertEqual(json.loads(p2.stdout)["response_digest"], resp["response_digest"])
            lines = "\n".join(json.dumps(self.ex[k]) for k in ("determination_inline", "determination_inline")) + "\n"
            p3 = subprocess.run([sys.executable, os.path.abspath(__file__), "-", "--jsonl"], input=lines, capture_output=True, text=True)
            outs = [json.loads(ln) for ln in p3.stdout.splitlines() if ln.strip()]
            self.assertEqual(len(outs), 2)
            self.assertEqual(outs[0]["response_digest"], outs[1]["response_digest"])
            p4 = subprocess.run([sys.executable, os.path.abspath(__file__), "-"], input="{not json", capture_output=True, text=True)
            self.assertEqual(p4.returncode, 2)


def run_selftest(verbosity: int = 1) -> bool:
    suite = unittest.TestLoader().loadTestsFromTestCase(IOTests)
    return unittest.TextTestRunner(verbosity=verbosity).run(suite).wasSuccessful()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _emit(obj: Any, pretty: bool) -> str:
    if pretty:
        return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    return lee.canonical_json(obj) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="lee_io", description="INPUT -> ALGORITHM -> OUTPUT for the Legal Execution Engine")
    p.add_argument("input", nargs="?", help="request JSON file, or - for stdin")
    p.add_argument("-o", "--output", help="response file (default stdout)")
    p.add_argument("--jsonl", action="store_true", help="one request per input line, one response per output line (canonical JSON)")
    p.add_argument("--base", help="directory for *_ref paths (default: the request file's directory, or . for stdin)")
    p.add_argument("--compact", action="store_true", help="canonical single-line output instead of pretty JSON")
    p.add_argument("--schema", action="store_true", help="print the request/response schema and exit")
    p.add_argument("--examples", metavar="DIR", help="write example requests into DIR and exit")
    p.add_argument("--selftest", action="store_true")
    args = p.parse_args(argv)
    if args.selftest:
        return 0 if run_selftest(2) else 1
    if args.schema:
        sys.stdout.write(_emit(schema(), True))
        return 0
    if args.examples:
        os.makedirs(args.examples, exist_ok=True)
        for name, req in example_requests().items():
            with open(os.path.join(args.examples, f"{name}.json"), "w", encoding="ascii") as fh:
                fh.write(_emit(req, True))
        sys.stdout.write(f"example requests written to {args.examples}\n")
        return 0
    if not args.input:
        p.print_usage()
        return 2
    rc = 0
    try:
        if args.input == "-":
            raw = sys.stdin.read()
            base = args.base or "."
        else:
            with open(args.input, "r", encoding="utf-8") as fh:
                raw = fh.read()
            base = args.base or os.path.dirname(os.path.abspath(args.input))
        if args.jsonl:
            outs = []
            for n, line in enumerate(raw.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    req = json.loads(line)
                except ValueError as exc:
                    outs.append({"response_type": "LEE_RESPONSE", "algorithm": ALGORITHM_VERSION, "line": n, "status": "INPUT_ERROR",
                                 "error": {"type": "JSONDecodeError", "message": str(exc)}})
                    continue
                outs.append(run_request(req, base))
            text = "".join(lee.canonical_json(o) + "\n" for o in outs)
        else:
            try:
                req = json.loads(raw)
            except ValueError as exc:
                sys.stderr.write(f"input error: not valid JSON: {exc}\n")
                return 2
            resp = run_request(req, base)
            text = _emit(resp, not args.compact)
            if resp["status"] != "OK":
                sys.stderr.write(f"{resp['status']}: {resp['error']['message']}\n")
                rc = 3
        if args.output and args.output != "-":
            d = os.path.dirname(os.path.abspath(args.output))
            os.makedirs(d, exist_ok=True)
            tmp = args.output + ".tmp"
            with open(tmp, "w", encoding="ascii") as fh:
                fh.write(text)
            os.replace(tmp, args.output)
        else:
            sys.stdout.write(text)
        return rc
    except OSError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
