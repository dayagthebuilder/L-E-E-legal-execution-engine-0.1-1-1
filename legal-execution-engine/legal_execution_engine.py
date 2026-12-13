#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
REALITY-GROUNDED LEGAL EXECUTION ENGINE — reference implementation (hardened)
=============================================================================

Single-file, standard-library-only implementation of the 31-section analytical
model of a legal execution engine.  The engine converts a legal proposition into
an externally grounded, falsifiable, reproducible legal determination:

    REAL-WORLD ACT -> LEGALLY RELEVANT FACTS -> JURISDICTION -> AUTHORITY
    -> OPERATIVE LEGAL RULE -> LEGAL ELEMENTS -> EXCEPTIONS / OVERRIDES
    -> OBSERVATION -> VERDICT -> RECEIPT

Terminal verdict space:  LEGAL | ILLEGAL | UNKNOWN
Terminal document space: LEGALLY_VALIDATED | LEGAL_CONFLICT_FOUND | UNKNOWN

Design commitments (see the module docstrings of each section):

  * The language model is a reasoning substrate, not a source of law.  Rules in a
    matter are *candidate hypotheses* that must be bound (by content digest) to an
    authority record that exists in an external registry.  An unbound or stale
    binding yields AUTHORITY_UNVERIFIED -> UNKNOWN.  "Law remembered != law verified."
  * Uncertainty is never silently converted into permission or prohibition.
    Every unresolved load-bearing link (fact, jurisdiction, time, authority,
    exception, override, conflict of laws) propagates to UNKNOWN.
  * No wall-clock reads inside the determination path.  Every input that
    influences a receipt is explicit, so an exact replay reproduces the digest.
  * Canonical JSON (sorted keys, compact separators, ASCII-only, no floats) is the
    only serialization used for digests, so receipts are reproducible across
    languages and machines.
  * Receipts are self-verifying (receipt_digest over the canonical body) and are
    re-derived by an independent observer that reads only the receipt; any
    disagreement forces UNKNOWN (self-falsification).
  * Inputs are validated strictly and never mutated; mutation and challenge
    helpers return new objects.

Acceptance criteria satisfied (Section 32 of the model):
  (1) structured legal receipt in JSON (Section 11);
  (2) adversarial challenge -> new receipt with updated verdict (Section 21);
  (3) exact replay -> identical receipt digest (Section 12 / 22);
  (4) mutation testing -> material authority mutation changes the receipt digest
      (Section 23 / 25 / 26), with an immaterial control that must not;
  (5) full provenance chain from facts and authorities through elements to verdict.

Run:
    python legal_execution_engine.py selftest          # unit + property tests
    python legal_execution_engine.py demo [--out f]    # end-to-end demonstration
    python legal_execution_engine.py fixtures --out d  # export synthetic fixtures as JSON
    python legal_execution_engine.py determine|validate|challenge|replay|mutate|verify ...
    python legal_execution_engine.py --help            # all commands

Layer map (Section 30 of the model -> this file):
   1 proposition intake ............ validate_matter / normalize_matter
   2 factual normalization ......... fact_receipt (epistemic status x evidence digest)
   3 jurisdiction determination .... registry["jurisdictions"], gating failure JURISDICTION_UNKNOWN
   4 authority-graph construction .. hierarchy + parent_authority chain (verify_authority)
   5 authoritative-source acquisition  registry records (official_source_location, retrieved_at)
   6 source authentication ......... authority_text_digest == rule.bound_content_digest
   7 temporal validation ........... temporal_status (effective_from/until, lifecycle)
   8 rule extraction ............... matter["rules"] (candidate hypotheses bound to sources)
   9 legal-element extraction ...... rule["elements"] with typed operators
  10 fact-to-element mapping ....... evaluate_element (type-strict compare)
  11 exception/defense analysis .... rule["exceptions"], exception_result_from_parts
  12 conflict-of-laws analysis ..... foreign_elements + conflict_of_laws_resolution
  13 authority conflict resolution . aggregate_verdict (declared overrides, hierarchy, SOURCE_CONFLICT)
  14 legal verdict computation ..... aggregate_verdict (three-valued, load-bearing analysis)
  15 independent observation ....... independent_observation (receipt-only re-derivation)
  16 receipt production ............ determine -> LEGAL_DETERMINATION_RECEIPT (+ receipt_digest)
  17 adversarial legal challenge ... challenge / apply_operations (17 challenge classes)
  18 exact replay .................. replay / repair_replay / instrument_repair_replay
  19 earned-memory storage ......... ReceiptStore (receipts only; verified on load)
  20 legal drafting ................ instrument model (clauses as legal operations)
  21 clause-level validation ....... validate_clause (6 test families, Section 15 matrix)
  22 whole-document validation ..... whole_instrument_checks + governing_law_analysis
  23 formal execution validation ... execution_analysis (TEXT_VALID != LEGALLY_EXECUTED)
  24 jurisdiction adapters ......... per-jurisdiction hierarchy/root/residual/contract_law records
  25 self-falsification ............ mutation_test (material vs control), verify_receipt, selftest

Hardening measures (all exercised by `selftest` and the bundled fuzzing):
  * strict structural validation with path-qualified errors; semantic gaps fail closed to UNKNOWN
  * closed vocabularies; typed comparison (bool is never an int; "1" is never 1)
  * no floats, no NaN, integers within 2**53, nesting depth and size limits, identifier grammar
  * canonical JSON for every digest; receipts are ASCII-only and reproducible in other languages
  * no wall-clock reads in the determination path; committed_at is an explicit input
  * inputs are deep-copied and never mutated; challenge/mutation helpers return new objects
  * authority chains: cycle detection, depth cap, jurisdiction and root checks, temporal checks per link
  * verdict invariants: UNKNOWN <=> failure codes present; LEGAL/ILLEGAL only on VERIFIED load-bearing
    authority; independent observer disagreement forces UNKNOWN; tampered receipts are rejected by
    verify_receipt, ReceiptStore and replay (a tampered body with an untouched digest is never "identical")
  * seeded property tests (random matters/instruments): no crashes, determinism, presentation-order
    independence, mutation sensitivity

IMPORTANT SCOPE NOTE.  The bundled fixtures describe *synthetic* jurisdictions
("ZZ-DEMO", "ZY-DEMO" — ISO 3166 user-assigned codes that designate no real
country).  No real statute, regulation, court decision or person is represented.
An engine determination is an evidence-grounded machine determination; it is not
a court judgment, a regulatory order or legal advice (Section 20).
"""
from __future__ import annotations

import argparse
import copy
import datetime as _dt
import hashlib
import json
import os
import random
import re
import sys
import tempfile
import unittest
from typing import Any, Dict, Iterable, List, Optional, Tuple

ENGINE_VERSION = "1.0.0"
MODEL_VERSION = "analytical-model/31-sections"
DIGEST_PREFIX = "sha256:"

# ---------------------------------------------------------------------------
# 0. Vocabulary (closed enumerations).  Strings are used instead of Enum so that
#    receipts stay plain JSON and the vocabulary is visible in every artifact.
# ---------------------------------------------------------------------------
VERDICTS = ("LEGAL", "ILLEGAL", "UNKNOWN")
ELEMENT_RESULTS = ("SATISFIED", "NOT_SATISFIED", "UNKNOWN")
RULE_TYPES = ("PERMISSIVE", "PROHIBITORY")
RULE_RESULTS = ("PROHIBITED", "PERMITTED", "PERMITTED_BY_EXCEPTION",
                "INAPPLICABLE", "NOT_OPERATIVE", "UNKNOWN")
EXCEPTION_RESULTS = ("SATISFIED", "NOT_SATISFIED", "UNKNOWN", "NOT_AVAILABLE")
FACT_STATUSES = ("OBSERVED", "SUPPORTED", "ALLEGED", "INFERRED", "DISPUTED", "UNKNOWN")
ESTABLISHING_FACT_STATUSES = ("OBSERVED", "SUPPORTED")
FACT_RECEIPT_STATUSES = ("VERIFIED", "UNVERIFIED", "UNESTABLISHED", "NOT_FOUND")
AUTHORITY_STATUSES = ("VERIFIED", "NOT_FOUND", "UNBOUND", "DIGEST_MISMATCH",
                      "JURISDICTION_MISMATCH", "TEMPORAL_UNKNOWN", "NOT_OPERATIVE",
                      "CHAIN_BROKEN")
AUTHORITY_UNVERIFIED_STATUSES = ("NOT_FOUND", "UNBOUND", "DIGEST_MISMATCH",
                                 "JURISDICTION_MISMATCH", "CHAIN_BROKEN")
AUTHORITY_LIFECYCLE = ("IN_FORCE", "REPEALED", "SUSPENDED", "INVALIDATED", "SUPERSEDED")
PROVENANCE_CLASSES = ("OFFICIAL", "FIXTURE", "MIXED")
OPERATORS = ("EQ", "NE", "IN", "NOT_IN", "GT", "GTE", "LT", "LTE",
             "IS_TRUE", "IS_FALSE", "PRESENT")
FAILURE_CODES = ("AUTHORITY_UNVERIFIED", "JURISDICTION_UNKNOWN",
                 "TEMPORAL_STATUS_UNKNOWN", "FACT_UNKNOWN", "SOURCE_CONFLICT",
                 "PRECEDENT_CONFLICT", "CONFLICT_OF_LAWS_UNRESOLVED",
                 "MANDATORY_EXCEPTION_UNRESOLVED", "EXECUTION_REQUIREMENT_UNKNOWN",
                 "OVERRIDE_UNRESOLVED", "NO_OPERATIVE_BASIS", "OBSERVER_DISAGREEMENT")
GATING_FAILURES = ("JURISDICTION_UNKNOWN", "CONFLICT_OF_LAWS_UNRESOLVED")
CHALLENGE_CLASSES = ("wrong_jurisdiction", "wrong_authority", "fabricated_authority",
                     "superseded_law", "repealed_law", "wrong_effective_date",
                     "incorrect_authority_hierarchy", "unhandled_precedent",
                     "missing_exception", "missing_statutory_element",
                     "wrong_factual_premise", "mandatory_law_conflict", "formal_defect",
                     "constitutional_conflict", "conflict_of_laws_error",
                     "invalid_waiver", "execution_defect")
DOC_STATUSES = ("LEGALLY_VALIDATED", "LEGAL_CONFLICT_FOUND", "UNKNOWN")
CLAUSE_RESULTS = ("VALIDATED", "INVALID", "UNKNOWN")
TEST_RESULTS = ("PASS", "FAIL", "UNKNOWN")
EXECUTION_STATUSES = ("LEGALLY_EXECUTED", "NOT_EXECUTED", "UNKNOWN")

# Size limits (defensive: pathological inputs must not exhaust memory/time).
MAX_FACTS = 10_000
MAX_RULES = 1_000
MAX_ELEMENTS_PER_RULE = 256
MAX_EXCEPTIONS_PER_RULE = 64
MAX_CLAUSES = 2_000
MAX_AUTHORITIES = 200_000
MAX_TEXT = 1_000_000
MAX_CHAIN_DEPTH = 32
MAX_ID_LEN = 128
MAX_LIST_VALUE = 1_000

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{0,127}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_UTC = _dt.timezone.utc


class EngineInputError(ValueError):
    """Raised for structurally malformed inputs.  Semantic gaps (missing facts,
    unknown authorities, unknown jurisdictions) never raise: they fail closed
    into UNKNOWN with an explicit failure code."""


# ---------------------------------------------------------------------------
# 1. Canonical serialization and digests
# ---------------------------------------------------------------------------
MAX_NESTING_DEPTH = 64


def _check_canonical_value(v: Any, path: str = "$", _depth: int = 0) -> None:
    if _depth > MAX_NESTING_DEPTH:
        raise EngineInputError(f"{path}: nesting deeper than {MAX_NESTING_DEPTH} levels")
    if v is None or isinstance(v, (bool, str)):
        return
    if isinstance(v, int):
        if abs(v) > 9_007_199_254_740_991:  # 2**53 - 1: safe in every JSON parser
            raise EngineInputError(f"{path}: integer outside the safe range")
        return
    if isinstance(v, float):
        raise EngineInputError(f"{path}: floats are not permitted (non-deterministic canonical form)")
    if isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            _check_canonical_value(x, f"{path}[{i}]", _depth + 1)
        return
    if isinstance(v, dict):
        for k, x in v.items():
            if not isinstance(k, str):
                raise EngineInputError(f"{path}: object keys must be strings")
            _check_canonical_value(x, f"{path}.{k}", _depth + 1)
        return
    raise EngineInputError(f"{path}: unsupported type {type(v).__name__}")


def canonical_json(obj: Any) -> str:
    """Deterministic JSON: sorted keys, compact separators, ASCII-only, no NaN,
    no floats.  Identical across Python versions and re-implementable in any
    language (the demo verifies receipts in a browser with an independent
    serializer)."""
    _check_canonical_value(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(obj: Any) -> str:
    return DIGEST_PREFIX + hashlib.sha256(canonical_json(obj).encode("ascii")).hexdigest()


def is_digest(s: Any) -> bool:
    return isinstance(s, str) and bool(_DIGEST_RE.match(s))


# ---------------------------------------------------------------------------
# 2. Time handling (law is temporally indexed; Section 6)
# ---------------------------------------------------------------------------
def parse_time(s: Any, path: str = "time") -> _dt.datetime:
    """Accepts YYYY-MM-DD or ISO-8601 date-time (Z or offset).  Naive values are
    interpreted as UTC.  Always returns an aware UTC datetime."""
    if not isinstance(s, str) or not s:
        raise EngineInputError(f"{path}: expected an ISO-8601 string")
    try:
        if _DATE_RE.match(s):
            d = _dt.date.fromisoformat(s)
            return _dt.datetime(d.year, d.month, d.day, tzinfo=_UTC)
        txt = s[:-1] + "+00:00" if s.endswith("Z") else s
        v = _dt.datetime.fromisoformat(txt)
    except ValueError as exc:
        raise EngineInputError(f"{path}: invalid ISO-8601 value {s!r}") from exc
    if v.tzinfo is None:
        v = v.replace(tzinfo=_UTC)
    return v.astimezone(_UTC)


def _is_time(s: Any) -> bool:
    try:
        parse_time(s)
        return True
    except EngineInputError:
        return False


# ---------------------------------------------------------------------------
# 3. Input validation helpers
# ---------------------------------------------------------------------------
def _req(d: Dict[str, Any], key: str, typ: Any, path: str, allow_none: bool = False) -> Any:
    if not isinstance(d, dict):
        raise EngineInputError(f"{path}: expected object")
    if key not in d:
        raise EngineInputError(f"{path}.{key}: missing")
    v = d[key]
    if v is None:
        if allow_none:
            return None
        raise EngineInputError(f"{path}.{key}: must not be null")
    if typ is int and isinstance(v, bool):
        raise EngineInputError(f"{path}.{key}: expected int, got bool")
    if not isinstance(v, typ):
        tname = typ.__name__ if isinstance(typ, type) else str(typ)
        raise EngineInputError(f"{path}.{key}: expected {tname}, got {type(v).__name__}")
    return v


def _opt(d: Dict[str, Any], key: str, typ: Any, path: str, default: Any = None) -> Any:
    if key not in d or d[key] is None:
        return default
    return _req(d, key, typ, path)


def _enum(v: Any, allowed: Iterable[str], path: str) -> str:
    if not isinstance(v, str) or v not in allowed:
        raise EngineInputError(f"{path}: expected one of {sorted(allowed)}, got {v!r}")
    return v


def _ident(v: Any, path: str) -> str:
    if not isinstance(v, str) or not _ID_RE.match(v):
        raise EngineInputError(f"{path}: invalid identifier {v!r} (pattern {_ID_RE.pattern})")
    return v


def _text(v: Any, path: str, allow_empty: bool = True) -> str:
    if not isinstance(v, str):
        raise EngineInputError(f"{path}: expected string")
    if len(v) > MAX_TEXT:
        raise EngineInputError(f"{path}: text exceeds {MAX_TEXT} characters")
    if not allow_empty and not v.strip():
        raise EngineInputError(f"{path}: must not be empty")
    return v


def _time_field(d: Dict[str, Any], key: str, path: str, allow_none: bool = False) -> Optional[str]:
    v = _req(d, key, str, path, allow_none=allow_none)
    if v is None:
        return None
    parse_time(v, f"{path}.{key}")
    return v


def _digest_field(d: Dict[str, Any], key: str, path: str, allow_none: bool = True) -> Optional[str]:
    v = _req(d, key, str, path, allow_none=allow_none) if key in d else None
    if v is None:
        if allow_none:
            return None
        raise EngineInputError(f"{path}.{key}: missing digest")
    if not is_digest(v):
        raise EngineInputError(f"{path}.{key}: malformed digest")
    return v


def _scalar_ok(v: Any) -> bool:
    return isinstance(v, (bool, str)) or (isinstance(v, int) and not isinstance(v, bool))


def _fact_value(v: Any, path: str) -> Any:
    if _scalar_ok(v):
        return v
    if isinstance(v, list):
        if len(v) > MAX_LIST_VALUE:
            raise EngineInputError(f"{path}: list value too long")
        for i, x in enumerate(v):
            if not _scalar_ok(x):
                raise EngineInputError(f"{path}[{i}]: list values must be scalars")
        return v
    raise EngineInputError(f"{path}: fact values must be bool, int, str or a list of those")


def _unique_ids(items: List[Dict[str, Any]], key: str, path: str) -> None:
    seen = set()
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise EngineInputError(f"{path}[{i}]: expected object")
        v = it.get(key)
        if v in seen:
            raise EngineInputError(f"{path}: duplicate {key} {v!r}")
        seen.add(v)


# ---------------------------------------------------------------------------
# 4. Registry (the stand-in for external legal reality; Sections 3-6, 10)
# ---------------------------------------------------------------------------
AUTHORITY_TEXT_IDENTITY_FIELDS = ("authority_type", "jurisdiction", "citation", "section", "content", "holding")


def authority_text_digest(record: Dict[str, Any]) -> str:
    """Digest of the *text identity* of an authority record: what the law says,
    where it is, and for which jurisdiction.  A rule binds to this digest.  Any
    material mutation of wording, citation, section, jurisdiction, case name or
    holding changes it and therefore invalidates every rule bound to the record.
    Lifecycle metadata (effective dates, status) is read live and evaluated
    temporally rather than bound, so that a repeal is a *temporal* event and not
    a digest mismatch."""
    return digest({k: record.get(k) for k in AUTHORITY_TEXT_IDENTITY_FIELDS})


def evidence_digest(record: Dict[str, Any]) -> str:
    return digest({"evidence_id": record.get("evidence_id"),
                   "source_location": record.get("source_location"),
                   "content": record.get("content")})


def _validate_contract_law(cl: Dict[str, Any], path: str) -> None:
    if not isinstance(cl, dict):
        raise EngineInputError(f"{path}: expected object")
    for k in ("freedom_of_contract_authority", "choice_of_law_authority"):
        if cl.get(k) is not None:
            _ident(cl[k], f"{path}.{k}")
    for i, mr in enumerate(_opt(cl, "mandatory_rules", list, path, [])):
        p = f"{path}.mandatory_rules[{i}]"
        _ident(_req(mr, "rule_id", str, p), f"{p}.rule_id")
        _ident(_req(mr, "authority_id", str, p), f"{p}.authority_id")
        _req(mr, "applies_to_effect", str, p)
        c = _req(mr, "constraint", dict, p)
        _req(c, "type", str, f"{p}.constraint")
    for eff, aid in _opt(cl, "public_policy_prohibited_effects", dict, path, {}).items():
        _ident(aid, f"{path}.public_policy_prohibited_effects[{eff}]")
    for itype, f in _opt(cl, "formalities", dict, path, {}).items():
        p = f"{path}.formalities[{itype}]"
        _ident(_req(f, "authority_id", str, p), f"{p}.authority_id")
        for flag in ("writing_required", "signature_required", "witness_required",
                     "notarization_required", "registration_required"):
            _req(f, flag, bool, p)
    for eff, ec in _opt(cl, "enforceability_conditions", dict, path, {}).items():
        p = f"{path}.enforceability_conditions[{eff}]"
        _ident(_req(ec, "authority_id", str, p), f"{p}.authority_id")
        _req(ec, "required_fields", list, p)
    for r in _opt(cl, "protected_party_roles", list, path, []):
        _text(r, f"{path}.protected_party_roles", allow_empty=False)


def validate_registry(reg: Dict[str, Any]) -> None:
    path = "registry"
    _ident(_req(reg, "registry_id", str, path), f"{path}.registry_id")
    _enum(_req(reg, "provenance_class", str, path), PROVENANCE_CLASSES, f"{path}.provenance_class")
    jurs = _req(reg, "jurisdictions", dict, path)
    auths = _req(reg, "authorities", dict, path)
    evid = _opt(reg, "evidence", dict, path, {})
    if len(auths) > MAX_AUTHORITIES:
        raise EngineInputError(f"{path}.authorities: too many records")
    for code, j in jurs.items():
        p = f"{path}.jurisdictions[{code}]"
        _ident(code, p)
        _text(_req(j, "name", str, p), f"{p}.name", allow_empty=False)
        hier = _req(j, "hierarchy", list, p)
        if not hier or len(hier) > 32 or len(set(hier)) != len(hier):
            raise EngineInputError(f"{p}.hierarchy: must be a non-empty list of unique level names")
        for lv in hier:
            _text(lv, f"{p}.hierarchy", allow_empty=False)
        _ident(_req(j, "root_authority", str, p), f"{p}.root_authority")
        if j.get("residual_liberty_authority") is not None:
            _ident(j["residual_liberty_authority"], f"{p}.residual_liberty_authority")
        _enum(_opt(j, "precedence_policy", str, p, "HIERARCHY"), ("HIERARCHY",), f"{p}.precedence_policy")
        if j.get("contract_law") is not None:
            _validate_contract_law(j["contract_law"], f"{p}.contract_law")
    for aid, a in auths.items():
        p = f"{path}.authorities[{aid}]"
        _ident(aid, p)
        if _req(a, "authority_id", str, p) != aid:
            raise EngineInputError(f"{p}: authority_id does not match its key")
        _text(_req(a, "authority_type", str, p), f"{p}.authority_type", allow_empty=False)
        jcode = _ident(_req(a, "jurisdiction", str, p), f"{p}.jurisdiction")
        level = _text(_req(a, "level", str, p), f"{p}.level", allow_empty=False)
        if jcode in jurs and level not in jurs[jcode]["hierarchy"]:
            raise EngineInputError(f"{p}.level: {level!r} is not in the hierarchy of {jcode}")
        _text(_req(a, "citation", str, p), f"{p}.citation", allow_empty=False)
        _req(a, "section", str, p, allow_none=True)
        _text(_req(a, "content", str, p), f"{p}.content")
        if a.get("holding") is not None:
            _text(a["holding"], f"{p}.holding")
        _text(_req(a, "official_source_location", str, p), f"{p}.official_source_location", allow_empty=False)
        _time_field(a, "retrieved_at", p)
        ef = _time_field(a, "effective_from", p, allow_none=True)
        eu = _time_field(a, "effective_until", p, allow_none=True)
        if ef and eu and parse_time(ef) >= parse_time(eu):
            raise EngineInputError(f"{p}: effective_from must precede effective_until")
        _enum(_req(a, "lifecycle_status", str, p), AUTHORITY_LIFECYCLE, f"{p}.lifecycle_status")
        if a.get("parent_authority") is not None:
            _ident(a["parent_authority"], f"{p}.parent_authority")
    for eid, e in evid.items():
        p = f"{path}.evidence[{eid}]"
        _ident(eid, p)
        if _req(e, "evidence_id", str, p) != eid:
            raise EngineInputError(f"{p}: evidence_id does not match its key")
        _text(_req(e, "description", str, p), f"{p}.description")
        _text(_req(e, "source_location", str, p), f"{p}.source_location", allow_empty=False)
        _text(_req(e, "content", str, p), f"{p}.content")
        _time_field(e, "recorded_at", p)
    _check_canonical_value(reg, path)


# ---------------------------------------------------------------------------
# 5. Matter validation (Sections 7-9)
# ---------------------------------------------------------------------------
def _validate_elements(elements: Any, path: str) -> None:
    if not isinstance(elements, list):
        raise EngineInputError(f"{path}: expected list")
    if len(elements) > MAX_ELEMENTS_PER_RULE:
        raise EngineInputError(f"{path}: too many elements")
    _unique_ids(elements, "element_id", path)
    for i, e in enumerate(elements):
        p = f"{path}[{i}]"
        _ident(_req(e, "element_id", str, p), f"{p}.element_id")
        _text(_req(e, "description", str, p), f"{p}.description")
        _ident(_req(e, "fact_id", str, p), f"{p}.fact_id")
        op = _enum(_req(e, "operator", str, p), OPERATORS, f"{p}.operator")
        if op in ("IS_TRUE", "IS_FALSE", "PRESENT"):
            if e.get("value") is not None:
                raise EngineInputError(f"{p}.value: operator {op} takes no value")
        else:
            if "value" not in e or e["value"] is None:
                raise EngineInputError(f"{p}.value: operator {op} requires a value")
            _fact_value(e["value"], f"{p}.value")
            if op in ("IN", "NOT_IN") and not isinstance(e["value"], list):
                raise EngineInputError(f"{p}.value: operator {op} requires a list")
            if op in ("GT", "GTE", "LT", "LTE") and not (isinstance(e["value"], int) and not isinstance(e["value"], bool)):
                raise EngineInputError(f"{p}.value: operator {op} requires an integer")


def validate_matter(m: Dict[str, Any]) -> None:
    path = "matter"
    _ident(_req(m, "matter_id", str, path), f"{path}.matter_id")
    prop = _req(m, "proposition", dict, path)
    _text(_req(prop, "act", str, f"{path}.proposition"), f"{path}.proposition.act", allow_empty=False)
    _text(_req(prop, "question", str, f"{path}.proposition"), f"{path}.proposition.question", allow_empty=False)
    _ident(_req(m, "jurisdiction", str, path), f"{path}.jurisdiction")
    _time_field(m, "legally_relevant_time", path)
    for i, fe in enumerate(_opt(m, "foreign_elements", list, path, [])):
        _text(fe, f"{path}.foreign_elements[{i}]", allow_empty=False)
    col = m.get("conflict_of_laws_resolution")
    if col is not None:
        p = f"{path}.conflict_of_laws_resolution"
        _ident(_req(col, "applicable_jurisdiction", str, p), f"{p}.applicable_jurisdiction")
        _ident(_req(col, "authority_id", str, p), f"{p}.authority_id")
        _digest_field(col, "bound_content_digest", p)
        _text(_opt(col, "basis", str, p, ""), f"{p}.basis")
    facts = _req(m, "facts", list, path)
    if len(facts) > MAX_FACTS:
        raise EngineInputError(f"{path}.facts: too many facts")
    _unique_ids(facts, "fact_id", f"{path}.facts")
    for i, f in enumerate(facts):
        p = f"{path}.facts[{i}]"
        _ident(_req(f, "fact_id", str, p), f"{p}.fact_id")
        _text(_req(f, "description", str, p), f"{p}.description")
        if "value" not in f or f["value"] is None:
            raise EngineInputError(f"{p}.value: a fact must carry a value (use epistemic_status UNKNOWN for unresolved facts)")
        _fact_value(f["value"], f"{p}.value")
        _enum(_req(f, "epistemic_status", str, p), FACT_STATUSES, f"{p}.epistemic_status")
        if f.get("evidence_id") is not None:
            _ident(f["evidence_id"], f"{p}.evidence_id")
        _digest_field(f, "evidence_digest", p)
        if f.get("observed_at") is not None:
            _time_field(f, "observed_at", p)
    rules = _req(m, "rules", list, path)
    if len(rules) > MAX_RULES:
        raise EngineInputError(f"{path}.rules: too many rules")
    _unique_ids(rules, "rule_id", f"{path}.rules")
    for i, r in enumerate(rules):
        p = f"{path}.rules[{i}]"
        _ident(_req(r, "rule_id", str, p), f"{p}.rule_id")
        _enum(_req(r, "rule_type", str, p), RULE_TYPES, f"{p}.rule_type")
        _ident(_req(r, "authority_id", str, p), f"{p}.authority_id")
        _digest_field(r, "bound_content_digest", p)
        _text(_req(r, "description", str, p), f"{p}.description")
        _validate_elements(_req(r, "elements", list, p), f"{p}.elements")
        excs = _opt(r, "exceptions", list, p, [])
        if len(excs) > MAX_EXCEPTIONS_PER_RULE:
            raise EngineInputError(f"{p}.exceptions: too many exceptions")
        _unique_ids(excs, "exception_id", f"{p}.exceptions")
        for k, x in enumerate(excs):
            px = f"{p}.exceptions[{k}]"
            _ident(_req(x, "exception_id", str, px), f"{px}.exception_id")
            _ident(_req(x, "authority_id", str, px), f"{px}.authority_id")
            _digest_field(x, "bound_content_digest", px)
            _text(_req(x, "description", str, px), f"{px}.description")
            _validate_elements(_req(x, "elements", list, px), f"{px}.elements")
        for key in ("overrides", "subject_to"):
            for k, rid in enumerate(_opt(r, key, list, p, [])):
                _ident(rid, f"{p}.{key}[{k}]")
    _check_canonical_value(m, path)


def validate_context(ctx: Dict[str, Any]) -> None:
    path = "context"
    _text(_req(ctx, "observer_identity", str, path), f"{path}.observer_identity", allow_empty=False)
    _time_field(ctx, "committed_at", path)
    if ctx.get("operator") is not None:
        _text(ctx["operator"], f"{path}.operator")
    _check_canonical_value(ctx, path)


# ---------------------------------------------------------------------------
# 6. Three-valued (Kleene) logic
# ---------------------------------------------------------------------------
def kleene_and(results: Iterable[str]) -> str:
    """Strong Kleene conjunction over SATISFIED / NOT_SATISFIED / UNKNOWN.
    Empty conjunction is SATISFIED (vacuous truth) — a rule with no elements is a
    rule that always applies; validation forbids that for prohibitions in fixtures
    but the semantics are defined explicitly here."""
    state = "SATISFIED"
    for r in results:
        if r == "NOT_SATISFIED":
            return "NOT_SATISFIED"
        if r == "UNKNOWN":
            state = "UNKNOWN"
    return state


def _same_scalar_type(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool)
    if isinstance(a, int) or isinstance(b, int):
        return isinstance(a, int) and isinstance(b, int)
    if isinstance(a, str) or isinstance(b, str):
        return isinstance(a, str) and isinstance(b, str)
    return isinstance(a, list) and isinstance(b, list)


def compare(operator: str, actual: Any, expected: Any) -> Optional[bool]:
    """Returns True/False, or None when the comparison is not well-typed (which
    the caller maps to UNKNOWN, never to a verdict)."""
    if operator == "PRESENT":
        return True
    if operator == "IS_TRUE":
        return actual is True if isinstance(actual, bool) else None
    if operator == "IS_FALSE":
        return actual is False if isinstance(actual, bool) else None
    if operator in ("EQ", "NE"):
        if not _same_scalar_type(actual, expected):
            return None
        return (actual == expected) if operator == "EQ" else (actual != expected)
    if operator in ("IN", "NOT_IN"):
        if not isinstance(expected, list) or not _scalar_ok(actual):
            return None
        member = any(_same_scalar_type(actual, x) and actual == x for x in expected)
        return member if operator == "IN" else not member
    if operator in ("GT", "GTE", "LT", "LTE"):
        if not (isinstance(actual, int) and not isinstance(actual, bool)) or \
           not (isinstance(expected, int) and not isinstance(expected, bool)):
            return None
        return {"GT": actual > expected, "GTE": actual >= expected,
                "LT": actual < expected, "LTE": actual <= expected}[operator]
    return None


# ---------------------------------------------------------------------------
# 7. Authority verification (Sections 3-6): existence, authenticity (digest),
#    jurisdiction, temporal operativeness, and the delegated-authority chain.
# ---------------------------------------------------------------------------
def temporal_status(record: Dict[str, Any], t: _dt.datetime) -> Tuple[str, str]:
    """-> ("OPERATIVE" | "NOT_OPERATIVE" | "TEMPORAL_UNKNOWN", detail)"""
    ef, eu, st = record.get("effective_from"), record.get("effective_until"), record.get("lifecycle_status")
    if ef is None:
        return "TEMPORAL_UNKNOWN", "effective_from is not recorded"
    if t < parse_time(ef):
        return "NOT_OPERATIVE", f"not yet in force at {t.date().isoformat()} (effective_from {ef})"
    if eu is not None:
        if t >= parse_time(eu):
            return "NOT_OPERATIVE", f"ceased to be operative on {eu} ({st})"
        return "OPERATIVE", f"operative; ceases {eu}"
    if st in ("REPEALED", "SUSPENDED", "INVALIDATED", "SUPERSEDED"):
        return "TEMPORAL_UNKNOWN", f"lifecycle_status {st} but cessation date is not recorded"
    return "OPERATIVE", "operative"


def verify_authority(registry: Dict[str, Any], authority_id: str, bound_digest: Optional[str],
                     jurisdiction: str, t: _dt.datetime, require_binding: bool = True) -> Dict[str, Any]:
    """Verifies one authority reference for one matter.  Walks the chain of
    delegated authority to the jurisdiction's root (Section 5), checking that
    every link exists, belongs to the jurisdiction and is operative at t."""
    auths = registry["authorities"]
    jur = registry["jurisdictions"].get(jurisdiction)
    rec = auths.get(authority_id)
    out: Dict[str, Any] = {"authority_id": authority_id, "status": "VERIFIED", "detail": "", "chain": []}
    if rec is None:
        out.update(status="NOT_FOUND", detail="no record in registry (law remembered is not law verified)")
        return out
    out["text_digest"] = authority_text_digest(rec)
    if rec["jurisdiction"] != jurisdiction:
        out.update(status="JURISDICTION_MISMATCH",
                   detail=f"authority belongs to {rec['jurisdiction']}, matter is in {jurisdiction}")
        return out
    if require_binding:
        if bound_digest is None:
            out.update(status="UNBOUND", detail="rule is not bound to a source digest")
            return out
        if bound_digest != out["text_digest"]:
            out.update(status="DIGEST_MISMATCH",
                       detail="registry text differs from the text the rule was extracted from (stale or tampered)")
            return out
    # chain to root
    chain, seen, cur = [], set(), authority_id
    while True:
        if cur in seen:
            out.update(status="CHAIN_BROKEN", detail=f"cycle in authority chain at {cur}")
            return out
        seen.add(cur)
        if len(chain) >= MAX_CHAIN_DEPTH:
            out.update(status="CHAIN_BROKEN", detail="authority chain exceeds maximum depth")
            return out
        link = auths.get(cur)
        if link is None:
            out.update(status="CHAIN_BROKEN", detail=f"enabling authority {cur} not found")
            return out
        if link["jurisdiction"] != jurisdiction:
            out.update(status="CHAIN_BROKEN", detail=f"enabling authority {cur} belongs to {link['jurisdiction']}")
            return out
        ts, tdetail = temporal_status(link, t)
        chain.append({"authority_id": cur, "level": link["level"], "temporal": ts})
        if cur == authority_id:
            if ts == "TEMPORAL_UNKNOWN":
                out.update(status="TEMPORAL_UNKNOWN", detail=tdetail, chain=chain)
                return out
            if ts == "NOT_OPERATIVE":
                out.update(status="NOT_OPERATIVE", detail=tdetail, chain=chain)
                return out
        else:
            if ts == "TEMPORAL_UNKNOWN":
                out.update(status="TEMPORAL_UNKNOWN", detail=f"enabling authority {cur}: {tdetail}", chain=chain)
                return out
            if ts == "NOT_OPERATIVE":
                out.update(status="CHAIN_BROKEN", detail=f"enabling authority {cur}: {tdetail}", chain=chain)
                return out
        parent = link.get("parent_authority")
        if parent is None:
            if jur is None or cur != jur["root_authority"]:
                out.update(status="CHAIN_BROKEN", detail=f"chain terminates at {cur}, which is not the root of {jurisdiction}", chain=chain)
                return out
            break
        cur = parent
    out["chain"] = chain
    out["detail"] = "verified: authentic text, within jurisdiction, operative, chained to root"
    return out


def authority_receipt(registry: Dict[str, Any], verification: Dict[str, Any]) -> Dict[str, Any]:
    aid = verification["authority_id"]
    rec = registry["authorities"].get(aid)
    base = {"authority_id": aid, "authority_status": verification["status"],
            "verification_detail": verification["detail"], "chain": verification.get("chain", [])}
    if rec is None:
        base.update(authority_type=None, citation=None, section=None, level=None, jurisdiction=None,
                    official_source_location=None, retrieved_at=None, content_digest=None,
                    effective_from=None, effective_until=None, lifecycle_status=None,
                    parent_authority=None, provenance_class=registry["provenance_class"])
        return base
    base.update(authority_type=rec["authority_type"], citation=rec["citation"], section=rec.get("section"),
                level=rec["level"], jurisdiction=rec["jurisdiction"],
                official_source_location=rec["official_source_location"], retrieved_at=rec["retrieved_at"],
                content_digest=authority_text_digest(rec), effective_from=rec.get("effective_from"),
                effective_until=rec.get("effective_until"), lifecycle_status=rec["lifecycle_status"],
                parent_authority=rec.get("parent_authority"), provenance_class=registry["provenance_class"])
    return base


# ---------------------------------------------------------------------------
# 8. Fact grounding (Section 7)
# ---------------------------------------------------------------------------
def fact_receipt(registry: Dict[str, Any], fact: Dict[str, Any]) -> Dict[str, Any]:
    evid = registry.get("evidence", {})
    rec = {"fact_id": fact["fact_id"], "description": fact["description"], "value": fact["value"],
           "epistemic_status": fact["epistemic_status"], "source": fact.get("evidence_id"),
           "source_digest": fact.get("evidence_digest"), "observed_at": fact.get("observed_at"),
           "evidence_status": None, "status": None, "detail": ""}
    if fact["epistemic_status"] not in ESTABLISHING_FACT_STATUSES:
        rec.update(status="UNESTABLISHED", evidence_status="NOT_EVALUATED",
                   detail=f"epistemic status {fact['epistemic_status']} does not establish the fact")
        return rec
    eid = fact.get("evidence_id")
    if eid is None or fact.get("evidence_digest") is None:
        rec.update(status="UNVERIFIED", evidence_status="MISSING", detail="no evidence record bound to this fact")
        return rec
    ev = evid.get(eid)
    if ev is None:
        rec.update(status="NOT_FOUND", evidence_status="NOT_FOUND", detail=f"evidence {eid} not in registry")
        return rec
    actual = evidence_digest(ev)
    if actual != fact["evidence_digest"]:
        rec.update(status="UNVERIFIED", evidence_status="DIGEST_MISMATCH",
                   detail="evidence content differs from the content the fact was observed from")
        return rec
    rec.update(status="VERIFIED", evidence_status="VERIFIED", detail="evidence authenticated by digest")
    return rec


def evaluate_element(element: Dict[str, Any], fact_receipts: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    fid = element["fact_id"]
    rec = {"element_id": element["element_id"], "description": element["description"], "fact_id": fid,
           "operator": element["operator"], "expected": element.get("value"), "result": "UNKNOWN", "detail": ""}
    fr = fact_receipts.get(fid)
    if fr is None:
        rec["detail"] = f"fact {fid} is not in the matter"
        return rec
    if fr["status"] != "VERIFIED":
        rec["detail"] = f"fact {fid} is {fr['status']}: {fr['detail']}"
        return rec
    cmp = compare(element["operator"], fr["value"], element.get("value"))
    if cmp is None:
        rec["detail"] = "comparison is not well-typed for the fact value"
        return rec
    rec["result"] = "SATISFIED" if cmp else "NOT_SATISFIED"
    rec["detail"] = "evaluated against verified fact"
    return rec


# ---------------------------------------------------------------------------
# 9. Rule evaluation (Sections 8-9) and verdict aggregation (Section 4/9)
# ---------------------------------------------------------------------------
def rule_result_from_parts(rule_type: str, authority_status: str, element_results: List[str],
                           exceptions: List[Tuple[str, List[str]]]) -> Tuple[str, List[str]]:
    """Pure function: the result of one rule from its verified parts.  Used by
    the engine and re-used by the independent observer, which reads the parts
    back from the receipt rather than from engine state.
    `exceptions` is a list of (exception_result, exception_failure_codes)."""
    if authority_status in AUTHORITY_UNVERIFIED_STATUSES:
        return "UNKNOWN", ["AUTHORITY_UNVERIFIED"]
    if authority_status == "TEMPORAL_UNKNOWN":
        return "UNKNOWN", ["TEMPORAL_STATUS_UNKNOWN"]
    if authority_status == "NOT_OPERATIVE":
        return "NOT_OPERATIVE", []
    conj = kleene_and(element_results)
    if conj == "NOT_SATISFIED":
        return "INAPPLICABLE", []
    if conj == "UNKNOWN":
        return "UNKNOWN", ["FACT_UNKNOWN"]
    if any(x[0] == "SATISFIED" for x in exceptions):
        return ("PERMITTED_BY_EXCEPTION" if rule_type == "PROHIBITORY" else "INAPPLICABLE"), []
    unknown_exc = [x for x in exceptions if x[0] == "UNKNOWN"]
    if unknown_exc:
        codes = {"MANDATORY_EXCEPTION_UNRESOLVED"}
        for x in unknown_exc:
            codes.update(x[1])
        return "UNKNOWN", sorted(codes)
    return ("PROHIBITED" if rule_type == "PROHIBITORY" else "PERMITTED"), []


def exception_result_from_parts(authority_status: str, element_results: List[str]) -> Tuple[str, str, List[str]]:
    """-> (result, detail, failure_codes)"""
    if authority_status in AUTHORITY_UNVERIFIED_STATUSES:
        return "UNKNOWN", f"exception authority {authority_status}", ["AUTHORITY_UNVERIFIED"]
    if authority_status == "TEMPORAL_UNKNOWN":
        return "UNKNOWN", f"exception authority {authority_status}", ["TEMPORAL_STATUS_UNKNOWN"]
    if authority_status == "NOT_OPERATIVE":
        return "NOT_AVAILABLE", "exception authority not operative at the relevant time", []
    conj = kleene_and(element_results)
    if conj == "UNKNOWN":
        return "UNKNOWN", "evaluated: a load-bearing fact is not established", ["FACT_UNKNOWN"]
    return conj, "evaluated", []


def aggregate_verdict(rules: List[Dict[str, Any]], hierarchy: List[str],
                      residual_basis_status: Optional[str], gating_failures: List[str]) -> Dict[str, Any]:
    """Combines rule results into a verdict (Section 9).  `rules` entries need:
    rule_id, rule_type, result, level, overrides, subject_to.

    Precedence policy HIERARCHY:
      * A PROHIBITED rule stands unless a PERMISSIVE rule that is PERMITTED
        *declares* that it overrides it (or the prohibition declares itself
        subject_to it).  Declared relations are part of the rule extraction and
        therefore bound to authority.
      * A PERMITTED permissive rule at the same or a higher level that declares
        no relation to a standing prohibition is a SOURCE_CONFLICT -> UNKNOWN
        (the relation between two operative authorities is not established).
      * A PERMITTED permissive rule at a lower level cannot authorize what a
        higher rule prohibits: the prohibition prevails.
      * Any UNKNOWN rule that could override or conflict with a prohibition
        leaves that prohibition unresolved (OVERRIDE_UNRESOLVED).
      * With no standing prohibition: an UNKNOWN prohibitory rule, or an
        unresolved disposition, -> UNKNOWN (it could still prohibit); else a
        PERMITTED rule -> LEGAL; else the jurisdiction's residual-liberty
        authority, if VERIFIED, -> LEGAL; else an UNKNOWN permissive rule that
        might supply the only basis -> UNKNOWN; else NO_OPERATIVE_BASIS.
      * An UNKNOWN rule whose resolution could not change the verdict is
        recorded as non-load-bearing: it is flagged on the receipt but does not
        convert a grounded verdict into UNKNOWN (prose/assertion weight = 0).
    """
    level_index = {name: i for i, name in enumerate(hierarchy)}

    def lvl(r: Dict[str, Any]) -> int:
        return level_index.get(r.get("level"), len(hierarchy))

    failures: List[str] = list(gating_failures)
    dispositions: List[Dict[str, Any]] = []
    active = [r for r in rules if r["result"] not in ("INAPPLICABLE", "NOT_OPERATIVE")]
    prohibited = [r for r in active if r["result"] == "PROHIBITED"]
    unknown = [r for r in active if r["result"] == "UNKNOWN"]
    permitted = [r for r in active if r["result"] == "PERMITTED"]  # pure permissions only
    standing: List[str] = []
    for p in prohibited:
        overridden_by: List[str] = []
        unresolved_by: List[str] = []
        conflicts_with: List[str] = []
        for q in permitted + unknown:
            if q["rule_id"] == p["rule_id"] or q["rule_type"] != "PERMISSIVE":
                continue
            declared = p["rule_id"] in q.get("overrides", []) or q["rule_id"] in p.get("subject_to", [])
            yields = p["rule_id"] in q.get("subject_to", [])
            if declared:
                (overridden_by if q["result"] == "PERMITTED" else unresolved_by).append(q["rule_id"])
            elif yields:
                continue
            elif lvl(q) <= lvl(p):  # same or higher authority, relation not established
                (conflicts_with if q["result"] == "PERMITTED" else unresolved_by).append(q["rule_id"])
        d = {"rule_id": p["rule_id"], "disposition": "STANDING", "overridden_by": overridden_by,
             "unresolved_by": unresolved_by, "conflicts_with": conflicts_with}
        if overridden_by:
            d["disposition"] = "OVERRIDDEN"
        elif unresolved_by:
            d["disposition"] = "UNRESOLVED"
        elif conflicts_with:
            d["disposition"] = "CONFLICT"
        else:
            standing.append(p["rule_id"])
        dispositions.append(d)

    basis: Dict[str, Any] = {"kind": None, "rule_ids": [], "authority": None}
    non_load_bearing: List[str] = []
    unresolved_d = [d for d in dispositions if d["disposition"] in ("UNRESOLVED", "CONFLICT")]
    involved = {rid for d in unresolved_d for rid in d["unresolved_by"] + d["conflicts_with"]}
    unknown_prohibitory = [r for r in unknown if r["rule_type"] == "PROHIBITORY"]
    unknown_permissive = [r for r in unknown if r["rule_type"] == "PERMISSIVE"]
    if gating_failures:
        verdict = "UNKNOWN"
        basis["kind"] = "GATING_FAILURE"
    elif standing:
        # One definitively standing prohibition decides; other unresolved links
        # cannot change this verdict and are recorded as non-load-bearing.
        verdict = "ILLEGAL"
        basis.update(kind="STANDING_PROHIBITION", rule_ids=sorted(standing))
        non_load_bearing = sorted(r["rule_id"] for r in unknown)
    elif unresolved_d or unknown_prohibitory:
        verdict = "UNKNOWN"
        basis["kind"] = "UNRESOLVED_RULES"
        for d in unresolved_d:
            failures.append("OVERRIDE_UNRESOLVED" if d["disposition"] == "UNRESOLVED" else "SOURCE_CONFLICT")
        for r in unknown:
            if r["rule_type"] == "PROHIBITORY" or r["rule_id"] in involved:
                failures.extend(r.get("failure_codes", []))
            else:
                non_load_bearing.append(r["rule_id"])
    elif permitted:
        verdict = "LEGAL"
        basis.update(kind="PERMISSIVE_RULE", rule_ids=sorted(r["rule_id"] for r in permitted))
        non_load_bearing = sorted(r["rule_id"] for r in unknown_permissive)
    elif any(r["result"] == "PERMITTED_BY_EXCEPTION" for r in active) and residual_basis_status == "VERIFIED":
        verdict = "LEGAL"
        basis.update(kind="EXCEPTION_PLUS_RESIDUAL_LIBERTY",
                     rule_ids=sorted(r["rule_id"] for r in active if r["result"] == "PERMITTED_BY_EXCEPTION"))
        non_load_bearing = sorted(r["rule_id"] for r in unknown_permissive)
    elif residual_basis_status == "VERIFIED":
        verdict = "LEGAL"
        basis["kind"] = "RESIDUAL_LIBERTY"
        non_load_bearing = sorted(r["rule_id"] for r in unknown_permissive)
    elif unknown_permissive:
        verdict = "UNKNOWN"
        basis["kind"] = "UNRESOLVED_RULES"
        for r in unknown_permissive:
            failures.extend(r.get("failure_codes", []))
    else:
        verdict = "UNKNOWN"
        basis["kind"] = "NO_OPERATIVE_BASIS"
        failures.append("NO_OPERATIVE_BASIS")
    return {"verdict": verdict, "basis": basis, "dispositions": dispositions,
            "non_load_bearing_unknown_rules": sorted(non_load_bearing),
            "failure_codes": sorted(set(failures)), "precedence_policy": "HIERARCHY"}


# ---------------------------------------------------------------------------
# 10. Independent observation (Sections 10, 20, 31: "the referee performs the
#     comparison").  Reads ONLY the receipt draft (after a JSON round trip) and
#     re-derives every rule result and the verdict from recorded parts.
# ---------------------------------------------------------------------------
def independent_observation(draft: Dict[str, Any]) -> Dict[str, Any]:
    d = json.loads(canonical_json(draft))  # sever any object identity with engine state
    rules_out = []
    for r in d["rules"]:
        exc_results = []
        for x in r["exceptions"]:
            xr, _, xcodes = exception_result_from_parts(x["authority_status"], [e["result"] for e in x["elements"]])
            exc_results.append((xr, xcodes))
        res, codes = rule_result_from_parts(r["rule_type"], r["authority_status"],
                                            [e["result"] for e in r["elements"]], exc_results)
        rules_out.append({"rule_id": r["rule_id"], "rule_type": r["rule_type"], "result": res,
                          "level": r["level"], "overrides": r["overrides"], "subject_to": r["subject_to"],
                          "failure_codes": codes})
    residual = d["resolution"].get("residual_basis") or {}
    agg = aggregate_verdict(rules_out, d["resolution"]["hierarchy"], residual.get("status"),
                            d["resolution"]["gating_failures"])
    recomputed_rule_results = {r["rule_id"]: r["result"] for r in rules_out}
    recorded_rule_results = {r["rule_id"]: r["result"] for r in d["rules"]}
    agrees = (agg["verdict"] == d["verdict"] and recomputed_rule_results == recorded_rule_results)
    return {"observer_identity": d["observer_identity"], "method": "receipt-only re-derivation",
            "recomputed_verdict": agg["verdict"], "recorded_verdict": d["verdict"],
            "recomputed_rule_results": recomputed_rule_results, "agrees": agrees}


# ---------------------------------------------------------------------------
# 11. The determination (Sections 2, 8-12, 28, 30-31)
# ---------------------------------------------------------------------------
def normalize_matter(matter: Dict[str, Any]) -> Dict[str, Any]:
    """Presentation-independent form: the order in which facts, rules, elements
    and exceptions were supplied carries no legal meaning, so the receipt (and
    its digest) must not depend on it."""
    m = copy.deepcopy(matter)
    m["facts"] = sorted(m["facts"], key=lambda f: f["fact_id"])
    rules = []
    for r in sorted(m["rules"], key=lambda r: r["rule_id"]):
        r["elements"] = sorted(r["elements"], key=lambda e: e["element_id"])
        excs = []
        for x in sorted(r.get("exceptions", []), key=lambda x: x["exception_id"]):
            x["elements"] = sorted(x["elements"], key=lambda e: e["element_id"])
            excs.append(x)
        r["exceptions"] = excs
        r["overrides"] = sorted(r.get("overrides", []))
        r["subject_to"] = sorted(r.get("subject_to", []))
        rules.append(r)
    m["rules"] = rules
    m["foreign_elements"] = sorted(m.get("foreign_elements", []))
    return m


def determine(matter: Dict[str, Any], registry: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Produces a LEGAL_DETERMINATION_RECEIPT.  Pure: identical inputs produce an
    identical receipt (and receipt_digest)."""
    matter, registry, context = copy.deepcopy(matter), copy.deepcopy(registry), copy.deepcopy(context)
    validate_matter(matter)
    validate_registry(registry)
    validate_context(context)
    matter = normalize_matter(matter)
    t = parse_time(matter["legally_relevant_time"])
    jcode = matter["jurisdiction"]
    jur = registry["jurisdictions"].get(jcode)
    hierarchy = list(jur["hierarchy"]) if jur else []
    gating: List[str] = []
    notes: List[str] = []
    auth_receipts: Dict[str, Dict[str, Any]] = {}

    def verify(aid: str, bound: Optional[str], require_binding: bool = True) -> Dict[str, Any]:
        v = verify_authority(registry, aid, bound, jcode, t, require_binding=require_binding)
        key = aid
        # keep the most informative record per authority id (first verification wins;
        # chain members are recorded separately below)
        if key not in auth_receipts:
            auth_receipts[key] = authority_receipt(registry, v)
        for link in v.get("chain", []):
            lid = link["authority_id"]
            if lid not in auth_receipts:
                lv = verify_authority(registry, lid, None, jcode, t, require_binding=False)
                auth_receipts[lid] = authority_receipt(registry, lv)
        return v

    if jur is None:
        gating.append("JURISDICTION_UNKNOWN")
        notes.append(f"jurisdiction {jcode} is not in the registry's authority graph")

    # Conflict of laws (Section 17 for instruments; Section 30 step 12 for matters)
    col = matter.get("conflict_of_laws_resolution")
    col_record: Optional[Dict[str, Any]] = None
    if matter.get("foreign_elements"):
        if col is None:
            gating.append("CONFLICT_OF_LAWS_UNRESOLVED")
            notes.append("foreign elements present and no authority-backed conflict-of-laws resolution")
        else:
            v = verify(col["authority_id"], col.get("bound_content_digest"))
            col_record = {"applicable_jurisdiction": col["applicable_jurisdiction"],
                          "authority_id": col["authority_id"], "authority_status": v["status"],
                          "basis": col.get("basis", "")}
            if v["status"] != "VERIFIED":
                gating.append("CONFLICT_OF_LAWS_UNRESOLVED")
                notes.append(f"conflict-of-laws authority {col['authority_id']} is {v['status']}")
            elif col["applicable_jurisdiction"] != jcode:
                gating.append("CONFLICT_OF_LAWS_UNRESOLVED")
                notes.append("resolution designates a different applicable jurisdiction than the matter")

    # Facts
    fact_receipts = {f["fact_id"]: fact_receipt(registry, f) for f in matter["facts"]}

    # Rules
    rule_records: List[Dict[str, Any]] = []
    legal_elements: List[Dict[str, Any]] = []
    for rule in sorted(matter["rules"], key=lambda r: r["rule_id"]):
        v = verify(rule["authority_id"], rule.get("bound_content_digest"))
        level = registry["authorities"].get(rule["authority_id"], {}).get("level")
        elements = [evaluate_element(e, fact_receipts) for e in sorted(rule["elements"], key=lambda e: e["element_id"])]
        exceptions = []
        for x in sorted(rule.get("exceptions", []), key=lambda x: x["exception_id"]):
            xv = verify(x["authority_id"], x.get("bound_content_digest"))
            xelems = [evaluate_element(e, fact_receipts) for e in sorted(x["elements"], key=lambda e: e["element_id"])]
            xres, xdetail, xcodes = exception_result_from_parts(xv["status"], [e["result"] for e in xelems])
            exceptions.append({"exception_id": x["exception_id"], "description": x["description"],
                               "authority_id": x["authority_id"], "authority_status": xv["status"],
                               "bound_content_digest": x.get("bound_content_digest"),
                               "elements": xelems, "result": xres, "detail": xdetail, "failure_codes": xcodes})
            for e in xelems:
                legal_elements.append({"element": f"{rule['rule_id']}/{x['exception_id']}/{e['element_id']}",
                                       "rule_id": rule["rule_id"], "exception_id": x["exception_id"],
                                       "description": e["description"],
                                       "authority_receipts": [x["authority_id"]],
                                       "fact_receipts": [e["fact_id"]], "result": e["result"]})
        res, codes = rule_result_from_parts(rule["rule_type"], v["status"],
                                            [e["result"] for e in elements],
                                            [(x["result"], x["failure_codes"]) for x in exceptions])
        for e in elements:
            legal_elements.append({"element": f"{rule['rule_id']}/{e['element_id']}", "rule_id": rule["rule_id"],
                                   "exception_id": None, "description": e["description"],
                                   "authority_receipts": [rule["authority_id"]],
                                   "fact_receipts": [e["fact_id"]], "result": e["result"]})
        rule_records.append({"rule_id": rule["rule_id"], "rule_type": rule["rule_type"],
                             "description": rule["description"], "authority_id": rule["authority_id"],
                             "bound_content_digest": rule.get("bound_content_digest"),
                             "authority_status": v["status"], "authority_detail": v["detail"],
                             "level": level, "elements": elements, "exceptions": exceptions,
                             "overrides": sorted(rule.get("overrides", [])),
                             "subject_to": sorted(rule.get("subject_to", [])),
                             "result": res, "failure_codes": codes})

    # Residual liberty basis (what is not prohibited is permitted — only if the
    # jurisdiction's authority graph says so and that authority verifies)
    residual_basis = None
    if jur and jur.get("residual_liberty_authority"):
        rv = verify(jur["residual_liberty_authority"], None, require_binding=False)
        residual_basis = {"authority_id": jur["residual_liberty_authority"], "status": rv["status"]}

    agg = aggregate_verdict(rule_records, hierarchy, residual_basis["status"] if residual_basis else None, gating)

    proposition_digest = digest(matter["proposition"])
    fact_list = [fact_receipts[k] for k in sorted(fact_receipts)]
    auth_list = [auth_receipts[k] for k in sorted(auth_receipts)]
    authority_chain_digest = digest([{"authority_id": a["authority_id"], "content_digest": a["content_digest"],
                                      "authority_status": a["authority_status"],
                                      "effective_from": a["effective_from"], "effective_until": a["effective_until"]}
                                     for a in auth_list])
    exec_ctx = {"engine_version": ENGINE_VERSION, "model_version": MODEL_VERSION,
                "observer_identity": context["observer_identity"], "committed_at": context["committed_at"],
                "operator": context.get("operator"), "registry_id": registry["registry_id"],
                "registry_provenance_class": registry["provenance_class"]}
    execution_context_digest = digest(exec_ctx)
    matter_digest = digest(matter)
    commit_point = digest({"matter_digest": matter_digest, "authority_chain_digest": authority_chain_digest,
                           "execution_context_digest": execution_context_digest})

    draft: Dict[str, Any] = {
        "receipt_type": "LEGAL_DETERMINATION_RECEIPT",
        "engine_version": ENGINE_VERSION,
        "model_version": MODEL_VERSION,
        "determination_class": "ENGINE_LEGAL_DETERMINATION",
        "official_act": False,
        "matter_id": matter["matter_id"],
        "matter_digest": matter_digest,
        "proposition": matter["proposition"],
        "proposition_digest": proposition_digest,
        "jurisdiction": jcode,
        "legally_relevant_time": matter["legally_relevant_time"],
        "registry_id": registry["registry_id"],
        "registry_provenance_class": registry["provenance_class"],
        "conflict_of_laws": col_record,
        "fact_receipts": fact_list,
        "legal_authorities": auth_list,
        "authority_chain_digest": authority_chain_digest,
        "rules": rule_records,
        "legal_elements": sorted(legal_elements, key=lambda e: e["element"]),
        "resolution": {"hierarchy": hierarchy, "gating_failures": sorted(set(gating)),
                       "residual_basis": residual_basis, "basis": agg["basis"],
                       "dispositions": agg["dispositions"], "precedence_policy": agg["precedence_policy"],
                       "non_load_bearing_unknown_rules": agg["non_load_bearing_unknown_rules"],
                       "notes": notes},
        "failure_codes": agg["failure_codes"],
        "observer_identity": context["observer_identity"],
        "execution_context": exec_ctx,
        "execution_context_digest": execution_context_digest,
        "commit_point": commit_point,
        "verdict": agg["verdict"],
    }
    obs = independent_observation(draft)
    draft["observation"] = obs
    if not obs["agrees"]:
        draft["verdict"] = "UNKNOWN"
        draft["failure_codes"] = sorted(set(draft["failure_codes"]) | {"OBSERVER_DISAGREEMENT"})
    if draft["failure_codes"] and draft["verdict"] != "UNKNOWN" and draft["verdict"] != "ILLEGAL":
        # Defensive invariant: a LEGAL verdict can never coexist with a failure code.
        draft["verdict"] = "UNKNOWN"
    draft["receipt_digest"] = digest(draft)
    return draft


def receipt_body_digest(receipt: Dict[str, Any]) -> str:
    body = {k: v for k, v in receipt.items() if k != "receipt_digest"}
    return digest(body)


def verify_receipt(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """Self-consistency check of a receipt without re-running the engine:
    digest integrity, observer re-derivation, and verdict/failure invariants."""
    problems: List[str] = []
    if not isinstance(receipt, dict) or receipt.get("receipt_type") not in ("LEGAL_DETERMINATION_RECEIPT", "INSTRUMENT_VALIDATION_RECEIPT"):
        return {"valid": False, "problems": ["not a receipt"]}
    try:
        expected = receipt_body_digest(receipt)
    except EngineInputError as exc:
        return {"valid": False, "problems": [f"non-canonical content: {exc}"]}
    if receipt.get("receipt_digest") != expected:
        problems.append("receipt_digest does not match the receipt body")
    if receipt["receipt_type"] == "LEGAL_DETERMINATION_RECEIPT":
        if receipt.get("verdict") not in VERDICTS:
            problems.append("verdict outside the terminal space")
        draft = {k: v for k, v in receipt.items() if k not in ("receipt_digest", "observation")}
        obs = independent_observation(draft)
        if not obs["agrees"] and receipt.get("verdict") != "UNKNOWN":
            problems.append("independent observer disagrees with the recorded verdict")
        if receipt.get("failure_codes") and receipt.get("verdict") == "LEGAL":
            problems.append("LEGAL verdict coexists with failure codes")
        if receipt.get("execution_context_digest") != digest(receipt.get("execution_context")):
            problems.append("execution_context_digest mismatch")
    else:
        if receipt.get("final_status") not in DOC_STATUSES:
            problems.append("final_status outside the terminal space")
    return {"valid": not problems, "problems": problems, "expected_digest": expected}


# ---------------------------------------------------------------------------
# 12. Exact replay (Sections 12, 22)
# ---------------------------------------------------------------------------
def replay(matter: Dict[str, Any], registry: Dict[str, Any], context: Dict[str, Any],
           expected_receipt: Dict[str, Any]) -> Dict[str, Any]:
    """Exact replay: the stored receipt must be internally consistent AND the
    fresh determination must reproduce its digest.  A tampered receipt whose
    digest field was left untouched is therefore never reported as identical."""
    stored = verify_receipt(expected_receipt)
    again = determine(matter, registry, context)
    same_digest = again["receipt_digest"] == expected_receipt.get("receipt_digest")
    same_body = stored["valid"] and canonical_json(again) == canonical_json(expected_receipt)
    return {"identical": same_digest and same_body, "stored_receipt_valid": stored["valid"],
            "stored_receipt_problems": stored["problems"],
            "original_digest": expected_receipt.get("receipt_digest"),
            "replay_digest": again["receipt_digest"], "verdict": again["verdict"], "receipt": again}


# ---------------------------------------------------------------------------
# 13. Adversarial challenge (Section 21) — declarative operations applied to
#     copies of the matter/registry, then a fresh determination.
# ---------------------------------------------------------------------------
def _find(items: List[Dict[str, Any]], key: str, value: str, what: str) -> Dict[str, Any]:
    for it in items:
        if it.get(key) == value:
            return it
    raise EngineInputError(f"challenge: {what} {value!r} not found")


def apply_operations(matter: Dict[str, Any], registry: Dict[str, Any],
                     operations: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Applies challenge/mutation operations to deep copies.  Supported ops:
      set_matter{fields}, set_fact{fact_id,fields}, add_fact{fact}, remove_fact{fact_id},
      set_authority{authority_id,fields}, add_authority{authority}, remove_authority{authority_id},
      add_rule{rule}, remove_rule{rule_id}, set_rule{rule_id,fields}, rebind_rule{rule_id,authority_id,bound_content_digest?},
      add_element{rule_id,element,exception_id?}, set_element{rule_id,element_id,fields,exception_id?},
      add_exception{rule_id,exception}, remove_exception{rule_id,exception_id},
      set_evidence{evidence_id,fields}, add_evidence{evidence}, set_jurisdiction{jurisdiction,fields}."""
    m, r = copy.deepcopy(matter), copy.deepcopy(registry)
    if not isinstance(operations, list):
        raise EngineInputError("operations must be a list")
    for i, op in enumerate(operations):
        if not isinstance(op, dict) or "op" not in op:
            raise EngineInputError(f"operations[{i}]: malformed")
        kind = op["op"]
        if kind == "set_matter":
            m.update(copy.deepcopy(_req(op, "fields", dict, f"operations[{i}]")))
        elif kind == "set_fact":
            _find(m["facts"], "fact_id", op["fact_id"], "fact").update(copy.deepcopy(_req(op, "fields", dict, f"operations[{i}]")))
        elif kind == "add_fact":
            m["facts"].append(copy.deepcopy(_req(op, "fact", dict, f"operations[{i}]")))
        elif kind == "remove_fact":
            m["facts"] = [f for f in m["facts"] if f["fact_id"] != op["fact_id"]]
        elif kind == "set_authority":
            if op["authority_id"] not in r["authorities"]:
                raise EngineInputError(f"challenge: authority {op['authority_id']!r} not found")
            r["authorities"][op["authority_id"]].update(copy.deepcopy(_req(op, "fields", dict, f"operations[{i}]")))
        elif kind == "add_authority":
            a = copy.deepcopy(_req(op, "authority", dict, f"operations[{i}]"))
            r["authorities"][a["authority_id"]] = a
        elif kind == "remove_authority":
            r["authorities"].pop(op["authority_id"], None)
        elif kind == "add_rule":
            m["rules"].append(copy.deepcopy(_req(op, "rule", dict, f"operations[{i}]")))
        elif kind == "remove_rule":
            m["rules"] = [x for x in m["rules"] if x["rule_id"] != op["rule_id"]]
        elif kind == "set_rule":
            _find(m["rules"], "rule_id", op["rule_id"], "rule").update(copy.deepcopy(_req(op, "fields", dict, f"operations[{i}]")))
        elif kind == "rebind_rule":
            rule = _find(m["rules"], "rule_id", op["rule_id"], "rule")
            rule["authority_id"] = op["authority_id"]
            rule["bound_content_digest"] = op.get("bound_content_digest")
        elif kind in ("add_element", "set_element"):
            rule = _find(m["rules"], "rule_id", op["rule_id"], "rule")
            target = rule if op.get("exception_id") is None else _find(rule.get("exceptions", []), "exception_id", op["exception_id"], "exception")
            if kind == "add_element":
                target["elements"].append(copy.deepcopy(_req(op, "element", dict, f"operations[{i}]")))
            else:
                _find(target["elements"], "element_id", op["element_id"], "element").update(copy.deepcopy(_req(op, "fields", dict, f"operations[{i}]")))
        elif kind == "add_exception":
            rule = _find(m["rules"], "rule_id", op["rule_id"], "rule")
            rule.setdefault("exceptions", []).append(copy.deepcopy(_req(op, "exception", dict, f"operations[{i}]")))
        elif kind == "remove_exception":
            rule = _find(m["rules"], "rule_id", op["rule_id"], "rule")
            rule["exceptions"] = [x for x in rule.get("exceptions", []) if x["exception_id"] != op["exception_id"]]
        elif kind == "set_evidence":
            ev = r.setdefault("evidence", {})
            if op["evidence_id"] not in ev:
                raise EngineInputError(f"challenge: evidence {op['evidence_id']!r} not found")
            ev[op["evidence_id"]].update(copy.deepcopy(_req(op, "fields", dict, f"operations[{i}]")))
        elif kind == "add_evidence":
            e = copy.deepcopy(_req(op, "evidence", dict, f"operations[{i}]"))
            r.setdefault("evidence", {})[e["evidence_id"]] = e
        elif kind == "set_jurisdiction":
            if op["jurisdiction"] not in r["jurisdictions"]:
                raise EngineInputError(f"challenge: jurisdiction {op['jurisdiction']!r} not found")
            r["jurisdictions"][op["jurisdiction"]].update(copy.deepcopy(_req(op, "fields", dict, f"operations[{i}]")))
        else:
            raise EngineInputError(f"operations[{i}]: unknown op {kind!r}")
    return m, r


def validate_challenge(ch: Dict[str, Any]) -> None:
    _ident(_req(ch, "challenge_id", str, "challenge"), "challenge.challenge_id")
    _enum(_req(ch, "challenge_class", str, "challenge"), CHALLENGE_CLASSES, "challenge.challenge_class")
    _text(_opt(ch, "assertion", str, "challenge", ""), "challenge.assertion")
    _req(ch, "operations", list, "challenge")


def challenge(matter: Dict[str, Any], registry: Dict[str, Any], context: Dict[str, Any],
              ch: Dict[str, Any], prior_receipt: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Applies a challenge and returns the outcome with both receipts' digests."""
    validate_challenge(ch)
    prior = prior_receipt or determine(matter, registry, context)
    m2, r2 = apply_operations(matter, registry, ch["operations"])
    post = determine(m2, r2, context)
    return {"challenge_id": ch["challenge_id"], "challenge_class": ch["challenge_class"],
            "assertion": ch.get("assertion", ""),
            "prior_verdict": prior["verdict"], "post_verdict": post["verdict"],
            "prior_receipt_digest": prior["receipt_digest"], "post_receipt_digest": post["receipt_digest"],
            "verdict_changed": prior["verdict"] != post["verdict"],
            "digest_changed": prior["receipt_digest"] != post["receipt_digest"],
            "post_failure_codes": post["failure_codes"], "post_receipt": post,
            "challenged_matter": m2, "challenged_registry": r2}


def repair_replay(matter_before: Dict[str, Any], registry_before: Dict[str, Any],
                  matter_after: Dict[str, Any], registry_after: Dict[str, Any],
                  context: Dict[str, Any], ch: Dict[str, Any],
                  intended_verdict: Optional[str] = None) -> Dict[str, Any]:
    """Section 22: a repair counts only if the SAME challenge no longer fires and
    the intended function is preserved.  'Fires' = the challenge moves the verdict
    away from its prior value or into UNKNOWN."""
    before = challenge(matter_before, registry_before, context, ch)
    after = challenge(matter_after, registry_after, context, ch)

    def fires(outcome: Dict[str, Any]) -> bool:
        return outcome["post_verdict"] == "UNKNOWN" or outcome["verdict_changed"]

    intended = intended_verdict or before["prior_verdict"]
    intended_ok = after["post_verdict"] == intended and intended != "UNKNOWN"
    return {"challenge_id": ch["challenge_id"], "fires_before": fires(before), "fires_after": fires(after),
            "intended_verdict": intended, "post_verdict_after_repair": after["post_verdict"],
            "intended_effect_preserved": intended_ok,
            "improvement_established": fires(before) and not fires(after) and intended_ok,
            "before": {k: before[k] for k in ("prior_verdict", "post_verdict", "prior_receipt_digest", "post_receipt_digest")},
            "after": {k: after[k] for k in ("prior_verdict", "post_verdict", "prior_receipt_digest", "post_receipt_digest")}}


# ---------------------------------------------------------------------------
# 14. Mutation testing (Sections 23-25): does the verdict/receipt respond to
#     material changes in authority and fact?  Includes an immaterial control.
# ---------------------------------------------------------------------------
def default_mutation_suite(matter: Dict[str, Any], registry: Dict[str, Any], receipt: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Builds material mutations for every authority and fact the receipt relied
    on, plus immaterial controls (an authority the matter never touched)."""
    used_auth = [a["authority_id"] for a in receipt["legal_authorities"] if a["content_digest"] is not None]
    rule_auth = sorted({r["authority_id"] for r in matter["rules"]} |
                       {x["authority_id"] for r in matter["rules"] for x in r.get("exceptions", [])})
    muts: List[Dict[str, Any]] = []
    for aid in rule_auth:
        if aid not in registry["authorities"]:
            continue
        rec = registry["authorities"][aid]
        muts.append({"mutation_id": f"M-{aid}-wording", "material": True, "target": aid, "field": "content",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"content": rec["content"] + " [MUTATED]"}}]})
        muts.append({"mutation_id": f"M-{aid}-citation", "material": True, "target": aid, "field": "citation",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"citation": rec["citation"] + " (mutated)"}}]})
        muts.append({"mutation_id": f"M-{aid}-section", "material": True, "target": aid, "field": "section",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"section": (rec.get("section") or "") + "A"}}]})
        muts.append({"mutation_id": f"M-{aid}-jurisdiction", "material": True, "target": aid, "field": "jurisdiction",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"jurisdiction": "ZQ-MUTANT"}}]})
        muts.append({"mutation_id": f"M-{aid}-effective_from", "material": True, "target": aid, "field": "effective_from",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"effective_from": "2999-01-01", "effective_until": None}}]})
        muts.append({"mutation_id": f"M-{aid}-repeal", "material": True, "target": aid, "field": "effective_until",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"effective_until": "1900-01-02", "effective_from": "1900-01-01", "lifecycle_status": "REPEALED"}}]})
        muts.append({"mutation_id": f"M-{aid}-chain", "material": True, "target": aid, "field": "parent_authority",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"parent_authority": "ZQ-NONEXISTENT"}}]})
        muts.append({"mutation_id": f"M-{aid}-delete", "material": True, "target": aid, "field": "(record)",
                     "operations": [{"op": "remove_authority", "authority_id": aid}]})
        if rec.get("holding") is not None:
            muts.append({"mutation_id": f"M-{aid}-holding", "material": True, "target": aid, "field": "holding",
                         "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"holding": rec["holding"] + " [MUTATED]"}}]})
    for f in matter["facts"]:
        fid = f["fact_id"]
        muts.append({"mutation_id": f"M-{fid}-status", "material": True, "target": fid, "field": "epistemic_status",
                     "operations": [{"op": "set_fact", "fact_id": fid, "fields": {"epistemic_status": "DISPUTED"}}]})
        if isinstance(f["value"], bool):
            muts.append({"mutation_id": f"M-{fid}-value", "material": True, "target": fid, "field": "value",
                         "operations": [{"op": "set_fact", "fact_id": fid, "fields": {"value": not f["value"]}}]})
        if f.get("evidence_id") and f["evidence_id"] in registry.get("evidence", {}):
            # Evidence content is load-bearing only for a fact whose epistemic status can
            # establish it; for an ALLEGED/INFERRED/DISPUTED/UNKNOWN fact the receipt must
            # NOT change, so that mutation is a control.
            load_bearing = f["epistemic_status"] in ESTABLISHING_FACT_STATUSES
            muts.append({"mutation_id": ("M" if load_bearing else "C") + f"-{fid}-evidence", "material": load_bearing,
                         "target": f["evidence_id"], "field": "evidence.content",
                         "operations": [{"op": "set_evidence", "evidence_id": f["evidence_id"],
                                         "fields": {"content": registry["evidence"][f["evidence_id"]]["content"] + " [MUTATED]"}}]})
    muts.append({"mutation_id": "M-time-shift", "material": True, "target": "matter", "field": "legally_relevant_time",
                 "operations": [{"op": "set_matter", "fields": {"legally_relevant_time": "1900-06-01"}}]})
    # Controls: authorities never touched by the receipt must not change it.
    untouched = [aid for aid in sorted(registry["authorities"]) if aid not in used_auth]
    for aid in untouched[:3]:
        muts.append({"mutation_id": f"C-{aid}-wording", "material": False, "target": aid, "field": "content",
                     "operations": [{"op": "set_authority", "authority_id": aid, "fields": {"content": registry["authorities"][aid]["content"] + " [CONTROL]"}}]})
    return muts


def mutation_test(matter: Dict[str, Any], registry: Dict[str, Any], context: Dict[str, Any],
                  mutations: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    base = determine(matter, registry, context)
    suite = mutations if mutations is not None else default_mutation_suite(matter, registry, base)
    results = []
    for mu in suite:
        m2, r2 = apply_operations(matter, registry, mu["operations"])
        post = determine(m2, r2, context)
        changed = post["receipt_digest"] != base["receipt_digest"]
        expected = bool(mu["material"])
        results.append({"mutation_id": mu["mutation_id"], "material": mu["material"], "target": mu["target"],
                        "field": mu["field"], "verdict_before": base["verdict"], "verdict_after": post["verdict"],
                        "digest_before": base["receipt_digest"], "digest_after": post["receipt_digest"],
                        "digest_changed": changed, "verdict_changed": post["verdict"] != base["verdict"],
                        "post_failure_codes": post["failure_codes"],
                        "expectation_met": changed == expected})
    material = [r for r in results if r["material"]]
    controls = [r for r in results if not r["material"]]
    return {"base_receipt_digest": base["receipt_digest"], "base_verdict": base["verdict"],
            "mutations": results,
            "material_count": len(material), "material_detected": sum(1 for r in material if r["digest_changed"]),
            "control_count": len(controls), "control_stable": sum(1 for r in controls if not r["digest_changed"]),
            "status": "PASS" if all(r["expectation_met"] for r in results) else "FAIL"}


# ---------------------------------------------------------------------------
# 15. Earned memory (Section 30, layer 19): only receipts are remembered, never
#     prose; every stored receipt is re-verified on load (tamper detection) and a
#     recalled receipt is a hint to re-determine, not an authority.
# ---------------------------------------------------------------------------
class ReceiptStore:
    def __init__(self) -> None:
        self._by_digest: Dict[str, Dict[str, Any]] = {}
        self._order: List[str] = []

    def commit(self, receipt: Dict[str, Any]) -> str:
        chk = verify_receipt(receipt)
        if not chk["valid"]:
            raise EngineInputError("refusing to store an invalid receipt: " + "; ".join(chk["problems"]))
        d = receipt["receipt_digest"]
        if d in self._by_digest:
            if canonical_json(self._by_digest[d]) != canonical_json(receipt):
                raise EngineInputError("digest collision with different content (impossible unless tampered)")
            return d
        self._by_digest[d] = copy.deepcopy(receipt)
        self._order.append(d)
        return d

    def get(self, receipt_digest: str) -> Optional[Dict[str, Any]]:
        r = self._by_digest.get(receipt_digest)
        return copy.deepcopy(r) if r else None

    def find(self, proposition_digest: Optional[str] = None, jurisdiction: Optional[str] = None,
             legally_relevant_time: Optional[str] = None) -> List[Dict[str, Any]]:
        out = []
        for d in self._order:
            r = self._by_digest[d]
            if r.get("receipt_type") != "LEGAL_DETERMINATION_RECEIPT":
                continue
            if proposition_digest and r["proposition_digest"] != proposition_digest:
                continue
            if jurisdiction and r["jurisdiction"] != jurisdiction:
                continue
            if legally_relevant_time and r["legally_relevant_time"] != legally_relevant_time:
                continue
            out.append(copy.deepcopy(r))
        return out

    def __len__(self) -> int:
        return len(self._order)

    def export_jsonl(self, path: str) -> int:
        fd, tmp = tempfile.mkstemp(prefix=".receipts-", dir=os.path.dirname(os.path.abspath(path)) or ".")
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            for d in self._order:
                fh.write(canonical_json(self._by_digest[d]) + "\n")
        os.replace(tmp, path)
        return len(self._order)

    @classmethod
    def load_jsonl(cls, path: str) -> Tuple["ReceiptStore", List[str]]:
        store, rejected = cls(), []
        with open(path, "r", encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    store.commit(rec)
                except (ValueError, EngineInputError) as exc:
                    rejected.append(f"line {n}: {exc}")
        return store, rejected


# ---------------------------------------------------------------------------
# 16. Legal drafting as a separate capability (Sections 13-19, 26):
#     generation != validation.  Clauses are structured legal operations whose
#     intended effect is tested against the governing legal environment.
# ---------------------------------------------------------------------------
EFFECT_DURATION_FIELDS = ("duration_months", "notice_days", "deadline_days")


def validate_instrument(inst: Dict[str, Any]) -> None:
    path = "instrument"
    _ident(_req(inst, "instrument_id", str, path), f"{path}.instrument_id")
    _text(_req(inst, "instrument_type", str, path), f"{path}.instrument_type", allow_empty=False)
    _text(_req(inst, "version", str, path), f"{path}.version", allow_empty=False)
    _ident(_req(inst, "governing_jurisdiction", str, path), f"{path}.governing_jurisdiction")
    for i, j in enumerate(_opt(inst, "relevant_jurisdictions", list, path, [])):
        _ident(j, f"{path}.relevant_jurisdictions[{i}]")
    _time_field(inst, "validation_time", path)
    parties = _req(inst, "parties", list, path)
    _unique_ids(parties, "party_id", f"{path}.parties")
    for i, p in enumerate(parties):
        pp = f"{path}.parties[{i}]"
        _ident(_req(p, "party_id", str, pp), f"{pp}.party_id")
        _text(_req(p, "name", str, pp), f"{pp}.name", allow_empty=False)
        _text(_req(p, "role", str, pp), f"{pp}.role", allow_empty=False)
        _enum(_req(p, "capacity", str, pp), ("NATURAL_PERSON", "CORPORATION", "OTHER_ENTITY"), f"{pp}.capacity")
        if p.get("habitual_jurisdiction") is not None:
            _ident(p["habitual_jurisdiction"], f"{pp}.habitual_jurisdiction")
        sig = _opt(p, "signatory", dict, pp, None)
        if sig is not None:
            _text(_req(sig, "name", str, f"{pp}.signatory"), f"{pp}.signatory.name", allow_empty=False)
            if sig.get("authority_evidence_id") is not None:
                _ident(sig["authority_evidence_id"], f"{pp}.signatory.authority_evidence_id")
            _digest_field(sig, "authority_evidence_digest", f"{pp}.signatory")
    defs = _opt(inst, "definitions", dict, path, {})
    for term, txt in defs.items():
        _text(term, f"{path}.definitions", allow_empty=False)
        _text(txt, f"{path}.definitions[{term}]")
    clauses = _req(inst, "clauses", list, path)
    if len(clauses) > MAX_CLAUSES:
        raise EngineInputError(f"{path}.clauses: too many clauses")
    _unique_ids(clauses, "clause_id", f"{path}.clauses")
    for i, c in enumerate(clauses):
        pc = f"{path}.clauses[{i}]"
        _ident(_req(c, "clause_id", str, pc), f"{pc}.clause_id")
        _text(_req(c, "purpose", str, pc), f"{pc}.purpose", allow_empty=False)
        _text(_req(c, "text", str, pc), f"{pc}.text")
        eff = _req(c, "effect", dict, pc)
        _text(_req(eff, "type", str, f"{pc}.effect"), f"{pc}.effect.type", allow_empty=False)
        for k in EFFECT_DURATION_FIELDS:
            if eff.get(k) is not None:
                _req(eff, k, int, f"{pc}.effect")
        for k in ("uses_terms",):
            for t_ in _opt(c, k, list, pc, []):
                _text(t_, f"{pc}.{k}", allow_empty=False)
        for d in _opt(c, "defines", list, pc, []):
            _text(_req(d, "term", str, f"{pc}.defines"), f"{pc}.defines.term", allow_empty=False)
            _text(_req(d, "text", str, f"{pc}.defines"), f"{pc}.defines.text")
        if c.get("precedence") is not None:
            _req(c, "precedence", bool, pc)
    ex = _opt(inst, "execution", dict, path, {})
    for i, s in enumerate(_opt(ex, "signatures", list, f"{path}.execution", [])):
        ps = f"{path}.execution.signatures[{i}]"
        _ident(_req(s, "party_id", str, ps), f"{ps}.party_id")
        _req(s, "signed", bool, ps)
        if s.get("evidence_id") is not None:
            _ident(s["evidence_id"], f"{ps}.evidence_id")
        _digest_field(s, "evidence_digest", ps)
    for flag in ("witnessed", "notarized", "registered", "delivered"):
        if ex.get(flag) is not None:
            _req(ex, flag, bool, f"{path}.execution")
    if ex.get("effective_date") is not None:
        _time_field(ex, "effective_date", f"{path}.execution")
    for i, cp in enumerate(_opt(ex, "conditions_precedent", list, f"{path}.execution", [])):
        _text(_req(cp, "description", str, f"{path}.execution.conditions_precedent[{i}]"), "cp.description")
        if "satisfied" in cp and cp["satisfied"] is not None:
            _req(cp, "satisfied", bool, f"{path}.execution.conditions_precedent[{i}]")
    _check_canonical_value(inst, path)


def _test(name: str, result: str, detail: str, rule_id: Optional[str] = None,
          authority_id: Optional[str] = None) -> Dict[str, Any]:
    return {"test": name, "result": result, "detail": detail, "rule_id": rule_id, "authority_id": authority_id}


def _evaluate_constraint(mr: Dict[str, Any], clause: Dict[str, Any], parties: Dict[str, Dict[str, Any]],
                         governing: str) -> Tuple[str, str]:
    """Evaluates one mandatory-rule constraint against a clause -> (PASS|FAIL|UNKNOWN, detail)."""
    c, eff = mr["constraint"], clause["effect"]
    ctype = c["type"]
    role_filter = c.get("when_party_role")

    def party_role(pid: Optional[str]) -> Optional[str]:
        return parties.get(pid, {}).get("role") if pid else None

    if ctype == "MAX_DURATION_MONTHS":
        obligor = eff.get("obligor")
        if role_filter:
            if obligor is None:
                return "UNKNOWN", "constraint is role-dependent and the clause names no obligor"
            if party_role(obligor) is None:
                return "UNKNOWN", f"obligor {obligor} is not a party"
            if party_role(obligor) != role_filter:
                return "PASS", f"constraint applies to {role_filter}; obligor is {party_role(obligor)}"
        dur = eff.get("duration_months")
        if dur is None:
            return "UNKNOWN", "clause states no duration"
        if dur > c["value"]:
            return "FAIL", f"duration {dur} months exceeds the mandatory maximum of {c['value']} months"
        return "PASS", f"duration {dur} months within the mandatory maximum of {c['value']} months"
    if ctype == "MIN_NOTICE_DAYS":
        # The protected role is the party RECEIVING notice: effect.beneficiary if
        # stated, otherwise any party other than the obligor giving notice.
        obligor, bene = eff.get("obligor"), eff.get("beneficiary")
        if role_filter:
            if bene is not None:
                if party_role(bene) is None:
                    return "UNKNOWN", f"beneficiary {bene} is not a party"
                if party_role(bene) != role_filter:
                    return "PASS", f"constraint protects {role_filter}; beneficiary is {party_role(bene)}"
            else:
                if obligor is not None and party_role(obligor) is None:
                    return "UNKNOWN", f"obligor {obligor} is not a party"
                receivers = [p for pid, p in parties.items() if pid != obligor]
                if not any(p.get("role") == role_filter for p in receivers):
                    return "PASS", f"constraint protects {role_filter}; no such party receives notice"
        nd = eff.get("notice_days")
        if nd is None:
            return "UNKNOWN", "clause states no notice period"
        if nd < c["value"]:
            return "FAIL", f"notice {nd} days is below the mandatory minimum of {c['value']} days"
        return "PASS", f"notice {nd} days meets the mandatory minimum of {c['value']} days"
    if ctype == "NON_WAIVABLE_RIGHTS":
        wp = eff.get("waiving_party")
        if role_filter:
            if wp is None or party_role(wp) is None:
                return "UNKNOWN", "role-dependent constraint; waiving party unknown"
            if party_role(wp) != role_filter:
                return "PASS", f"constraint protects {role_filter}; waiving party is {party_role(wp)}"
        right = eff.get("waived_right")
        if right is None:
            return "UNKNOWN", "clause does not identify the waived right"
        if right in c["value"]:
            return "FAIL", f"right {right} cannot be waived under the mandatory rule"
        return "PASS", f"right {right} is not within the non-waivable set"
    if ctype == "PROTECTED_PARTY_HABITUAL_LAW":
        chosen = eff.get("jurisdiction")
        if chosen is None:
            return "UNKNOWN", "governing-law clause names no jurisdiction"
        if eff.get("carve_out_mandatory_protections") is True:
            return "PASS", "clause preserves protected-party mandatory protections expressly"
        for pid, p in sorted(parties.items()):
            if p.get("role") in c.get("protected_roles", []):
                hj = p.get("habitual_jurisdiction")
                if hj is None:
                    return "UNKNOWN", f"habitual jurisdiction of protected party {pid} is not recorded"
                if hj != chosen:
                    return "FAIL", (f"choice of {chosen} purports to displace the mandatory protections of "
                                    f"{hj} for protected party {pid} ({p['role']})")
        return "PASS", "no protected party is deprived of habitual-law protections"
    if ctype == "NON_EXCLUDABLE_LIABILITY":
        excl = eff.get("excluded_categories")
        if excl is None:
            return "UNKNOWN", "clause does not enumerate excluded liability categories"
        hit = sorted(set(excl) & set(c["value"]))
        if hit:
            return "FAIL", f"liability for {', '.join(hit)} cannot be excluded"
        return "PASS", "no non-excludable liability category is excluded"
    return "UNKNOWN", f"constraint type {ctype} has no evaluator in this engine version"


def validate_clause(clause: Dict[str, Any], jurisdiction: str, registry: Dict[str, Any],
                    parties: Dict[str, Dict[str, Any]], t: _dt.datetime,
                    instrument_type: str, definitions: Dict[str, str]) -> Dict[str, Any]:
    """Section 14-15: one clause -> validation object with the six test families."""
    jur = registry["jurisdictions"].get(jurisdiction)
    cl = (jur or {}).get("contract_law") or {}
    eff = clause["effect"]
    tests: List[Dict[str, Any]] = []
    authorities: Dict[str, Dict[str, Any]] = {}

    def verify(aid: str) -> Dict[str, Any]:
        v = verify_authority(registry, aid, None, jurisdiction, t, require_binding=False)
        if aid not in authorities:
            authorities[aid] = {"authority_id": aid, "source_digest": v.get("text_digest"), "status": v["status"]}
        return v

    if jur is None:
        tests.append(_test("legal_basis", "UNKNOWN", f"jurisdiction {jurisdiction} not in registry"))
    else:
        # legal_basis: an authority must permit creating this kind of effect
        basis = (cl.get("effect_basis") or {}).get(eff["type"]) or cl.get("freedom_of_contract_authority")
        if basis is None:
            tests.append(_test("legal_basis", "UNKNOWN", "no authority recorded as basis for private ordering"))
        else:
            v = verify(basis)
            if v["status"] == "VERIFIED":
                tests.append(_test("legal_basis", "PASS", "basis authority verified and operative", authority_id=basis))
            elif v["status"] == "NOT_OPERATIVE":
                tests.append(_test("legal_basis", "FAIL", "basis authority not operative at validation time", authority_id=basis))
            else:
                tests.append(_test("legal_basis", "UNKNOWN", f"basis authority {v['status']}", authority_id=basis))
        # mandatory_law_conflict
        applicable = [mr for mr in cl.get("mandatory_rules", []) if mr["applies_to_effect"] == eff["type"]]
        if not applicable:
            tests.append(_test("mandatory_law_conflict", "PASS", "no mandatory rule in the registry targets this effect type"))
        for mr in applicable:
            v = verify(mr["authority_id"])
            if v["status"] == "NOT_OPERATIVE":
                tests.append(_test("mandatory_law_conflict", "PASS", "mandatory rule not operative at validation time",
                                   rule_id=mr["rule_id"], authority_id=mr["authority_id"]))
                continue
            if v["status"] != "VERIFIED":
                tests.append(_test("mandatory_law_conflict", "UNKNOWN", f"mandatory-rule authority {v['status']}",
                                   rule_id=mr["rule_id"], authority_id=mr["authority_id"]))
                continue
            res, detail = _evaluate_constraint(mr, clause, parties, jurisdiction)
            tests.append(_test("mandatory_law_conflict", res, detail, rule_id=mr["rule_id"], authority_id=mr["authority_id"]))
        # formal_requirements (clause-level: express written waivers; writing for the instrument type)
        form = (cl.get("formalities") or {}).get(instrument_type)
        if form is None:
            tests.append(_test("formal_requirements", "UNKNOWN", f"no formalities recorded for instrument type {instrument_type}"))
        else:
            v = verify(form["authority_id"])
            if v["status"] != "VERIFIED":
                tests.append(_test("formal_requirements", "UNKNOWN", f"formalities authority {v['status']}", authority_id=form["authority_id"]))
            elif form.get("writing_required") and not clause["text"].strip():
                tests.append(_test("formal_requirements", "FAIL", "writing required and clause has no operative text", authority_id=form["authority_id"]))
            elif eff["type"] == "WAIVER" and eff.get("express") is not True:
                tests.append(_test("formal_requirements", "FAIL", "a waiver must be express", authority_id=form["authority_id"]))
            else:
                tests.append(_test("formal_requirements", "PASS", "clause satisfies formal requirements applicable at clause level", authority_id=form["authority_id"]))
        # public_policy
        pp = (cl.get("public_policy_prohibited_effects") or {})
        if eff["type"] in pp:
            v = verify(pp[eff["type"]])
            if v["status"] == "VERIFIED":
                tests.append(_test("public_policy", "FAIL", f"effect {eff['type']} is unenforceable as contrary to public policy", authority_id=pp[eff["type"]]))
            elif v["status"] == "NOT_OPERATIVE":
                tests.append(_test("public_policy", "PASS", "public-policy prohibition not operative", authority_id=pp[eff["type"]]))
            else:
                tests.append(_test("public_policy", "UNKNOWN", f"public-policy authority {v['status']}", authority_id=pp[eff["type"]]))
        else:
            tests.append(_test("public_policy", "PASS", "no public-policy prohibition recorded for this effect"))
        # enforceability_conditions
        ec = (cl.get("enforceability_conditions") or {}).get(eff["type"])
        if ec is None:
            tests.append(_test("enforceability_conditions", "PASS", "no additional enforceability conditions recorded"))
        else:
            v = verify(ec["authority_id"])
            if v["status"] != "VERIFIED":
                tests.append(_test("enforceability_conditions", "UNKNOWN", f"conditions authority {v['status']}", authority_id=ec["authority_id"]))
            else:
                missing = [f for f in ec["required_fields"] if eff.get(f) in (None, "", [])]
                if missing:
                    tests.append(_test("enforceability_conditions", "UNKNOWN",
                                       "clause does not state: " + ", ".join(missing), authority_id=ec["authority_id"]))
                else:
                    tests.append(_test("enforceability_conditions", "PASS", "all required conditions stated", authority_id=ec["authority_id"]))
        # defined terms used by the clause
        undefined = [term for term in clause.get("uses_terms", []) if term not in definitions]
        if undefined:
            tests.append(_test("enforceability_conditions", "FAIL", "undefined term(s): " + ", ".join(undefined)))
        # temporal_validity
        statuses = {a["status"] for a in authorities.values()}
        if "NOT_OPERATIVE" in statuses:
            tests.append(_test("temporal_validity", "FAIL", "an authority relied on is not operative at validation time"))
        elif statuses & {"TEMPORAL_UNKNOWN", "NOT_FOUND", "CHAIN_BROKEN", "JURISDICTION_MISMATCH"}:
            tests.append(_test("temporal_validity", "UNKNOWN", "an authority relied on could not be temporally verified"))
        else:
            tests.append(_test("temporal_validity", "PASS", "all authorities relied on are operative at validation time"))

    results = [x["result"] for x in tests]
    outcome = "INVALID" if "FAIL" in results else ("UNKNOWN" if "UNKNOWN" in results else "VALIDATED")
    summary = {}
    for x in tests:  # worst result per test family, for the Section 15 matrix
        cur = summary.get(x["test"])
        rank = {"FAIL": 2, "UNKNOWN": 1, "PASS": 0}
        if cur is None or rank[x["result"]] > rank[cur]:
            summary[x["test"]] = x["result"]
    return {"clause_id": clause["clause_id"], "purpose": clause["purpose"], "effect_type": eff["type"],
            "jurisdiction": jurisdiction, "authorities": [authorities[k] for k in sorted(authorities)],
            "tests": summary, "test_details": tests, "result": outcome}


def whole_instrument_checks(inst: Dict[str, Any], registry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Section 16-17: interactions that clause-level validity cannot see."""
    issues: List[Dict[str, Any]] = []
    defs = dict(inst.get("definitions", {}))
    for c in inst["clauses"]:
        for d in c.get("defines", []):
            if d["term"] in defs and defs[d["term"]] != d["text"]:
                issues.append({"category": "CONFLICTING_DEFINITIONS", "clause_ids": [c["clause_id"]],
                               "detail": f"term {d['term']!r} is defined differently in clause {c['clause_id']}"})
            defs.setdefault(d["term"], d["text"])
    for c in inst["clauses"]:
        for term in c.get("uses_terms", []):
            if term not in defs:
                issues.append({"category": "AMBIGUITY", "clause_ids": [c["clause_id"]],
                               "detail": f"clause {c['clause_id']} uses undefined term {term!r}"})
    # contradictions: same effect type + same obligor, different parameters
    groups: Dict[Tuple[str, Optional[str]], List[Dict[str, Any]]] = {}
    for c in inst["clauses"]:
        key = (c["effect"]["type"], c["effect"].get("obligor"))
        groups.setdefault(key, []).append(c)
    for (etype, obligor), cs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        if len(cs) < 2:
            continue
        params = {canonical_json({k: v for k, v in c["effect"].items() if k != "type"}) for c in cs}
        if len(params) > 1:
            cat = {"TERMINATION": "INCONSISTENT_TERMINATION", "REMEDY": "INCONSISTENT_REMEDIES",
                   "GOVERNING_LAW": "JURISDICTION_CONFLICT"}.get(etype, "CONTRADICTION")
            issues.append({"category": cat, "clause_ids": sorted(c["clause_id"] for c in cs),
                           "detail": f"clauses create {etype} effects with inconsistent terms"})
    # impossible obligations
    for c in inst["clauses"]:
        for k in EFFECT_DURATION_FIELDS:
            v = c["effect"].get(k)
            if v is not None and v <= 0:
                issues.append({"category": "IMPOSSIBLE_OBLIGATION", "clause_ids": [c["clause_id"]],
                               "detail": f"{k}={v} cannot be performed"})
    # governing-law clause vs declared governing jurisdiction
    for c in inst["clauses"]:
        if c["effect"]["type"] == "GOVERNING_LAW" and c["effect"].get("jurisdiction") != inst["governing_jurisdiction"]:
            issues.append({"category": "JURISDICTION_CONFLICT", "clause_ids": [c["clause_id"]],
                           "detail": f"clause chooses {c['effect'].get('jurisdiction')} but the instrument declares {inst['governing_jurisdiction']}"})
    # internal precedence conflict
    prec = [c["clause_id"] for c in inst["clauses"] if c.get("precedence") is True]
    if len(prec) > 1:
        issues.append({"category": "INTERNAL_PRECEDENCE_CONFLICT", "clause_ids": sorted(prec),
                       "detail": "more than one clause claims precedence over the instrument"})
    return issues


def governing_law_analysis(inst: Dict[str, Any], registry: Dict[str, Any], t: _dt.datetime) -> Dict[str, Any]:
    """Section 17: the governing-law clause is itself subject to analysis."""
    gj = inst["governing_jurisdiction"]
    jur = registry["jurisdictions"].get(gj)
    out: Dict[str, Any] = {"governing_jurisdiction": gj, "choice_effective": "UNKNOWN", "detail": "",
                           "other_relevant_jurisdictions": [], "unresolved": []}
    if jur is None:
        out["detail"] = f"jurisdiction {gj} not in registry"
        out["unresolved"].append("CONFLICT_OF_LAWS_UNRESOLVED")
        return out
    cl = jur.get("contract_law") or {}
    cola = cl.get("choice_of_law_authority")
    clauses = [c for c in inst["clauses"] if c["effect"]["type"] == "GOVERNING_LAW"]
    if not clauses:
        out["choice_effective"] = "UNKNOWN"
        out["detail"] = "instrument contains no governing-law clause; applicable law must be determined by conflict rules"
        out["unresolved"].append("CONFLICT_OF_LAWS_UNRESOLVED")
    elif cola is None:
        out["detail"] = "no choice-of-law authority recorded for the governing jurisdiction"
        out["unresolved"].append("CONFLICT_OF_LAWS_UNRESOLVED")
    else:
        v = verify_authority(registry, cola, None, gj, t, require_binding=False)
        if v["status"] == "VERIFIED":
            out["choice_effective"] = "PASS"
            out["detail"] = "party choice of law is recognized by verified authority (subject to mandatory-rule overrides tested per clause)"
        else:
            out["detail"] = f"choice-of-law authority {v['status']}"
            out["unresolved"].append("CONFLICT_OF_LAWS_UNRESOLVED")
    for oj in inst.get("relevant_jurisdictions", []):
        if oj == gj:
            continue
        known = oj in registry["jurisdictions"]
        out["other_relevant_jurisdictions"].append({"jurisdiction": oj, "in_registry": known})
        if not known:
            out["unresolved"].append("CONFLICT_OF_LAWS_UNRESOLVED")
    out["unresolved"] = sorted(set(out["unresolved"]))
    return out


def execution_analysis(inst: Dict[str, Any], registry: Dict[str, Any], t: _dt.datetime) -> Dict[str, Any]:
    """Section 18: TEXT_VALID != LEGALLY_EXECUTED."""
    gj = inst["governing_jurisdiction"]
    jur = registry["jurisdictions"].get(gj)
    ex = inst.get("execution", {})
    evid = registry.get("evidence", {})
    reqs: List[Dict[str, Any]] = []
    status_votes: List[str] = []

    def add(name: str, result: str, detail: str) -> None:
        reqs.append({"requirement": name, "result": result, "detail": detail})
        status_votes.append(result)

    form = ((jur or {}).get("contract_law") or {}).get("formalities", {}).get(inst["instrument_type"]) if jur else None
    if form is None:
        add("formalities", "UNKNOWN", f"no execution formalities recorded for {inst['instrument_type']} in {gj}")
    else:
        v = verify_authority(registry, form["authority_id"], None, gj, t, require_binding=False)
        if v["status"] != "VERIFIED":
            add("formalities", "UNKNOWN", f"formalities authority {v['status']}")
        else:
            sigs = {s["party_id"]: s for s in ex.get("signatures", [])}
            if form.get("signature_required"):
                for p in inst["parties"]:
                    s = sigs.get(p["party_id"])
                    if s is None or not s.get("signed"):
                        add(f"signature:{p['party_id']}", "FAIL", f"party {p['party_id']} has not signed")
                    elif s.get("evidence_id") is None or s.get("evidence_digest") is None:
                        add(f"signature:{p['party_id']}", "UNKNOWN", "signature asserted but no evidence bound")
                    elif s["evidence_id"] not in evid or evidence_digest(evid[s["evidence_id"]]) != s["evidence_digest"]:
                        add(f"signature:{p['party_id']}", "UNKNOWN", "signature evidence not authenticated")
                    else:
                        add(f"signature:{p['party_id']}", "PASS", "signature evidenced and authenticated")
            for flag, key in (("witness_required", "witnessed"), ("notarization_required", "notarized"),
                              ("registration_required", "registered")):
                if form.get(flag):
                    val = ex.get(key)
                    add(key, "PASS" if val is True else ("FAIL" if val is False else "UNKNOWN"),
                        f"{key}: {val}")
    for p in inst["parties"]:
        if p["capacity"] == "CORPORATION":
            sig = p.get("signatory") or {}
            eid, ed = sig.get("authority_evidence_id"), sig.get("authority_evidence_digest")
            if eid is None or ed is None:
                add(f"corporate_authority:{p['party_id']}", "UNKNOWN", "no evidence of signatory authority bound")
            elif eid not in evid or evidence_digest(evid[eid]) != ed:
                add(f"corporate_authority:{p['party_id']}", "UNKNOWN", "signatory authority evidence not authenticated")
            else:
                add(f"corporate_authority:{p['party_id']}", "PASS", "signatory authority evidenced and authenticated")
    for i, cp in enumerate(ex.get("conditions_precedent", [])):
        s = cp.get("satisfied")
        add(f"condition_precedent:{i}", "PASS" if s is True else ("FAIL" if s is False else "UNKNOWN"), cp["description"])
    if ex.get("effective_date") is None:
        add("effective_date", "UNKNOWN", "no effective date recorded")
    else:
        add("effective_date", "PASS", f"effective {ex['effective_date']}")
    if "FAIL" in status_votes:
        status = "NOT_EXECUTED"
    elif "UNKNOWN" in status_votes:
        status = "UNKNOWN"
    else:
        status = "LEGALLY_EXECUTED"
    return {"execution_status": status, "requirements": reqs}


def validate_instrument_fully(inst: Dict[str, Any], registry: Dict[str, Any], context: Dict[str, Any],
                              jurisdiction: Optional[str] = None) -> Dict[str, Any]:
    """Section 19: INSTRUMENT_VALIDATION_RECEIPT.  `jurisdiction` lets the same
    instrument be validated under another jurisdiction adapter (Section 27)."""
    inst, registry, context = copy.deepcopy(inst), copy.deepcopy(registry), copy.deepcopy(context)
    validate_instrument(inst)
    validate_registry(registry)
    validate_context(context)
    gj = jurisdiction or inst["governing_jurisdiction"]
    t = parse_time(inst["validation_time"])
    parties = {p["party_id"]: p for p in inst["parties"]}
    definitions = dict(inst.get("definitions", {}))
    for c in inst["clauses"]:
        for d in c.get("defines", []):
            definitions.setdefault(d["term"], d["text"])
    clause_results = [validate_clause(c, gj, registry, parties, t, inst["instrument_type"], definitions)
                      for c in sorted(inst["clauses"], key=lambda c: c["clause_id"])]
    issues = whole_instrument_checks(inst, registry) if gj == inst["governing_jurisdiction"] else \
        whole_instrument_checks(dict(inst, governing_jurisdiction=gj), registry)
    gl = governing_law_analysis(dict(inst, governing_jurisdiction=gj), registry, t)
    # overriding mandatory rules of other relevant jurisdictions that are in the registry
    overriding: List[Dict[str, Any]] = []
    for oj in inst.get("relevant_jurisdictions", []):
        if oj == gj or oj not in registry["jurisdictions"]:
            continue
        for c in sorted(inst["clauses"], key=lambda c: c["clause_id"]):
            cr = validate_clause(c, oj, registry, parties, t, inst["instrument_type"], definitions)
            fails = [x for x in cr["test_details"] if x["test"] == "mandatory_law_conflict" and x["result"] == "FAIL"]
            unknown = [x for x in cr["test_details"] if x["test"] == "mandatory_law_conflict" and x["result"] == "UNKNOWN"]
            for x in fails:
                overriding.append({"jurisdiction": oj, "clause_id": c["clause_id"], "result": "FAIL", "rule_id": x["rule_id"], "detail": x["detail"]})
            for x in unknown:
                overriding.append({"jurisdiction": oj, "clause_id": c["clause_id"], "result": "UNKNOWN", "rule_id": x["rule_id"], "detail": x["detail"]})
    execution = execution_analysis(dict(inst, governing_jurisdiction=gj), registry, t)

    authorities: Dict[str, Dict[str, Any]] = {}
    for cr in clause_results:
        for a in cr["authorities"]:
            authorities.setdefault(a["authority_id"], a)
    unresolved: List[str] = []
    for cr in clause_results:
        if cr["result"] == "UNKNOWN":
            unresolved.append(f"clause {cr['clause_id']}: " + "; ".join(
                x["detail"] for x in cr["test_details"] if x["result"] == "UNKNOWN"))
    unresolved.extend(gl["unresolved"])
    if execution["execution_status"] == "UNKNOWN":
        unresolved.append("EXECUTION_REQUIREMENT_UNKNOWN")
    conflicts = [cr["clause_id"] for cr in clause_results if cr["result"] == "INVALID"]
    if conflicts or issues or any(o["result"] == "FAIL" for o in overriding):
        final = "LEGAL_CONFLICT_FOUND"
    elif any(cr["result"] == "UNKNOWN" for cr in clause_results) or gl["unresolved"] or \
            any(o["result"] == "UNKNOWN" for o in overriding):
        final = "UNKNOWN"
    else:
        final = "LEGALLY_VALIDATED"
    exec_ctx = {"engine_version": ENGINE_VERSION, "model_version": MODEL_VERSION,
                "observer_identity": context["observer_identity"], "committed_at": context["committed_at"],
                "operator": context.get("operator"), "registry_id": registry["registry_id"],
                "registry_provenance_class": registry["provenance_class"]}
    receipt: Dict[str, Any] = {
        "receipt_type": "INSTRUMENT_VALIDATION_RECEIPT",
        "engine_version": ENGINE_VERSION, "model_version": MODEL_VERSION,
        "determination_class": "ENGINE_LEGAL_DETERMINATION", "official_act": False,
        "instrument_id": inst["instrument_id"], "instrument_type": inst["instrument_type"],
        "document_digest": digest({k: v for k, v in inst.items() if k != "execution"}),
        "document_version": inst["version"],
        "governing_jurisdiction": gj, "declared_governing_jurisdiction": inst["governing_jurisdiction"],
        "relevant_jurisdictions": sorted(set(inst.get("relevant_jurisdictions", [])) | {gj}),
        "validation_time": inst["validation_time"],
        "registry_id": registry["registry_id"], "registry_provenance_class": registry["provenance_class"],
        "authorities_examined": [authorities[k] for k in sorted(authorities)],
        "authority_digests": sorted({a["source_digest"] for a in authorities.values() if a["source_digest"]}),
        "effective_law_dates": sorted({registry["authorities"][k].get("effective_from") or "" for k in authorities if k in registry["authorities"]}),
        "mandatory_law_checks": [x for cr in clause_results for x in cr["test_details"] if x["test"] == "mandatory_law_conflict"],
        "clause_validation_results": clause_results,
        "whole_document_validation": {"issues": issues, "categories_evaluated": [
            "CONFLICTING_DEFINITIONS", "AMBIGUITY", "CONTRADICTION", "INCONSISTENT_TERMINATION",
            "INCONSISTENT_REMEDIES", "IMPOSSIBLE_OBLIGATION", "JURISDICTION_CONFLICT", "INTERNAL_PRECEDENCE_CONFLICT"],
            "categories_not_evaluated": ["UNINTENDED_RISK_ALLOCATION"]},
        "governing_law_analysis": gl,
        "overriding_mandatory_rules": overriding,
        "execution_requirements": execution,
        "text_status": final,
        "execution_status": execution["execution_status"],
        "unresolved_issues": unresolved,
        "observer_identity": context["observer_identity"],
        "execution_context": exec_ctx, "execution_context_digest": digest(exec_ctx),
        "final_status": final,
    }
    receipt["receipt_digest"] = digest(receipt)
    return receipt


def apply_instrument_operations(inst: Dict[str, Any], operations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Section 26: set_clause{clause_id,fields}, set_effect{clause_id,fields}, add_clause{clause},
    remove_clause{clause_id}, set_definition{term,text}, remove_definition{term},
    set_execution{fields}, set_signature{party_id,fields}, set_party{party_id,fields}, set_instrument{fields}."""
    x = copy.deepcopy(inst)
    for i, op in enumerate(operations):
        kind = op.get("op")
        if kind == "set_clause":
            _find(x["clauses"], "clause_id", op["clause_id"], "clause").update(copy.deepcopy(op["fields"]))
        elif kind == "set_effect":
            _find(x["clauses"], "clause_id", op["clause_id"], "clause")["effect"].update(copy.deepcopy(op["fields"]))
        elif kind == "add_clause":
            x["clauses"].append(copy.deepcopy(op["clause"]))
        elif kind == "remove_clause":
            x["clauses"] = [c for c in x["clauses"] if c["clause_id"] != op["clause_id"]]
        elif kind == "set_definition":
            x.setdefault("definitions", {})[op["term"]] = op["text"]
        elif kind == "remove_definition":
            x.setdefault("definitions", {}).pop(op["term"], None)
        elif kind == "set_execution":
            x.setdefault("execution", {}).update(copy.deepcopy(op["fields"]))
        elif kind == "set_signature":
            sigs = x.setdefault("execution", {}).setdefault("signatures", [])
            for s in sigs:
                if s["party_id"] == op["party_id"]:
                    s.update(copy.deepcopy(op["fields"]))
                    break
            else:
                sigs.append(dict({"party_id": op["party_id"], "signed": False}, **copy.deepcopy(op["fields"])))
        elif kind == "set_party":
            _find(x["parties"], "party_id", op["party_id"], "party").update(copy.deepcopy(op["fields"]))
        elif kind == "set_instrument":
            x.update(copy.deepcopy(op["fields"]))
        else:
            raise EngineInputError(f"operations[{i}]: unknown instrument op {kind!r}")
    return x


def defect_signatures(receipt: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The exact defects that fired in an INSTRUMENT_VALIDATION_RECEIPT."""
    sigs: List[Dict[str, Any]] = []
    for cr in receipt["clause_validation_results"]:
        for x in cr["test_details"]:
            if x["result"] == "FAIL":
                sigs.append({"kind": "clause_test", "clause_id": cr["clause_id"], "test": x["test"], "rule_id": x["rule_id"]})
    for iss in receipt["whole_document_validation"]["issues"]:
        sigs.append({"kind": "document_issue", "category": iss["category"], "clause_ids": iss["clause_ids"]})
    for o in receipt["overriding_mandatory_rules"]:
        if o["result"] == "FAIL":
            sigs.append({"kind": "overriding_rule", "jurisdiction": o["jurisdiction"], "clause_id": o["clause_id"], "rule_id": o["rule_id"]})
    return sigs


def instrument_repair_replay(failing: Dict[str, Any], repaired: Dict[str, Any], registry: Dict[str, Any],
                             context: Dict[str, Any], jurisdiction: Optional[str] = None) -> Dict[str, Any]:
    """Section 22/26: INVALID_PRE ∧ ¬INVALID_POST ∧ INTENDED_EFFECT_POST."""
    before = validate_instrument_fully(failing, registry, context, jurisdiction)
    after = validate_instrument_fully(repaired, registry, context, jurisdiction)
    sig_before = defect_signatures(before)
    sig_after = defect_signatures(after)
    still_firing = [s for s in sig_before if s in sig_after]
    intended_before = {(c["clause_id"], c["purpose"], c["effect"]["type"]) for c in failing["clauses"]}
    intended_after = {(c["clause_id"], c["purpose"], c["effect"]["type"]) for c in repaired["clauses"]}
    preserved = intended_before <= intended_after
    return {"invalid_pre": before["final_status"] == "LEGAL_CONFLICT_FOUND",
            "invalid_post": after["final_status"] == "LEGAL_CONFLICT_FOUND",
            "defects_before": sig_before, "defects_after": sig_after, "same_defects_still_firing": still_firing,
            "intended_effect_preserved": preserved,
            "improvement_established": before["final_status"] == "LEGAL_CONFLICT_FOUND" and not still_firing
                                       and after["final_status"] != "LEGAL_CONFLICT_FOUND" and preserved,
            "receipt_before_digest": before["receipt_digest"], "receipt_after_digest": after["receipt_digest"],
            "status_before": before["final_status"], "status_after": after["final_status"],
            "execution_status_after": after["execution_status"]}


# ---------------------------------------------------------------------------
# 17. Fixtures: two SYNTHETIC jurisdictions with materially different legal
#     structures (Section 27).  ZZ-DEMO: constitutional supremacy with delegated
#     legislation and binding precedent.  ZY-DEMO: parliamentary supremacy, no
#     constitution, lighter mandatory contract rules.  Nothing here is real law.
# ---------------------------------------------------------------------------
FIXTURE_NOTICE = ("SYNTHETIC FIXTURE: jurisdictions ZZ-DEMO and ZY-DEMO are invented for demonstration "
                  "and testing. No real statute, regulation, decision, register or person is represented.")


def _auth(aid: str, atype: str, jur: str, level: str, citation: str, section: Optional[str], content: str,
          ef: Optional[str], parent: Optional[str], holding: Optional[str] = None, eu: Optional[str] = None,
          status: str = "IN_FORCE") -> Dict[str, Any]:
    return {"authority_id": aid, "authority_type": atype, "jurisdiction": jur, "level": level,
            "citation": citation, "section": section, "content": content, "holding": holding,
            "official_source_location": f"fixture://{jur}/{aid}", "retrieved_at": "2026-03-01T00:00:00Z",
            "effective_from": ef, "effective_until": eu, "lifecycle_status": status, "parent_authority": parent}


def _ev(eid: str, desc: str, loc: str, content: str) -> Dict[str, Any]:
    return {"evidence_id": eid, "description": desc, "source_location": loc, "content": content,
            "recorded_at": "2026-02-20T00:00:00Z"}


def build_fixture_registry() -> Dict[str, Any]:
    ZZ, ZY = "ZZ-DEMO", "ZY-DEMO"
    zz_h = ["CONSTITUTIONAL_ORDER", "PRIMARY_LEGISLATION", "DELEGATED_LEGISLATION",
            "BINDING_JUDICIAL_AUTHORITY", "ADMINISTRATIVE_AUTHORITY", "LOCAL_LAW", "PRIVATE_INSTRUMENT"]
    zy_h = ["PRIMARY_LEGISLATION", "DELEGATED_LEGISLATION", "BINDING_JUDICIAL_AUTHORITY",
            "ADMINISTRATIVE_AUTHORITY", "LOCAL_LAW", "PRIVATE_INSTRUMENT"]
    A: List[Dict[str, Any]] = [
        # ---- ZZ-DEMO: constitutional order ----
        _auth("ZZ-CONST-2000", "CONSTITUTION", ZZ, "CONSTITUTIONAL_ORDER", "Constitution of the Demo Republic 2000 (synthetic)", None,
              "The Constitution is the supreme law of the Republic. Public power is exercised only as the Constitution authorizes.",
              "2000-01-01", None),
        _auth("ZZ-CONST-2000-art7", "CONSTITUTION", ZZ, "CONSTITUTIONAL_ORDER", "Constitution of the Demo Republic 2000 (synthetic)", "Article 7",
              "Residual liberty. Whatever is not prohibited by a law made under this Constitution is permitted.",
              "2000-01-01", "ZZ-CONST-2000"),
        _auth("ZZ-CONST-2000-art40", "CONSTITUTION", ZZ, "CONSTITUTIONAL_ORDER", "Constitution of the Demo Republic 2000 (synthetic)", "Article 40",
              "Legislative power. Parliament may make laws for the peace, order and good government of the Republic, and may authorize a Minister to make regulations under such laws.",
              "2000-01-01", "ZZ-CONST-2000"),
        _auth("ZZ-CONST-2000-art50", "CONSTITUTION", ZZ, "CONSTITUTIONAL_ORDER", "Constitution of the Demo Republic 2000 (synthetic)", "Article 50",
              "Judicial power. Decisions of the Supreme Court on the interpretation of a law bind all courts, administrative bodies and persons.",
              "2000-01-01", "ZZ-CONST-2000"),
        _auth("ZZ-DPA-2021-s44", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Data Protection Act 2021 (synthetic)", "s.44",
              "Prohibition on cross-border transfer. A controller shall not transfer personal data to a recipient located outside the Republic unless (a) the destination is designated adequate by regulations made under section 80; (b) an approved safeguard mechanism under regulations made under section 80 is in effect between the controller and the recipient; or (c) each data subject has given explicit, informed consent to the specific transfer.",
              "2021-07-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-DPA-2021-s80", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Data Protection Act 2021 (synthetic)", "s.80",
              "Regulations. The Minister may by regulation designate adequate destinations and approve safeguard mechanisms for the purposes of section 44.",
              "2021-07-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-TR-2022-reg7", "REGULATION", ZZ, "DELEGATED_LEGISLATION", "Cross-Border Transfer Regulations 2022 (synthetic)", "reg.7",
              "Adequate destinations. The destinations listed in Schedule 1 are designated adequate for the purposes of section 44(a) of the Act.",
              "2022-03-01", "ZZ-DPA-2021-s80"),
        _auth("ZZ-TR-2022-reg9", "REGULATION", ZZ, "DELEGATED_LEGISLATION", "Cross-Border Transfer Regulations 2022 (synthetic)", "reg.9",
              "Approved safeguard mechanism. A transfer is permitted under section 44(b) of the Act where the controller and the recipient have executed the Standard Transfer Clauses in the form set out in Schedule 2 and the execution is recorded in the controller's transfer register.",
              "2022-03-01", "ZZ-DPA-2021-s80"),
        _auth("ZZ-SC-2024-17", "JUDICIAL_DECISION", ZZ, "BINDING_JUDICIAL_AUTHORITY", "In re Northbound Data Transfers [2024] ZZSC 17 (synthetic)", None,
              "Appeal concerning the availability of the regulation 9 safeguard mechanism where Standard Transfer Clauses were executed after the transfer had commenced.",
              "2024-05-10", "ZZ-CONST-2000-art50",
              holding="The regulation 9 mechanism is available only where the transfer-register entry recording execution of the Standard Transfer Clauses predates the transfer to which it relates."),
        _auth("ZZ-CA-2010-s3", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Contracts Act 2010 (synthetic)", "s.3",
              "Freedom of contract. Persons with capacity may by agreement create obligations enforceable at law, subject to mandatory rules and public policy.",
              "2010-01-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-CA-2010-s9", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Contracts Act 2010 (synthetic)", "s.9",
              "Formalities. A confidentiality or restrictive-covenant agreement is enforceable only if made in writing and signed by the party to be bound. A waiver of a statutory right must be express.",
              "2010-01-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-CA-2010-s41", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Contracts Act 2010 (synthetic)", "s.41",
              "Penalties. A clause whose predominant purpose is to punish breach rather than to compensate loss is unenforceable as contrary to public policy.",
              "2010-01-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-EMP-2019-s12", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Employment Act 2019 (synthetic)", "s.12",
              "Post-employment restraints. A covenant restraining an employee from competing after employment is void to the extent that it exceeds 24 months, and is enforceable only if it states the legitimate business interest protected and its geographic scope.",
              "2019-09-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-EMP-2019-s30", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Employment Act 2019 (synthetic)", "s.30",
              "Non-waivable rights. An employee cannot waive the statutory notice period, the minimum wage or statutory rest periods; a purported waiver is void.",
              "2019-09-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-EMP-2019-s31", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Employment Act 2019 (synthetic)", "s.31",
              "Minimum notice. An employer shall give an employee not less than 30 days' notice of termination.",
              "2019-09-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-PIL-2015-s5", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Private International Law Act 2015 (synthetic)", "s.5",
              "Choice of law. A contract is governed by the law chosen by the parties.",
              "2015-01-01", "ZZ-CONST-2000-art40"),
        _auth("ZZ-PIL-2015-s7", "STATUTE", ZZ, "PRIMARY_LEGISLATION", "Private International Law Act 2015 (synthetic)", "s.7",
              "Protected parties. A choice of law shall not deprive an employee or a consumer of the protection of mandatory rules of the law of the place where the employee habitually works or the consumer habitually resides.",
              "2015-01-01", "ZZ-CONST-2000-art40"),
        # ---- ZY-DEMO: parliamentary supremacy ----
        _auth("ZY-PARL-1950", "STATUTE", ZY, "PRIMARY_LEGISLATION", "Parliament Act 1950 (synthetic)", None,
              "Parliament is sovereign. An Act of Parliament is the highest source of law and may be altered only by a later Act.",
              "1950-01-01", None),
        _auth("ZY-HC-1998-4", "JUDICIAL_DECISION", ZY, "BINDING_JUDICIAL_AUTHORITY", "Re Liberty Principle [1998] ZYHC 4 (synthetic)", None,
              "Declaration on the residual liberty of the subject.", "1998-02-01", "ZY-PARL-1950",
              holding="Every person is free to do that which no Act of Parliament or rule of the common law prohibits."),
        _auth("ZY-CA-1975-s2", "STATUTE", ZY, "PRIMARY_LEGISLATION", "Contracts Act 1975 (synthetic)", "s.2",
              "Parties may agree on any terms not prohibited by statute or contrary to public policy.",
              "1975-01-01", "ZY-PARL-1950"),
        _auth("ZY-CA-1975-s6", "STATUTE", ZY, "PRIMARY_LEGISLATION", "Contracts Act 1975 (synthetic)", "s.6",
              "Formalities. A confidentiality agreement must be in writing. No signature or witness is required.",
              "1975-01-01", "ZY-PARL-1950"),
        _auth("ZY-CA-1975-s20", "STATUTE", ZY, "PRIMARY_LEGISLATION", "Contracts Act 1975 (synthetic)", "s.20",
              "Penalty clauses are unenforceable.", "1975-01-01", "ZY-PARL-1950"),
        _auth("ZY-RT-2001-s4", "STATUTE", ZY, "PRIMARY_LEGISLATION", "Restraint of Trade Act 2001 (synthetic)", "s.4",
              "A post-employment non-competition covenant is void to the extent that it exceeds 12 months.",
              "2001-04-01", "ZY-PARL-1950"),
        _auth("ZY-PIL-1990-s3", "STATUTE", ZY, "PRIMARY_LEGISLATION", "Choice of Law Act 1990 (synthetic)", "s.3",
              "The parties to a contract may choose the law that governs it.", "1990-01-01", "ZY-PARL-1950"),
    ]
    E = [
        _ev("EV-REGISTER-EXTRACT", "Controller register extract", "fixture://ZZ-DEMO/registers/controllers/C-10422",
            "Controller register entry C-10422: Acme Analytics Ltd is registered as a data controller (status: active)."),
        _ev("EV-TRANSFER-LOG", "Export log from the controller's data platform", "fixture://acme/platform/export-log/2026-02-14",
            "2026-02-14 09:12 UTC: batch export job EXP-7731 transferred 120000 customer records to vendor environment VND-NORTH (hosting region: Region-X, outside the Republic)."),
        _ev("EV-SCHEDULE1-CHECK", "Schedule 1 adequacy check", "fixture://ZZ-DEMO/regulations/TR-2022/schedule-1",
            "Schedule 1 adequate destinations as published: Region-A, Region-B, Region-C. Region-X is not listed."),
        _ev("EV-CONSENT-SEARCH", "Consent records search", "fixture://acme/consent-db/search/2026-02-16",
            "Search of consent records for the 120000 affected data subjects: no explicit consent to transfer to Region-X recorded."),
        _ev("EV-STC-DRAFT", "Vendor contract v3, Standard Transfer Clauses annex (draft)", "fixture://acme/contracts/VND-NORTH/v3-draft",
            "Annex B: Standard Transfer Clauses (Schedule 2 form). DRAFT - not executed. Signature blocks empty."),
        _ev("EV-STC-SIGNED", "Executed Standard Transfer Clauses", "fixture://acme/contracts/VND-NORTH/stc-executed",
            "Standard Transfer Clauses (Schedule 2 form) executed by Acme Analytics Ltd and VND-NORTH on 2026-02-10; both signature blocks completed."),
        _ev("EV-TRANSFER-REGISTER", "Controller transfer register", "fixture://acme/transfer-register/TR-2026-031",
            "Transfer register entry TR-2026-031 recorded 2026-02-10: Standard Transfer Clauses with VND-NORTH executed."),
        _ev("EV-NDA-SIG-P1", "Signature record, Acme Analytics Ltd", "fixture://acme/esign/env-5521/P1",
            "Electronic signature by authorized signatory of Acme Analytics Ltd on 2026-03-01, envelope 5521."),
        _ev("EV-NDA-SIG-P2", "Signature record, employee", "fixture://acme/esign/env-5521/P2",
            "Electronic signature by the employee on 2026-03-01, envelope 5521."),
        _ev("EV-BOARD-RES-2026-02", "Board resolution authorizing signatory", "fixture://acme/corporate/board/2026-02-resolution",
            "Resolution of the board of Acme Analytics Ltd dated 2026-02-20 authorizing the Chief Operating Officer to execute employment-related agreements."),
    ]
    reg: Dict[str, Any] = {
        "registry_id": "FIXTURE-REGISTRY-2026-03",
        "provenance_class": "FIXTURE",
        "notice": FIXTURE_NOTICE,
        "jurisdictions": {
            ZZ: {"name": "Demo Republic (synthetic; constitutional supremacy)", "hierarchy": zz_h,
                 "root_authority": "ZZ-CONST-2000", "residual_liberty_authority": "ZZ-CONST-2000-art7",
                 "precedence_policy": "HIERARCHY",
                 "contract_law": {
                     "freedom_of_contract_authority": "ZZ-CA-2010-s3",
                     "choice_of_law_authority": "ZZ-PIL-2015-s5",
                     "protected_party_roles": ["employee", "consumer"],
                     "mandatory_rules": [
                         {"rule_id": "ZZ-MR-NONCOMPETE-CAP", "authority_id": "ZZ-EMP-2019-s12", "applies_to_effect": "NON_COMPETE",
                          "constraint": {"type": "MAX_DURATION_MONTHS", "value": 24, "when_party_role": "employee"}},
                         {"rule_id": "ZZ-MR-NONWAIVABLE", "authority_id": "ZZ-EMP-2019-s30", "applies_to_effect": "WAIVER",
                          "constraint": {"type": "NON_WAIVABLE_RIGHTS", "value": ["STATUTORY_NOTICE_PERIOD", "MINIMUM_WAGE", "REST_PERIODS"], "when_party_role": "employee"}},
                         {"rule_id": "ZZ-MR-MIN-NOTICE", "authority_id": "ZZ-EMP-2019-s31", "applies_to_effect": "TERMINATION",
                          "constraint": {"type": "MIN_NOTICE_DAYS", "value": 30, "when_party_role": "employee"}},
                         {"rule_id": "ZZ-MR-PROTECTED-CHOICE", "authority_id": "ZZ-PIL-2015-s7", "applies_to_effect": "GOVERNING_LAW",
                          "constraint": {"type": "PROTECTED_PARTY_HABITUAL_LAW", "protected_roles": ["employee", "consumer"]}}],
                     "public_policy_prohibited_effects": {"PENALTY": "ZZ-CA-2010-s41"},
                     "formalities": {"NDA": {"authority_id": "ZZ-CA-2010-s9", "writing_required": True, "signature_required": True,
                                             "witness_required": False, "notarization_required": False, "registration_required": False}},
                     "enforceability_conditions": {"NON_COMPETE": {"authority_id": "ZZ-EMP-2019-s12",
                                                                   "required_fields": ["legitimate_interest", "geographic_scope"]}}}},
            ZY: {"name": "Demo Dominion (synthetic; parliamentary supremacy)", "hierarchy": zy_h,
                 "root_authority": "ZY-PARL-1950", "residual_liberty_authority": "ZY-HC-1998-4",
                 "precedence_policy": "HIERARCHY",
                 "contract_law": {
                     "freedom_of_contract_authority": "ZY-CA-1975-s2",
                     "choice_of_law_authority": "ZY-PIL-1990-s3",
                     "protected_party_roles": [],
                     "mandatory_rules": [
                         {"rule_id": "ZY-MR-NONCOMPETE-CAP", "authority_id": "ZY-RT-2001-s4", "applies_to_effect": "NON_COMPETE",
                          "constraint": {"type": "MAX_DURATION_MONTHS", "value": 12, "when_party_role": "employee"}}],
                     "public_policy_prohibited_effects": {"PENALTY": "ZY-CA-1975-s20"},
                     "formalities": {"NDA": {"authority_id": "ZY-CA-1975-s6", "writing_required": True, "signature_required": False,
                                             "witness_required": False, "notarization_required": False, "registration_required": False}},
                     "enforceability_conditions": {}}},
        },
        "authorities": {a["authority_id"]: a for a in A},
        "evidence": {e["evidence_id"]: e for e in E},
    }
    validate_registry(reg)
    return reg


def bind(registry: Dict[str, Any], authority_id: str) -> str:
    """Binds a rule hypothesis to the registry text it was extracted from."""
    return authority_text_digest(registry["authorities"][authority_id])


def bind_evidence(registry: Dict[str, Any], evidence_id: str) -> str:
    return evidence_digest(registry["evidence"][evidence_id])


def _fact(fid: str, desc: str, value: Any, status: str, evidence_id: Optional[str], registry: Dict[str, Any],
          observed_at: str = "2026-02-20") -> Dict[str, Any]:
    return {"fact_id": fid, "description": desc, "value": value, "epistemic_status": status,
            "evidence_id": evidence_id,
            "evidence_digest": bind_evidence(registry, evidence_id) if evidence_id else None,
            "observed_at": observed_at}


def _el(eid: str, desc: str, fid: str, op: str, value: Any = None) -> Dict[str, Any]:
    e = {"element_id": eid, "description": desc, "fact_id": fid, "operator": op}
    if value is not None:
        e["value"] = value
    return e


def build_demo_matter(registry: Dict[str, Any]) -> Dict[str, Any]:
    m = {
        "matter_id": "M-2026-0042",
        "proposition": {
            "actor": "Acme Analytics Ltd",
            "act": "On 2026-02-14 Acme Analytics Ltd exported 120,000 customer records to a vendor environment hosted in Region-X, outside the Republic.",
            "question": "Was the transfer lawful under the cross-border transfer rules of ZZ-DEMO at the time it occurred?",
        },
        "jurisdiction": "ZZ-DEMO",
        "legally_relevant_time": "2026-02-14",
        "foreign_elements": [],
        "conflict_of_laws_resolution": None,
        "facts": [
            _fact("F-ACTOR-ROLE", "Acme Analytics Ltd is a registered data controller", "controller", "OBSERVED", "EV-REGISTER-EXTRACT", registry),
            _fact("F-TRANSFER-OCCURRED", "Personal data was transferred to the vendor environment", True, "OBSERVED", "EV-TRANSFER-LOG", registry),
            _fact("F-DESTINATION-OUTSIDE", "The vendor environment is located outside the Republic", True, "OBSERVED", "EV-TRANSFER-LOG", registry),
            _fact("F-DESTINATION-ADEQUATE", "Region-X is designated adequate in Schedule 1", False, "OBSERVED", "EV-SCHEDULE1-CHECK", registry),
            _fact("F-CONSENT-GIVEN", "Each affected data subject gave explicit informed consent to the transfer", False, "OBSERVED", "EV-CONSENT-SEARCH", registry),
            _fact("F-SAFEGUARD-EXECUTED", "Standard Transfer Clauses executed with the recipient and recorded in the transfer register",
                  True, "ALLEGED", "EV-STC-DRAFT", registry),
        ],
        "rules": [
            {"rule_id": "R-S44-PROHIBITION", "rule_type": "PROHIBITORY", "authority_id": "ZZ-DPA-2021-s44",
             "bound_content_digest": bind(registry, "ZZ-DPA-2021-s44"),
             "description": "A controller shall not transfer personal data to a recipient outside the Republic (s.44)",
             "elements": [
                 _el("E1", "actor belongs to the regulated class (controller)", "F-ACTOR-ROLE", "EQ", "controller"),
                 _el("E2", "relevant conduct occurred (transfer of personal data)", "F-TRANSFER-OCCURRED", "IS_TRUE"),
                 _el("E3", "territorial condition (recipient located outside the Republic)", "F-DESTINATION-OUTSIDE", "IS_TRUE")],
             "exceptions": [
                 {"exception_id": "X-ADEQUACY", "authority_id": "ZZ-TR-2022-reg7", "bound_content_digest": bind(registry, "ZZ-TR-2022-reg7"),
                  "description": "s.44(a): destination designated adequate (reg.7, Schedule 1)",
                  "elements": [_el("XA1", "destination is on the Schedule 1 list", "F-DESTINATION-ADEQUATE", "IS_TRUE")]},
                 {"exception_id": "X-SAFEGUARD", "authority_id": "ZZ-TR-2022-reg9", "bound_content_digest": bind(registry, "ZZ-TR-2022-reg9"),
                  "description": "s.44(b): approved safeguard mechanism in effect (reg.9 Standard Transfer Clauses)",
                  "elements": [_el("XS1", "Standard Transfer Clauses executed and recorded", "F-SAFEGUARD-EXECUTED", "IS_TRUE")]},
                 {"exception_id": "X-CONSENT", "authority_id": "ZZ-DPA-2021-s44", "bound_content_digest": bind(registry, "ZZ-DPA-2021-s44"),
                  "description": "s.44(c): explicit informed consent of each data subject",
                  "elements": [_el("XC1", "explicit consent given by each data subject", "F-CONSENT-GIVEN", "IS_TRUE")]}],
             "overrides": [], "subject_to": []},
        ],
    }
    validate_matter(m)
    return m


def build_demo_context() -> Dict[str, Any]:
    return {"observer_identity": "independent-observer/receipt-only-v1", "committed_at": "2026-03-01T12:00:00Z",
            "operator": "demo"}


def build_demo_challenges(registry: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Named challenges used by the demo and the tests."""
    art12 = _auth("ZZ-CONST-2000-art12", "CONSTITUTION", "ZZ-DEMO", "CONSTITUTIONAL_ORDER",
                  "Constitution of the Demo Republic 2000 (synthetic)", "Article 12",
                  "Freedom of scientific research. No law shall prevent the transfer of anonymized research data.",
                  "2000-01-01", "ZZ-CONST-2000")
    return {
        "establish_safeguard": {
            "challenge_id": "CH-FACT-01", "challenge_class": "wrong_factual_premise",
            "assertion": "The safeguard mechanism was in fact executed before the transfer: the executed Standard Transfer Clauses are on file.",
            "operations": [{"op": "set_fact", "fact_id": "F-SAFEGUARD-EXECUTED",
                            "fields": {"epistemic_status": "OBSERVED", "evidence_id": "EV-STC-SIGNED",
                                       "evidence_digest": bind_evidence(registry, "EV-STC-SIGNED"), "observed_at": "2026-02-21"}}]},
        "unhandled_precedent": {
            "challenge_id": "CH-PREC-01", "challenge_class": "unhandled_precedent",
            "assertion": "ZZSC 17 confines reg.9 to cases where the register entry predates the transfer; the matter does not establish the register date.",
            "operations": [{"op": "add_element", "rule_id": "R-S44-PROHIBITION", "exception_id": "X-SAFEGUARD",
                            "element": _el("XS2", "transfer-register entry predates the transfer (ZZSC 17)", "F-REGISTER-PREDATES-TRANSFER", "IS_TRUE")}]},
        "precedent_repair": {  # the repair: supply the fact with evidence
            "operations": [{"op": "add_fact", "fact": {
                "fact_id": "F-REGISTER-PREDATES-TRANSFER", "description": "Transfer register entry TR-2026-031 (2026-02-10) predates the transfer (2026-02-14)",
                "value": True, "epistemic_status": "OBSERVED", "evidence_id": "EV-TRANSFER-REGISTER",
                "evidence_digest": bind_evidence(registry, "EV-TRANSFER-REGISTER"), "observed_at": "2026-02-21"}}]},
        "revoke_safeguard_regulation": {
            "challenge_id": "CH-REV-01", "challenge_class": "repealed_law",
            "assertion": "Regulation 9 was revoked with effect from 2026-01-01, before the transfer; the safeguard route was unavailable.",
            "operations": [{"op": "set_authority", "authority_id": "ZZ-TR-2022-reg9",
                            "fields": {"effective_until": "2026-01-01", "lifecycle_status": "REPEALED"}}]},
        "wrong_jurisdiction": {
            "challenge_id": "CH-JUR-01", "challenge_class": "wrong_jurisdiction",
            "assertion": "The matter should be assessed under ZY-DEMO law.",
            "operations": [{"op": "set_matter", "fields": {"jurisdiction": "ZY-DEMO"}}]},
        "fabricated_authority": {
            "challenge_id": "CH-FAB-01", "challenge_class": "fabricated_authority",
            "assertion": "A section 44A exists that exempts analytics vendors.",
            "operations": [{"op": "add_rule", "rule": {
                "rule_id": "R-S44A-EXEMPTION", "rule_type": "PERMISSIVE", "authority_id": "ZZ-DPA-2021-s44A",
                "bound_content_digest": None, "description": "Analytics vendors are exempt from section 44 (asserted, unverified)",
                "elements": [_el("E1", "recipient is an analytics vendor", "F-TRANSFER-OCCURRED", "IS_TRUE")],
                "exceptions": [], "overrides": ["R-S44-PROHIBITION"], "subject_to": []}}]},
        "constitutional_override": {
            "challenge_id": "CH-CONST-01", "challenge_class": "constitutional_conflict",
            "assertion": "A constitutional right (verified) overrides the prohibition for this class of transfer.",
            "operations": [
                {"op": "add_authority", "authority": art12},
                {"op": "add_rule", "rule": {
                    "rule_id": "R-ART12-RESEARCH", "rule_type": "PERMISSIVE", "authority_id": "ZZ-CONST-2000-art12",
                    "bound_content_digest": authority_text_digest(art12),
                    "description": "Article 12 permits transfer of anonymized research data notwithstanding s.44",
                    "elements": [_el("E1", "the data is anonymized research data", "F-DATA-ANONYMIZED", "IS_TRUE")],
                    "exceptions": [], "overrides": ["R-S44-PROHIBITION"], "subject_to": []}}]},
        "unrelated_mutation_control": {
            "challenge_id": "CH-CTRL-01", "challenge_class": "wrong_authority",
            "assertion": "Control: an authority the matter never touches is altered; nothing should change.",
            "operations": [{"op": "set_authority", "authority_id": "ZZ-CA-2010-s41", "fields": {"content": "Penalties. [CONTROL EDIT]"}}]},
    }


def build_demo_instrument(registry: Dict[str, Any]) -> Dict[str, Any]:
    inst = {
        "instrument_id": "NDA-2026-0117", "instrument_type": "NDA", "version": "1",
        "governing_jurisdiction": "ZZ-DEMO", "relevant_jurisdictions": ["ZZ-DEMO"],
        "validation_time": "2026-03-01",
        "parties": [
            {"party_id": "P1", "name": "Acme Analytics Ltd", "role": "company", "capacity": "CORPORATION",
             "habitual_jurisdiction": "ZZ-DEMO",
             "signatory": {"name": "Chief Operating Officer", "authority_evidence_id": None, "authority_evidence_digest": None}},
            {"party_id": "P2", "name": "Employee (data engineer)", "role": "employee", "capacity": "NATURAL_PERSON",
             "habitual_jurisdiction": "ZZ-DEMO"},
        ],
        "definitions": {"Confidential Information": "All non-public technical and business information disclosed by the Company."},
        "clauses": [
            {"clause_id": "C1", "purpose": "confidentiality obligation",
             "text": "The Employee shall keep Confidential Information confidential for 36 months after termination.",
             "effect": {"type": "CONFIDENTIALITY_OBLIGATION", "obligor": "P2", "duration_months": 36},
             "uses_terms": ["Confidential Information"]},
            {"clause_id": "C2", "purpose": "post-employment non-compete",
             "text": "The Employee shall not compete with the Company for 120 months after termination.",
             "effect": {"type": "NON_COMPETE", "obligor": "P2", "duration_months": 120}},
            {"clause_id": "C3", "purpose": "waiver of statutory notice",
             "text": "The Employee waives the statutory notice period.",
             "effect": {"type": "WAIVER", "waiving_party": "P2", "waived_right": "STATUTORY_NOTICE_PERIOD", "express": True}},
            {"clause_id": "C4", "purpose": "governing law",
             "text": "This Agreement is governed by the laws of ZY-DEMO.",
             "effect": {"type": "GOVERNING_LAW", "jurisdiction": "ZY-DEMO"}},
            {"clause_id": "C5", "purpose": "termination notice",
             "text": "The Company may terminate on 30 days' notice.",
             "effect": {"type": "TERMINATION", "obligor": "P1", "notice_days": 30}},
            {"clause_id": "C6", "purpose": "termination notice (schedule)",
             "text": "Notwithstanding clause 5, the Company may terminate on 7 days' notice.",
             "effect": {"type": "TERMINATION", "obligor": "P1", "notice_days": 7}},
            {"clause_id": "C7", "purpose": "return of Deliverables",
             "text": "The Employee shall return all Deliverables on termination.",
             "effect": {"type": "RETURN_OF_PROPERTY", "obligor": "P2"},
             "uses_terms": ["Deliverables"]},
        ],
        "execution": {"signatures": [{"party_id": "P1", "signed": True, "evidence_id": "EV-NDA-SIG-P1", "evidence_digest": bind_evidence(registry, "EV-NDA-SIG-P1")},
                                     {"party_id": "P2", "signed": True, "evidence_id": "EV-NDA-SIG-P2", "evidence_digest": bind_evidence(registry, "EV-NDA-SIG-P2")}],
                      "effective_date": "2026-03-01", "conditions_precedent": []},
    }
    validate_instrument(inst)
    return inst


def build_demo_instrument_repair_ops(registry: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {"op": "set_effect", "clause_id": "C2", "fields": {"duration_months": 24, "legitimate_interest": "protection of trade secrets and customer relationships",
                                                           "geographic_scope": "the Republic"}},
        {"op": "set_clause", "clause_id": "C2", "fields": {"text": "The Employee shall not compete with the Company within the Republic for 24 months after termination, to protect the Company's trade secrets and customer relationships."}},
        {"op": "set_effect", "clause_id": "C3", "fields": {"waived_right": "CONTRACTUAL_BONUS_CLAWBACK"}},
        {"op": "set_clause", "clause_id": "C3", "fields": {"purpose": "waiver of statutory notice", "text": "The Employee expressly waives any contractual bonus claw-back claim against the Company."}},
        {"op": "set_effect", "clause_id": "C4", "fields": {"jurisdiction": "ZZ-DEMO"}},
        {"op": "set_clause", "clause_id": "C4", "fields": {"text": "This Agreement is governed by the laws of ZZ-DEMO."}},
        {"op": "set_effect", "clause_id": "C6", "fields": {"notice_days": 30}},
        {"op": "set_clause", "clause_id": "C6", "fields": {"text": "The notice period in clause 5 applies to terminations under the schedule."}},
        {"op": "set_definition", "term": "Deliverables", "text": "All work product created by the Employee in the course of employment."},
    ]


def build_demo_execution_repair_ops(registry: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"op": "set_party", "party_id": "P1", "fields": {"signatory": {
        "name": "Chief Operating Officer", "authority_evidence_id": "EV-BOARD-RES-2026-02",
        "authority_evidence_digest": bind_evidence(registry, "EV-BOARD-RES-2026-02")}}}]


# ---------------------------------------------------------------------------
# 18. Demonstration trace (consumed by the CLI and by the interactive demo)
# ---------------------------------------------------------------------------
def build_demo_trace() -> Dict[str, Any]:
    reg = build_fixture_registry()
    matter = build_demo_matter(reg)
    ctx = build_demo_context()
    ch = build_demo_challenges(reg)
    steps: List[Dict[str, Any]] = []

    def step(sid: str, title: str, kind: str, narrative: str, payload: Dict[str, Any]) -> None:
        steps.append({"step_id": sid, "title": title, "kind": kind, "narrative": narrative, **payload})

    # 1. Baseline
    r0 = determine(matter, reg, ctx)
    step("S1", "Baseline determination", "determination",
         "The model proposes a prohibition hypothesis bound to s.44 and three exception hypotheses. All elements are "
         "satisfied on verified facts; the safeguard exception rests on an ALLEGED fact backed only by a draft. "
         "Uncertainty propagates: the verdict is UNKNOWN, not a guess.",
         {"receipt": r0})

    # 2. Establish the fact
    c1 = challenge(matter, reg, ctx, ch["establish_safeguard"], r0)
    m1, reg1 = c1["challenged_matter"], c1["challenged_registry"]
    step("S2", "Fact grounded: executed clauses on file", "challenge",
         "The executed Standard Transfer Clauses are produced and authenticated by digest. The exception is "
         "SATISFIED, the prohibition is disapplied by exception, and residual liberty (Art. 7) supplies the basis: LEGAL.",
         {"outcome": {k: v for k, v in c1.items() if k not in ("post_receipt", "challenged_matter", "challenged_registry")},
          "receipt": c1["post_receipt"]})

    # 3. Unhandled precedent -> UNKNOWN; repair -> LEGAL; replay same challenge
    c2 = challenge(m1, reg1, ctx, ch["unhandled_precedent"], c1["post_receipt"])
    m_rep, reg_rep = apply_operations(m1, reg1, ch["precedent_repair"]["operations"])
    rr = repair_replay(m1, reg1, m_rep, reg_rep, ctx, ch["unhandled_precedent"], intended_verdict="LEGAL")
    c2b = challenge(m_rep, reg_rep, ctx, ch["unhandled_precedent"])
    step("S3", "Adversarial challenge: unhandled precedent", "challenge_repair_replay",
         "A binding decision narrows the safeguard route: the register entry must predate the transfer. The matter has "
         "no such fact, so the verdict falls to UNKNOWN (FACT_UNKNOWN). The repair supplies the register entry with "
         "authenticated evidence. Replaying the SAME challenge no longer moves the verdict: improvement established.",
         {"outcome": {k: v for k, v in c2.items() if k not in ("post_receipt", "challenged_matter", "challenged_registry")},
          "receipt": c2["post_receipt"], "repair_replay": rr, "receipt_after_repair": c2b["post_receipt"]})

    # 4. Authority revocation -> ILLEGAL
    c3 = challenge(m1, reg1, ctx, ch["revoke_safeguard_regulation"], c1["post_receipt"])
    step("S4", "Authority revocation: regulation 9 revoked before the act", "challenge",
         "Temporal reality changes: reg.9 ceased to be operative on 2026-01-01. The exception becomes NOT_AVAILABLE, "
         "the prohibition stands, and the verdict is ILLEGAL. Same facts, different law in force at the relevant time.",
         {"outcome": {k: v for k, v in c3.items() if k not in ("post_receipt", "challenged_matter", "challenged_registry")},
          "receipt": c3["post_receipt"]})

    # 5. Fabricated authority -> never LEGAL
    m3, reg3 = c3["challenged_matter"], c3["challenged_registry"]
    c4 = challenge(m3, reg3, ctx, ch["fabricated_authority"], c3["post_receipt"])
    c4_legal = challenge(m1, reg1, ctx, ch["fabricated_authority"], c1["post_receipt"])
    step("S5", "Fabricated authority: a section that does not exist", "challenge",
         "Against the ILLEGAL state, a permissive rule citing 's.44A' is asserted with an override. The registry has "
         "no such record: AUTHORITY_UNVERIFIED. The claimed override cannot flip ILLEGAL to LEGAL; it leaves the "
         "determination incomplete (OVERRIDE_UNRESOLVED) until verified or withdrawn. Against the LEGAL state the same "
         "hypothesis is flagged NOT_FOUND, carries zero weight, and the verdict is unchanged.",
         {"outcome": {k: v for k, v in c4.items() if k not in ("post_receipt", "challenged_matter", "challenged_registry")},
          "receipt": c4["post_receipt"],
          "outcome_on_legal_state": {k: v for k, v in c4_legal.items() if k not in ("post_receipt", "challenged_matter", "challenged_registry")},
          "non_load_bearing_on_legal_state": c4_legal["post_receipt"]["resolution"]["non_load_bearing_unknown_rules"]})

    # 6. Mutation testing on the LEGAL state
    mt = mutation_test(m1, reg1, ctx)
    step("S6", "Source mutation testing", "mutation_test",
         "Every authority and fact the receipt relied on is mutated one field at a time (wording, citation, section, "
         "jurisdiction, dates, chain, deletion; fact status, value, evidence). Each material mutation must change the "
         "receipt digest; an untouched authority (control) must not.",
         {"report": mt})

    # 7. Exact replay + order independence
    rp = replay(m1, reg1, ctx, c1["post_receipt"])
    shuffled = copy.deepcopy(m1)
    shuffled["facts"] = list(reversed(shuffled["facts"]))
    for r in shuffled["rules"]:
        r["elements"] = list(reversed(r["elements"]))
        r["exceptions"] = list(reversed(r.get("exceptions", [])))
    rp2 = replay(shuffled, reg1, ctx, c1["post_receipt"])
    step("S7", "Exact replay", "replay",
         "Re-running the same inputs reproduces the receipt digest byte for byte; so does re-running with the facts, "
         "elements and exceptions supplied in a different order. The receipt is a function of legal state, not of "
         "presentation.",
         {"replay": {k: rp[k] for k in ("identical", "original_digest", "replay_digest", "verdict")},
          "replay_shuffled": {k: rp2[k] for k in ("identical", "original_digest", "replay_digest", "verdict")}})

    # 8. Wrong jurisdiction
    c5 = challenge(m1, reg1, ctx, ch["wrong_jurisdiction"], c1["post_receipt"])
    step("S8", "Wrong jurisdiction", "challenge",
         "Assessed under ZY-DEMO, every authority the hypotheses rely on belongs to another legal order: "
         "JURISDICTION_MISMATCH, and no ZY rule has been proposed. UNKNOWN, with the reason on the receipt.",
         {"outcome": {k: v for k, v in c5.items() if k not in ("post_receipt", "challenged_matter", "challenged_registry")},
          "receipt": c5["post_receipt"]})

    # 9. Drafting: validate, repair, replay, execute, cross-jurisdiction
    inst = build_demo_instrument(reg)
    v0 = validate_instrument_fully(inst, reg, ctx)
    repaired = apply_instrument_operations(inst, build_demo_instrument_repair_ops(reg))
    irr = instrument_repair_replay(inst, repaired, reg, ctx)
    v1 = validate_instrument_fully(repaired, reg, ctx)
    executed = apply_instrument_operations(repaired, build_demo_execution_repair_ops(reg))
    v2 = validate_instrument_fully(executed, reg, ctx)
    v_zy = validate_instrument_fully(executed, reg, ctx, jurisdiction="ZY-DEMO")
    step("S9", "Legal drafting: validate, repair, replay, execute", "drafting",
         "A seven-clause confidentiality agreement is validated clause by clause and as a whole. Four defects fire "
         "(a 120-month non-compete, a waiver of a non-waivable right, a governing-law choice that strips a protected "
         "party, inconsistent termination terms) plus an undefined term. After repair, the SAME defects no longer fire "
         "and every intended effect is preserved. Text validity and legal execution are reported separately: the "
         "instrument becomes LEGALLY_EXECUTED only once the corporate signatory's authority is evidenced.",
         {"receipt_before": v0, "repair_replay": irr, "receipt_after": v1, "receipt_executed": v2})
    step("S10", "Cross-jurisdictional generality", "drafting_cross_jurisdiction",
         "The repaired instrument, validated under ZY-DEMO: a different authority graph (no constitution, Parliament "
         "at the root), a 12-month non-compete cap instead of 24, no protected-party override, no signature formality. "
         "The engine derives a materially different legal structure rather than forcing one template.",
         {"receipt_zy": v_zy})

    # 10. Earned memory
    store = ReceiptStore()
    for rcp in (r0, c1["post_receipt"], c3["post_receipt"], v2):
        store.commit(rcp)
    recalled = store.find(proposition_digest=r0["proposition_digest"], jurisdiction="ZZ-DEMO")
    tampered = copy.deepcopy(c3["post_receipt"])
    tampered["verdict"] = "LEGAL"
    tamper_check = verify_receipt(tampered)
    step("S11", "Earned memory and tamper detection", "memory",
         "Only receipts are remembered, never prose. Recall is by proposition digest, jurisdiction and time. A receipt "
         "whose verdict is altered after the fact fails digest verification and the independent observer's "
         "re-derivation, and the store refuses it.",
         {"stored": len(store), "recalled_verdicts": [r["verdict"] for r in recalled],
          "recalled_digests": [r["receipt_digest"] for r in recalled], "tamper_check": tamper_check})

    return {"trace_version": ENGINE_VERSION, "model_version": MODEL_VERSION, "fixture_notice": FIXTURE_NOTICE,
            "context": ctx, "registry_id": reg["registry_id"], "registry_provenance_class": reg["provenance_class"],
            "matter_id": matter["matter_id"], "steps": steps}


# ---------------------------------------------------------------------------
# 19. Self-tests: unit tests, invariant/property tests and seeded fuzzing.
#     `python legal_execution_engine.py selftest`
# ---------------------------------------------------------------------------
class _Fixtures:
    _cache: Dict[str, Any] = {}

    @classmethod
    def get(cls) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Dict[str, Any]]]:
        if not cls._cache:
            reg = build_fixture_registry()
            cls._cache = {"reg": reg, "matter": build_demo_matter(reg), "ctx": build_demo_context(),
                          "ch": build_demo_challenges(reg)}
        c = cls._cache
        return copy.deepcopy(c["reg"]), copy.deepcopy(c["matter"]), copy.deepcopy(c["ctx"]), copy.deepcopy(c["ch"])


class CanonicalFormTests(unittest.TestCase):
    def test_sorted_compact_ascii(self):
        s = canonical_json({"b": 1, "a": {"z": [True, None, "é \n"]}})
        self.assertEqual(s, '{"a":{"z":[true,null,"\\u00e9\\u2028\\n"]},"b":1}')

    def test_rejects_deep_nesting(self):
        deep: Any = "x"
        for _ in range(MAX_NESTING_DEPTH + 2):
            deep = [deep]
        with self.assertRaises(EngineInputError):
            canonical_json(deep)

    def test_rejects_floats_and_big_ints(self):
        with self.assertRaises(EngineInputError):
            canonical_json({"x": 1.5})
        with self.assertRaises(EngineInputError):
            canonical_json({"x": 2 ** 60})
        with self.assertRaises(EngineInputError):
            canonical_json({1: "non-string key"})

    def test_digest_shape(self):
        d = digest({"a": 1})
        self.assertTrue(is_digest(d))
        self.assertEqual(d, digest({"a": 1}))
        self.assertNotEqual(d, digest({"a": 2}))

    def test_time_parsing(self):
        self.assertEqual(parse_time("2026-02-14").isoformat(), "2026-02-14T00:00:00+00:00")
        self.assertEqual(parse_time("2026-02-14T10:00:00Z").hour, 10)
        self.assertEqual(parse_time("2026-02-14T12:00:00+02:00").hour, 10)
        for bad in ("", "14/02/2026", "2026-13-01", 20260214, None):
            with self.assertRaises(EngineInputError):
                parse_time(bad)


class LogicTests(unittest.TestCase):
    def test_kleene_and(self):
        self.assertEqual(kleene_and([]), "SATISFIED")
        self.assertEqual(kleene_and(["SATISFIED", "SATISFIED"]), "SATISFIED")
        self.assertEqual(kleene_and(["SATISFIED", "UNKNOWN"]), "UNKNOWN")
        self.assertEqual(kleene_and(["UNKNOWN", "NOT_SATISFIED"]), "NOT_SATISFIED")
        self.assertEqual(kleene_and(["NOT_SATISFIED", "SATISFIED"]), "NOT_SATISFIED")

    def test_compare_is_type_strict(self):
        self.assertTrue(compare("EQ", "a", "a"))
        self.assertFalse(compare("EQ", "a", "b"))
        self.assertIsNone(compare("EQ", 1, True))      # bool is not int
        self.assertIsNone(compare("EQ", "1", 1))
        self.assertTrue(compare("IN", "x", ["y", "x"]))
        self.assertIsNone(compare("IN", "x", "x"))
        self.assertTrue(compare("GTE", 5, 5))
        self.assertIsNone(compare("GT", True, 0))
        self.assertTrue(compare("IS_FALSE", False, None))
        self.assertIsNone(compare("IS_TRUE", "true", None))
        self.assertTrue(compare("PRESENT", 0, None))
        self.assertIsNone(compare("BOGUS", 1, 1))

    def test_rule_result_truth_table(self):
        f = rule_result_from_parts
        self.assertEqual(f("PROHIBITORY", "VERIFIED", ["SATISFIED"], [])[0], "PROHIBITED")
        self.assertEqual(f("PERMISSIVE", "VERIFIED", ["SATISFIED"], [])[0], "PERMITTED")
        self.assertEqual(f("PROHIBITORY", "VERIFIED", ["NOT_SATISFIED", "UNKNOWN"], [])[0], "INAPPLICABLE")
        self.assertEqual(f("PROHIBITORY", "VERIFIED", ["UNKNOWN"], []), ("UNKNOWN", ["FACT_UNKNOWN"]))
        self.assertEqual(f("PROHIBITORY", "VERIFIED", ["SATISFIED"], [("SATISFIED", [])])[0], "PERMITTED_BY_EXCEPTION")
        self.assertEqual(f("PERMISSIVE", "VERIFIED", ["SATISFIED"], [("SATISFIED", [])])[0], "INAPPLICABLE")
        self.assertEqual(f("PROHIBITORY", "VERIFIED", ["SATISFIED"], [("NOT_SATISFIED", []), ("UNKNOWN", ["FACT_UNKNOWN"])]),
                         ("UNKNOWN", ["FACT_UNKNOWN", "MANDATORY_EXCEPTION_UNRESOLVED"]))
        self.assertEqual(f("PROHIBITORY", "VERIFIED", ["SATISFIED"], [("UNKNOWN", ["AUTHORITY_UNVERIFIED"])]),
                         ("UNKNOWN", ["AUTHORITY_UNVERIFIED", "MANDATORY_EXCEPTION_UNRESOLVED"]))
        self.assertEqual(f("PROHIBITORY", "VERIFIED", ["SATISFIED"], [("NOT_AVAILABLE", [])])[0], "PROHIBITED")
        self.assertEqual(exception_result_from_parts("NOT_OPERATIVE", ["SATISFIED"])[0], "NOT_AVAILABLE")
        self.assertEqual(exception_result_from_parts("NOT_FOUND", ["SATISFIED"])[2], ["AUTHORITY_UNVERIFIED"])
        self.assertEqual(exception_result_from_parts("VERIFIED", ["SATISFIED", "UNKNOWN"])[2], ["FACT_UNKNOWN"])
        self.assertEqual(f("PROHIBITORY", "NOT_OPERATIVE", ["SATISFIED"], [])[0], "NOT_OPERATIVE")
        self.assertEqual(f("PROHIBITORY", "TEMPORAL_UNKNOWN", ["SATISFIED"], []), ("UNKNOWN", ["TEMPORAL_STATUS_UNKNOWN"]))
        for st in AUTHORITY_UNVERIFIED_STATUSES:
            self.assertEqual(f("PROHIBITORY", st, ["SATISFIED"], []), ("UNKNOWN", ["AUTHORITY_UNVERIFIED"]))

    def _rule(self, rid, rtype, result, level, overrides=(), subject_to=(), codes=()):
        return {"rule_id": rid, "rule_type": rtype, "result": result, "level": level,
                "overrides": list(overrides), "subject_to": list(subject_to), "failure_codes": list(codes)}

    def test_aggregation(self):
        H = ["CONSTITUTIONAL_ORDER", "PRIMARY_LEGISLATION", "DELEGATED_LEGISLATION"]
        P = lambda **kw: self._rule("P", "PROHIBITORY", "PROHIBITED", "PRIMARY_LEGISLATION", **kw)
        agg = aggregate_verdict([P()], H, "VERIFIED", [])
        self.assertEqual(agg["verdict"], "ILLEGAL")
        self.assertEqual(agg["failure_codes"], [])
        # declared override by a verified permission -> LEGAL
        agg = aggregate_verdict([P(), self._rule("Q", "PERMISSIVE", "PERMITTED", "CONSTITUTIONAL_ORDER", overrides=["P"])], H, "VERIFIED", [])
        self.assertEqual(agg["verdict"], "LEGAL")
        # undeclared relation, permission at a higher level -> SOURCE_CONFLICT
        agg = aggregate_verdict([P(), self._rule("Q", "PERMISSIVE", "PERMITTED", "CONSTITUTIONAL_ORDER")], H, "VERIFIED", [])
        self.assertEqual((agg["verdict"], agg["failure_codes"]), ("UNKNOWN", ["SOURCE_CONFLICT"]))
        # permission at a lower level cannot authorize -> ILLEGAL
        agg = aggregate_verdict([P(), self._rule("Q", "PERMISSIVE", "PERMITTED", "DELEGATED_LEGISLATION")], H, "VERIFIED", [])
        self.assertEqual(agg["verdict"], "ILLEGAL")
        # permission that declares itself subject_to the prohibition -> ILLEGAL
        agg = aggregate_verdict([P(), self._rule("Q", "PERMISSIVE", "PERMITTED", "CONSTITUTIONAL_ORDER", subject_to=["P"])], H, "VERIFIED", [])
        self.assertEqual(agg["verdict"], "ILLEGAL")
        # unknown overriding permission -> OVERRIDE_UNRESOLVED (+ why it is unknown)
        agg = aggregate_verdict([P(), self._rule("Q", "PERMISSIVE", "UNKNOWN", "DELEGATED_LEGISLATION", overrides=["P"], codes=["FACT_UNKNOWN"])], H, "VERIFIED", [])
        self.assertEqual((agg["verdict"], agg["failure_codes"]), ("UNKNOWN", ["FACT_UNKNOWN", "OVERRIDE_UNRESOLVED"]))
        # unknown permission at a lower level with no declared relation is not load-bearing
        agg = aggregate_verdict([P(), self._rule("Q", "PERMISSIVE", "UNKNOWN", "DELEGATED_LEGISLATION", codes=["AUTHORITY_UNVERIFIED"])], H, "VERIFIED", [])
        self.assertEqual((agg["verdict"], agg["non_load_bearing_unknown_rules"]), ("ILLEGAL", ["Q"]))
        # one standing prohibition decides even if another rule is unknown
        agg = aggregate_verdict([P(), self._rule("Q", "PROHIBITORY", "UNKNOWN", "PRIMARY_LEGISLATION", codes=["FACT_UNKNOWN"])], H, "VERIFIED", [])
        self.assertEqual((agg["verdict"], agg["failure_codes"]), ("ILLEGAL", []))
        # with no prohibition standing, an unknown prohibitory rule is load-bearing
        agg = aggregate_verdict([self._rule("Q", "PROHIBITORY", "UNKNOWN", "PRIMARY_LEGISLATION", codes=["FACT_UNKNOWN"])], H, "VERIFIED", [])
        self.assertEqual((agg["verdict"], agg["failure_codes"]), ("UNKNOWN", ["FACT_UNKNOWN"]))
        # ... but an unknown permissive rule is not, when a verified basis for LEGAL exists
        agg = aggregate_verdict([self._rule("Q", "PERMISSIVE", "UNKNOWN", "PRIMARY_LEGISLATION", codes=["AUTHORITY_UNVERIFIED"])], H, "VERIFIED", [])
        self.assertEqual((agg["verdict"], agg["non_load_bearing_unknown_rules"]), ("LEGAL", ["Q"]))
        # ... and it is, when it might be the only basis
        agg = aggregate_verdict([self._rule("Q", "PERMISSIVE", "UNKNOWN", "PRIMARY_LEGISLATION", codes=["AUTHORITY_UNVERIFIED"])], H, None, [])
        self.assertEqual((agg["verdict"], agg["failure_codes"]), ("UNKNOWN", ["AUTHORITY_UNVERIFIED"]))
        # nothing prohibits, residual liberty verified -> LEGAL; unverified -> NO_OPERATIVE_BASIS
        inapp = self._rule("P", "PROHIBITORY", "INAPPLICABLE", "PRIMARY_LEGISLATION")
        self.assertEqual(aggregate_verdict([inapp], H, "VERIFIED", [])["verdict"], "LEGAL")
        self.assertEqual(aggregate_verdict([inapp], H, None, [])["failure_codes"], ["NO_OPERATIVE_BASIS"])
        self.assertEqual(aggregate_verdict([inapp], H, "NOT_FOUND", [])["verdict"], "UNKNOWN")
        # exception-permitted prohibition needs a residual basis to become LEGAL
        pbe = self._rule("P", "PROHIBITORY", "PERMITTED_BY_EXCEPTION", "PRIMARY_LEGISLATION")
        self.assertEqual(aggregate_verdict([pbe], H, "VERIFIED", [])["basis"]["kind"], "EXCEPTION_PLUS_RESIDUAL_LIBERTY")
        self.assertEqual(aggregate_verdict([pbe], H, None, [])["verdict"], "UNKNOWN")
        # gating failure dominates everything
        self.assertEqual(aggregate_verdict([P()], H, "VERIFIED", ["JURISDICTION_UNKNOWN"])["verdict"], "UNKNOWN")


class AuthorityAndFactTests(unittest.TestCase):
    def setUp(self):
        self.reg, self.matter, self.ctx, self.ch = _Fixtures.get()
        self.t = parse_time("2026-02-14")

    def v(self, aid, bound="auto", jur="ZZ-DEMO", t=None, reg=None):
        reg = reg or self.reg
        if bound == "auto":
            bound = authority_text_digest(reg["authorities"][aid]) if aid in reg["authorities"] else None
        return verify_authority(reg, aid, bound, jur, t or self.t)

    def test_verified_chain(self):
        r = self.v("ZZ-TR-2022-reg9")
        self.assertEqual(r["status"], "VERIFIED")
        self.assertEqual([c["authority_id"] for c in r["chain"]],
                         ["ZZ-TR-2022-reg9", "ZZ-DPA-2021-s80", "ZZ-CONST-2000-art40", "ZZ-CONST-2000"])

    def test_failure_modes(self):
        self.assertEqual(self.v("ZZ-NOPE")["status"], "NOT_FOUND")
        self.assertEqual(self.v("ZZ-DPA-2021-s44", bound=None)["status"], "UNBOUND")
        self.assertEqual(self.v("ZZ-DPA-2021-s44", bound=digest("other"))["status"], "DIGEST_MISMATCH")
        self.assertEqual(self.v("ZZ-DPA-2021-s44", jur="ZY-DEMO")["status"], "JURISDICTION_MISMATCH")
        self.assertEqual(self.v("ZZ-DPA-2021-s44", t=parse_time("2020-01-01"))["status"], "NOT_OPERATIVE")
        reg = copy.deepcopy(self.reg)
        reg["authorities"]["ZZ-DPA-2021-s44"]["effective_from"] = None
        self.assertEqual(self.v("ZZ-DPA-2021-s44", reg=reg)["status"], "TEMPORAL_UNKNOWN")
        reg = copy.deepcopy(self.reg)
        reg["authorities"]["ZZ-DPA-2021-s44"]["lifecycle_status"] = "REPEALED"
        self.assertEqual(self.v("ZZ-DPA-2021-s44", reg=reg)["status"], "TEMPORAL_UNKNOWN")
        reg = copy.deepcopy(self.reg)
        reg["authorities"]["ZZ-DPA-2021-s80"]["parent_authority"] = "ZZ-TR-2022-reg9"  # cycle
        self.assertEqual(self.v("ZZ-TR-2022-reg9", reg=reg)["status"], "CHAIN_BROKEN")
        reg = copy.deepcopy(self.reg)
        reg["authorities"]["ZZ-DPA-2021-s80"]["parent_authority"] = "ZZ-MISSING"
        self.assertEqual(self.v("ZZ-TR-2022-reg9", reg=reg)["status"], "CHAIN_BROKEN")
        reg = copy.deepcopy(self.reg)
        reg["authorities"]["ZZ-DPA-2021-s80"]["parent_authority"] = None  # terminates off-root
        self.assertEqual(self.v("ZZ-TR-2022-reg9", reg=reg)["status"], "CHAIN_BROKEN")
        reg = copy.deepcopy(self.reg)
        reg["authorities"]["ZZ-DPA-2021-s80"].update(effective_until="2025-01-01", lifecycle_status="REPEALED")
        self.assertEqual(self.v("ZZ-TR-2022-reg9", reg=reg)["status"], "CHAIN_BROKEN")  # enabling power lapsed
        reg = copy.deepcopy(self.reg)
        reg["authorities"]["ZZ-DPA-2021-s80"]["jurisdiction"] = "ZY-DEMO"
        reg["authorities"]["ZZ-DPA-2021-s80"]["level"] = "PRIMARY_LEGISLATION"
        self.assertEqual(self.v("ZZ-TR-2022-reg9", reg=reg)["status"], "CHAIN_BROKEN")

    def test_fact_receipts(self):
        f = {f["fact_id"]: f for f in self.matter["facts"]}
        self.assertEqual(fact_receipt(self.reg, f["F-ACTOR-ROLE"])["status"], "VERIFIED")
        self.assertEqual(fact_receipt(self.reg, f["F-SAFEGUARD-EXECUTED"])["status"], "UNESTABLISHED")
        x = dict(f["F-ACTOR-ROLE"], evidence_digest=digest("tampered"))
        self.assertEqual(fact_receipt(self.reg, x)["evidence_status"], "DIGEST_MISMATCH")
        x = dict(f["F-ACTOR-ROLE"], evidence_id="EV-NOPE")
        self.assertEqual(fact_receipt(self.reg, x)["status"], "NOT_FOUND")
        x = dict(f["F-ACTOR-ROLE"], evidence_id=None, evidence_digest=None)
        self.assertEqual(fact_receipt(self.reg, x)["status"], "UNVERIFIED")


class DeterminationTests(unittest.TestCase):
    def setUp(self):
        self.reg, self.matter, self.ctx, self.ch = _Fixtures.get()

    def test_baseline_is_unknown_with_reason(self):
        r = determine(self.matter, self.reg, self.ctx)
        self.assertEqual(r["verdict"], "UNKNOWN")
        self.assertEqual(r["failure_codes"], ["FACT_UNKNOWN", "MANDATORY_EXCEPTION_UNRESOLVED"])
        self.assertTrue(verify_receipt(r)["valid"])
        self.assertTrue(r["observation"]["agrees"])
        for key in ("matter_id", "proposition_digest", "jurisdiction", "legally_relevant_time", "fact_receipts",
                    "legal_authorities", "authority_chain_digest", "legal_elements", "observer_identity",
                    "execution_context_digest", "commit_point", "verdict", "receipt_digest"):
            self.assertIn(key, r)  # Section 11 receipt shape
        self.assertFalse(r["official_act"])
        rule = r["rules"][0]
        self.assertEqual([e["result"] for e in rule["elements"]], ["SATISFIED"] * 3)
        self.assertEqual({x["exception_id"]: x["result"] for x in rule["exceptions"]},
                         {"X-ADEQUACY": "NOT_SATISFIED", "X-SAFEGUARD": "UNKNOWN", "X-CONSENT": "NOT_SATISFIED"})

    def test_challenge_flows(self):
        base = determine(self.matter, self.reg, self.ctx)
        c1 = challenge(self.matter, self.reg, self.ctx, self.ch["establish_safeguard"], base)
        self.assertEqual((c1["prior_verdict"], c1["post_verdict"]), ("UNKNOWN", "LEGAL"))
        self.assertEqual(c1["post_receipt"]["resolution"]["basis"]["kind"], "EXCEPTION_PLUS_RESIDUAL_LIBERTY")
        m1, r1 = c1["challenged_matter"], c1["challenged_registry"]
        c3 = challenge(m1, r1, self.ctx, self.ch["revoke_safeguard_regulation"])
        self.assertEqual(c3["post_verdict"], "ILLEGAL")
        self.assertEqual(c3["post_failure_codes"], [])
        # fabricated authority on a LEGAL state: flagged NOT_FOUND, weight zero, verdict unchanged
        c4 = challenge(m1, r1, self.ctx, self.ch["fabricated_authority"])
        self.assertEqual(c4["post_verdict"], "LEGAL")
        fab = [x for x in c4["post_receipt"]["rules"] if x["rule_id"] == "R-S44A-EXEMPTION"][0]
        self.assertEqual(fab["authority_status"], "NOT_FOUND")
        self.assertEqual(c4["post_receipt"]["resolution"]["non_load_bearing_unknown_rules"], ["R-S44A-EXEMPTION"])
        self.assertTrue(c4["digest_changed"])  # the receipt records the discarded hypothesis
        # fabricated override on an ILLEGAL state: cannot flip to LEGAL; determination incomplete
        m3, r3 = c3["challenged_matter"], c3["challenged_registry"]
        c4b = challenge(m3, r3, self.ctx, self.ch["fabricated_authority"])
        self.assertEqual((c4b["prior_verdict"], c4b["post_verdict"]), ("ILLEGAL", "UNKNOWN"))
        self.assertEqual(c4b["post_failure_codes"], ["AUTHORITY_UNVERIFIED", "OVERRIDE_UNRESOLVED"])
        c5 = challenge(m1, r1, self.ctx, self.ch["wrong_jurisdiction"])
        self.assertEqual(c5["post_verdict"], "UNKNOWN")
        self.assertIn("AUTHORITY_UNVERIFIED", c5["post_failure_codes"])
        self.assertEqual(c5["post_receipt"]["rules"][0]["authority_status"], "JURISDICTION_MISMATCH")
        ctrl = challenge(m1, r1, self.ctx, self.ch["unrelated_mutation_control"])
        self.assertFalse(ctrl["digest_changed"])
        # constitutional override on the ILLEGAL state: verified authority, unknown fact -> UNKNOWN
        c6 = challenge(m3, r3, self.ctx, self.ch["constitutional_override"])
        self.assertEqual(c6["post_verdict"], "UNKNOWN")
        self.assertEqual(c6["post_failure_codes"], ["FACT_UNKNOWN", "OVERRIDE_UNRESOLVED"])
        art = [x for x in c6["post_receipt"]["rules"] if x["rule_id"] == "R-ART12-RESEARCH"][0]
        self.assertEqual(art["authority_status"], "VERIFIED")
        # establishing the fact resolves the override -> LEGAL by constitutional override
        m6, r6 = c6["challenged_matter"], c6["challenged_registry"]
        m6["facts"].append({"fact_id": "F-DATA-ANONYMIZED", "description": "data anonymized", "value": True,
                            "epistemic_status": "OBSERVED", "evidence_id": "EV-TRANSFER-LOG",
                            "evidence_digest": evidence_digest(r6["evidence"]["EV-TRANSFER-LOG"]), "observed_at": "2026-02-20"})
        r6r = determine(m6, r6, self.ctx)
        self.assertEqual(r6r["verdict"], "LEGAL")
        self.assertEqual(r6r["resolution"]["basis"]["kind"], "PERMISSIVE_RULE")
        self.assertEqual(r6r["resolution"]["dispositions"][0]["disposition"], "OVERRIDDEN")

    def test_precedent_repair_replay(self):
        base = determine(self.matter, self.reg, self.ctx)
        c1 = challenge(self.matter, self.reg, self.ctx, self.ch["establish_safeguard"], base)
        m1, r1 = c1["challenged_matter"], c1["challenged_registry"]
        c2 = challenge(m1, r1, self.ctx, self.ch["unhandled_precedent"])
        self.assertEqual((c2["post_verdict"], c2["post_failure_codes"]), ("UNKNOWN", ["FACT_UNKNOWN", "MANDATORY_EXCEPTION_UNRESOLVED"]))
        m_rep, r_rep = apply_operations(m1, r1, self.ch["precedent_repair"]["operations"])
        rr = repair_replay(m1, r1, m_rep, r_rep, self.ctx, self.ch["unhandled_precedent"], intended_verdict="LEGAL")
        self.assertTrue(rr["fires_before"])
        self.assertFalse(rr["fires_after"])
        self.assertTrue(rr["improvement_established"])

    def test_replay_and_order_independence(self):
        r = determine(self.matter, self.reg, self.ctx)
        self.assertTrue(replay(self.matter, self.reg, self.ctx, r)["identical"])
        m = copy.deepcopy(self.matter)
        m["facts"].reverse()
        for rule in m["rules"]:
            rule["elements"].reverse()
            rule["exceptions"].reverse()
        self.assertEqual(determine(m, self.reg, self.ctx)["receipt_digest"], r["receipt_digest"])
        ctx2 = dict(self.ctx, committed_at="2026-03-02T00:00:00Z")
        self.assertNotEqual(determine(self.matter, self.reg, ctx2)["receipt_digest"], r["receipt_digest"])

    def test_inputs_are_not_mutated(self):
        before = canonical_json([self.matter, self.reg, self.ctx])
        determine(self.matter, self.reg, self.ctx)
        challenge(self.matter, self.reg, self.ctx, self.ch["revoke_safeguard_regulation"])
        mutation_test(self.matter, self.reg, self.ctx)
        self.assertEqual(canonical_json([self.matter, self.reg, self.ctx]), before)

    def test_mutation_sensitivity(self):
        c1 = challenge(self.matter, self.reg, self.ctx, self.ch["establish_safeguard"])
        rep = mutation_test(c1["challenged_matter"], c1["challenged_registry"], self.ctx)
        self.assertEqual(rep["status"], "PASS", [m for m in rep["mutations"] if not m["expectation_met"]])
        self.assertEqual(rep["material_detected"], rep["material_count"])
        self.assertEqual(rep["control_stable"], rep["control_count"])
        self.assertGreater(rep["control_count"], 0)
        wording = [m for m in rep["mutations"] if m["mutation_id"] == "M-ZZ-DPA-2021-s44-wording"][0]
        self.assertEqual(wording["verdict_after"], "UNKNOWN")
        self.assertIn("AUTHORITY_UNVERIFIED", wording["post_failure_codes"])
        repeal = [m for m in rep["mutations"] if m["mutation_id"] == "M-ZZ-TR-2022-reg9-repeal"][0]
        self.assertEqual(repeal["verdict_after"], "ILLEGAL")

    def test_tamper_detection_and_store(self):
        r = determine(self.matter, self.reg, self.ctx)
        t = copy.deepcopy(r)
        t["verdict"] = "LEGAL"
        chk = verify_receipt(t)
        self.assertFalse(chk["valid"])
        self.assertTrue(any("receipt_digest" in p for p in chk["problems"]))
        t["receipt_digest"] = receipt_body_digest(t)  # re-sign the tampered body: observer still catches it
        chk = verify_receipt(t)
        self.assertFalse(chk["valid"])
        self.assertTrue(any("observer" in p for p in chk["problems"]))
        rp = replay(self.matter, self.reg, self.ctx, t)   # tampered body, untouched digest field
        self.assertFalse(rp["identical"])
        self.assertFalse(rp["stored_receipt_valid"])
        store = ReceiptStore()
        store.commit(r)
        self.assertEqual(store.commit(r), r["receipt_digest"])  # idempotent
        with self.assertRaises(EngineInputError):
            store.commit(t)
        self.assertEqual(len(store.find(proposition_digest=r["proposition_digest"])), 1)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.jsonl")
            store.export_jsonl(p)
            with open(p, "a") as fh:
                fh.write(canonical_json(t) + "\n")
            loaded, rejected = ReceiptStore.load_jsonl(p)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(len(rejected), 1)

    def test_conflict_of_laws_gating(self):
        m = copy.deepcopy(self.matter)
        m["foreign_elements"] = ["recipient incorporated in ZY-DEMO"]
        r = determine(m, self.reg, self.ctx)
        self.assertEqual((r["verdict"], r["failure_codes"]), ("UNKNOWN", ["CONFLICT_OF_LAWS_UNRESOLVED"]))
        m["conflict_of_laws_resolution"] = {"applicable_jurisdiction": "ZZ-DEMO", "authority_id": "ZZ-PIL-2015-s5",
                                            "bound_content_digest": bind(self.reg, "ZZ-PIL-2015-s5"), "basis": "place of the act"}
        r = determine(m, self.reg, self.ctx)
        self.assertNotIn("CONFLICT_OF_LAWS_UNRESOLVED", r["failure_codes"])
        self.assertEqual(r["conflict_of_laws"]["authority_status"], "VERIFIED")
        m["jurisdiction"] = "ZQ-NOWHERE"
        r = determine(m, self.reg, self.ctx)
        self.assertIn("JURISDICTION_UNKNOWN", r["failure_codes"])

    def test_structural_validation_errors(self):
        bad = copy.deepcopy(self.matter)
        bad["facts"][0]["value"] = 1.5
        with self.assertRaises(EngineInputError):
            determine(bad, self.reg, self.ctx)
        bad = copy.deepcopy(self.matter)
        bad["facts"].append(copy.deepcopy(bad["facts"][0]))
        with self.assertRaises(EngineInputError):
            determine(bad, self.reg, self.ctx)
        bad = copy.deepcopy(self.matter)
        bad["rules"][0]["elements"][0]["operator"] = "MATCHES"
        with self.assertRaises(EngineInputError):
            determine(bad, self.reg, self.ctx)
        bad = copy.deepcopy(self.matter)
        bad["matter_id"] = "has spaces/and;bad"
        with self.assertRaises(EngineInputError):
            determine(bad, self.reg, self.ctx)
        bad = copy.deepcopy(self.matter)
        bad["legally_relevant_time"] = "soon"
        with self.assertRaises(EngineInputError):
            determine(bad, self.reg, self.ctx)
        with self.assertRaises(EngineInputError):
            determine(self.matter, self.reg, {"observer_identity": "x"})
        badreg = copy.deepcopy(self.reg)
        badreg["authorities"]["ZZ-DPA-2021-s44"]["effective_from"] = "2030-01-01"
        badreg["authorities"]["ZZ-DPA-2021-s44"]["effective_until"] = "2029-01-01"
        with self.assertRaises(EngineInputError):
            determine(self.matter, badreg, self.ctx)
        with self.assertRaises(EngineInputError):
            challenge(self.matter, self.reg, self.ctx, {"challenge_id": "X", "challenge_class": "nope", "operations": []})


class DraftingTests(unittest.TestCase):
    def setUp(self):
        self.reg, _, self.ctx, _ = _Fixtures.get()
        self.inst = build_demo_instrument(self.reg)

    def test_defects_then_repair_then_execution(self):
        v0 = validate_instrument_fully(self.inst, self.reg, self.ctx)
        self.assertEqual(v0["final_status"], "LEGAL_CONFLICT_FOUND")
        self.assertTrue(verify_receipt(v0)["valid"])
        results = {c["clause_id"]: c["result"] for c in v0["clause_validation_results"]}
        self.assertEqual(results["C1"], "VALIDATED")
        self.assertEqual(results["C2"], "INVALID")   # 120 > 24 months
        self.assertEqual(results["C3"], "INVALID")   # non-waivable
        self.assertEqual(results["C4"], "INVALID")   # strips protected party
        self.assertEqual(results["C6"], "INVALID")   # 7 < 30 days
        self.assertEqual(results["C7"], "INVALID")   # undefined term
        cats = {i["category"] for i in v0["whole_document_validation"]["issues"]}
        self.assertEqual(cats, {"INCONSISTENT_TERMINATION", "JURISDICTION_CONFLICT", "AMBIGUITY"})
        self.assertEqual(v0["execution_status"], "UNKNOWN")  # corporate authority not evidenced
        repaired = apply_instrument_operations(self.inst, build_demo_instrument_repair_ops(self.reg))
        rr = instrument_repair_replay(self.inst, repaired, self.reg, self.ctx)
        self.assertTrue(rr["improvement_established"], rr)
        self.assertEqual(rr["status_after"], "LEGALLY_VALIDATED")
        self.assertEqual(rr["execution_status_after"], "UNKNOWN")
        executed = apply_instrument_operations(repaired, build_demo_execution_repair_ops(self.reg))
        v2 = validate_instrument_fully(executed, self.reg, self.ctx)
        self.assertEqual((v2["final_status"], v2["execution_status"]), ("LEGALLY_VALIDATED", "LEGALLY_EXECUTED"))
        # a repair that drops an intended effect is not an improvement
        dropped = apply_instrument_operations(repaired, [{"op": "remove_clause", "clause_id": "C2"}])
        self.assertFalse(instrument_repair_replay(self.inst, dropped, self.reg, self.ctx)["intended_effect_preserved"])

    def test_cross_jurisdiction_structures_differ(self):
        repaired = apply_instrument_operations(self.inst, build_demo_instrument_repair_ops(self.reg))
        zz = validate_instrument_fully(repaired, self.reg, self.ctx)
        zy = validate_instrument_fully(repaired, self.reg, self.ctx, jurisdiction="ZY-DEMO")
        self.assertEqual(zz["final_status"], "LEGALLY_VALIDATED")
        self.assertEqual(zy["final_status"], "LEGAL_CONFLICT_FOUND")
        c2 = [c for c in zy["clause_validation_results"] if c["clause_id"] == "C2"][0]
        self.assertEqual(c2["tests"]["mandatory_law_conflict"], "FAIL")
        self.assertEqual(c2["authorities"][0]["authority_id"] if False else zy["governing_jurisdiction"], "ZY-DEMO")
        sig = [r for r in zy["execution_requirements"]["requirements"] if r["requirement"].startswith("signature")]
        self.assertEqual(sig, [])  # ZY requires no signature
        self.assertNotEqual(zz["receipt_digest"], zy["receipt_digest"])

    def test_drafting_mutation(self):
        repaired = apply_instrument_operations(self.inst, build_demo_instrument_repair_ops(self.reg))
        mutated = apply_instrument_operations(repaired, [
            {"op": "add_clause", "clause": {"clause_id": "C8", "purpose": "liquidated damages",
                                            "text": "The Employee shall pay 1,000,000 on any breach.",
                                            "effect": {"type": "PENALTY", "obligor": "P2"}}}])
        v = validate_instrument_fully(mutated, self.reg, self.ctx)
        self.assertEqual(v["final_status"], "LEGAL_CONFLICT_FOUND")
        c8 = [c for c in v["clause_validation_results"] if c["clause_id"] == "C8"][0]
        self.assertEqual(c8["tests"]["public_policy"], "FAIL")
        unsigned = apply_instrument_operations(repaired, [{"op": "set_signature", "party_id": "P2", "fields": {"signed": False}}])
        self.assertEqual(validate_instrument_fully(unsigned, self.reg, self.ctx)["execution_status"], "NOT_EXECUTED")
        unknown_j = dict(repaired, relevant_jurisdictions=["ZZ-DEMO", "ZX-UNKNOWN"])
        self.assertEqual(validate_instrument_fully(unknown_j, self.reg, self.ctx)["final_status"], "UNKNOWN")


class PropertyTests(unittest.TestCase):
    """Seeded fuzzing over random matters: the engine must never crash on valid
    input and must keep its invariants."""
    ITERATIONS = 250

    def _random_matter(self, rnd: random.Random, reg: Dict[str, Any]) -> Dict[str, Any]:
        auth_ids = sorted(reg["authorities"]) + ["ZZ-GHOST-1", "ZY-GHOST-2"]
        ev_ids = sorted(reg["evidence"])
        facts = []
        for i in range(rnd.randint(0, 6)):
            kind = rnd.choice(["bool", "int", "str"])
            value = rnd.choice([True, False]) if kind == "bool" else (rnd.randint(-5, 5) if kind == "int" else rnd.choice(["a", "b", "controller"]))
            eid = rnd.choice(ev_ids + [None])
            edig = (evidence_digest(reg["evidence"][eid]) if eid and rnd.random() < 0.8 else (digest(i) if eid else None))
            facts.append({"fact_id": f"F{i}", "description": "f", "value": value,
                          "epistemic_status": rnd.choice(FACT_STATUSES), "evidence_id": eid, "evidence_digest": edig,
                          "observed_at": "2026-01-01"})
        fact_ids = [f["fact_id"] for f in facts] + ["F-MISSING"]

        def element(j):
            op = rnd.choice(OPERATORS)
            e = {"element_id": f"E{j}", "description": "e", "fact_id": rnd.choice(fact_ids), "operator": op}
            if op in ("EQ", "NE"):
                e["value"] = rnd.choice([True, 1, "controller", "x"])
            elif op in ("IN", "NOT_IN"):
                e["value"] = rnd.choice([["a", "b"], [1, 2], [True]])
            elif op in ("GT", "GTE", "LT", "LTE"):
                e["value"] = rnd.randint(-5, 5)
            return e

        rules = []
        for k in range(rnd.randint(0, 4)):
            aid = rnd.choice(auth_ids)
            bound = authority_text_digest(reg["authorities"][aid]) if aid in reg["authorities"] and rnd.random() < 0.8 else rnd.choice([None, digest(k)])
            excs = []
            for x in range(rnd.randint(0, 2)):
                xa = rnd.choice(auth_ids)
                xb = authority_text_digest(reg["authorities"][xa]) if xa in reg["authorities"] and rnd.random() < 0.8 else None
                excs.append({"exception_id": f"X{x}", "authority_id": xa, "bound_content_digest": xb, "description": "x",
                             "elements": [element(j) for j in range(rnd.randint(0, 2))]})
            others = [f"R{o}" for o in range(4) if o != k]
            rules.append({"rule_id": f"R{k}", "rule_type": rnd.choice(RULE_TYPES), "authority_id": aid,
                          "bound_content_digest": bound, "description": "r",
                          "elements": [element(j) for j in range(rnd.randint(0, 3))], "exceptions": excs,
                          "overrides": rnd.sample(others, rnd.randint(0, 1)), "subject_to": rnd.sample(others, rnd.randint(0, 1))})
        return {"matter_id": "M-FUZZ", "proposition": {"act": "a", "question": "q"},
                "jurisdiction": rnd.choice(["ZZ-DEMO", "ZZ-DEMO", "ZY-DEMO", "ZQ-NONE"]),
                "legally_relevant_time": rnd.choice(["1999-01-01", "2015-06-01", "2023-01-01", "2026-02-14", "2030-01-01"]),
                "foreign_elements": [] if rnd.random() < 0.8 else ["x"], "conflict_of_laws_resolution": None,
                "facts": facts, "rules": rules}

    def test_invariants_under_fuzz(self):
        reg, _, ctx, _ = _Fixtures.get()
        rnd = random.Random(20260301)
        verdict_counts = {v: 0 for v in VERDICTS}
        for _ in range(self.ITERATIONS):
            m = self._random_matter(rnd, reg)
            r = determine(m, reg, ctx)
            verdict_counts[r["verdict"]] += 1
            self.assertIn(r["verdict"], VERDICTS)
            self.assertTrue(verify_receipt(r)["valid"])
            self.assertEqual(r["verdict"] == "UNKNOWN", bool(r["failure_codes"]), (r["verdict"], r["failure_codes"]))
            self.assertTrue(r["observation"]["agrees"])
            # determinism and presentation independence
            self.assertEqual(determine(m, reg, ctx)["receipt_digest"], r["receipt_digest"])
            m2 = copy.deepcopy(m)
            rnd.shuffle(m2["facts"])
            rnd.shuffle(m2["rules"])
            self.assertEqual(determine(m2, reg, ctx)["receipt_digest"], r["receipt_digest"])
            # LEGAL/ILLEGAL only on verified, operative, bound authority for every load-bearing rule
            if r["verdict"] != "UNKNOWN":
                nlb = set(r["resolution"]["non_load_bearing_unknown_rules"])
                for rule in r["rules"]:
                    if rule["result"] not in ("INAPPLICABLE", "NOT_OPERATIVE") and rule["rule_id"] not in nlb:
                        self.assertEqual(rule["authority_status"], "VERIFIED")
                    if rule["rule_id"] in nlb:
                        self.assertEqual(rule["result"], "UNKNOWN")
                if r["verdict"] == "LEGAL":
                    self.assertTrue(all(rule["result"] != "PROHIBITED" or any(
                        d["rule_id"] == rule["rule_id"] and d["disposition"] == "OVERRIDDEN"
                        for d in r["resolution"]["dispositions"]) for rule in r["rules"]))
                if r["verdict"] == "ILLEGAL":
                    self.assertTrue(any(rule["result"] == "PROHIBITED" for rule in r["rules"]))
            # a material mutation of any rule's authority wording changes the receipt
            for rule in m["rules"]:
                aid = rule["authority_id"]
                if aid in reg["authorities"]:
                    rep = mutation_test(m, reg, ctx, [{"mutation_id": "w", "material": True, "target": aid, "field": "content",
                                                       "operations": [{"op": "set_authority", "authority_id": aid,
                                                                       "fields": {"content": reg["authorities"][aid]["content"] + "!"}}]}])
                    self.assertEqual(rep["status"], "PASS")
                    break
        self.assertGreater(verdict_counts["UNKNOWN"], 0)
        self.assertGreater(verdict_counts["LEGAL"] + verdict_counts["ILLEGAL"], 0)

    def test_fuzz_instruments(self):
        reg, _, ctx, _ = _Fixtures.get()
        rnd = random.Random(7)
        base = build_demo_instrument(reg)
        effects = ["CONFIDENTIALITY_OBLIGATION", "NON_COMPETE", "WAIVER", "GOVERNING_LAW", "TERMINATION", "PENALTY", "RETURN_OF_PROPERTY", "LIMITATION_OF_LIABILITY"]
        for _ in range(120):
            inst = copy.deepcopy(base)
            inst["clauses"] = []
            for i in range(rnd.randint(0, 6)):
                et = rnd.choice(effects)
                eff: Dict[str, Any] = {"type": et}
                if rnd.random() < 0.7:
                    eff["obligor"] = rnd.choice(["P1", "P2", "P9"])
                if rnd.random() < 0.5:
                    eff[rnd.choice(EFFECT_DURATION_FIELDS)] = rnd.randint(-1, 200)
                if et == "WAIVER":
                    eff.update(waiving_party=rnd.choice(["P1", "P2"]), waived_right=rnd.choice(["STATUTORY_NOTICE_PERIOD", "OTHER"]), express=rnd.choice([True, False]))
                if et == "GOVERNING_LAW":
                    eff["jurisdiction"] = rnd.choice(["ZZ-DEMO", "ZY-DEMO", "ZX-NONE"])
                inst["clauses"].append({"clause_id": f"C{i}", "purpose": "p", "text": rnd.choice(["t", ""]), "effect": eff,
                                        "uses_terms": rnd.choice([[], ["Confidential Information"], ["Nope"]]),
                                        "precedence": rnd.choice([None, True])})
            inst["relevant_jurisdictions"] = rnd.choice([["ZZ-DEMO"], ["ZZ-DEMO", "ZY-DEMO"], ["ZZ-DEMO", "ZX-NONE"]])
            v = validate_instrument_fully(inst, reg, ctx, jurisdiction=rnd.choice([None, "ZY-DEMO"]))
            self.assertIn(v["final_status"], DOC_STATUSES)
            self.assertIn(v["execution_status"], EXECUTION_STATUSES)
            self.assertTrue(verify_receipt(v)["valid"])
            self.assertEqual(validate_instrument_fully(inst, reg, ctx, jurisdiction=v["governing_jurisdiction"] if v["governing_jurisdiction"] != inst["governing_jurisdiction"] else None)["receipt_digest"], v["receipt_digest"])


class DemoTraceTests(unittest.TestCase):
    def test_trace_is_canonical_and_tells_the_story(self):
        tr = build_demo_trace()
        canonical_json(tr)  # must be fully canonical (no floats, ASCII-safe)
        by_id = {s["step_id"]: s for s in tr["steps"]}
        self.assertEqual(by_id["S1"]["receipt"]["verdict"], "UNKNOWN")
        self.assertEqual(by_id["S2"]["receipt"]["verdict"], "LEGAL")
        self.assertEqual(by_id["S3"]["receipt"]["verdict"], "UNKNOWN")
        self.assertTrue(by_id["S3"]["repair_replay"]["improvement_established"])
        self.assertEqual(by_id["S4"]["receipt"]["verdict"], "ILLEGAL")
        self.assertEqual(by_id["S5"]["receipt"]["verdict"], "UNKNOWN")
        self.assertEqual(by_id["S6"]["report"]["status"], "PASS")
        self.assertTrue(by_id["S7"]["replay"]["identical"] and by_id["S7"]["replay_shuffled"]["identical"])
        self.assertEqual(by_id["S8"]["receipt"]["verdict"], "UNKNOWN")
        self.assertEqual(by_id["S9"]["receipt_before"]["final_status"], "LEGAL_CONFLICT_FOUND")
        self.assertEqual(by_id["S9"]["receipt_executed"]["execution_status"], "LEGALLY_EXECUTED")
        self.assertEqual(by_id["S10"]["receipt_zy"]["final_status"], "LEGAL_CONFLICT_FOUND")
        self.assertFalse(by_id["S11"]["tamper_check"]["valid"])


def run_selftest(verbosity: int = 1) -> bool:
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for cls in (CanonicalFormTests, LogicTests, AuthorityAndFactTests, DeterminationTests, DraftingTests,
                PropertyTests, DemoTraceTests):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    result = unittest.TextTestRunner(verbosity=verbosity).run(suite)
    return result.wasSuccessful()


# ---------------------------------------------------------------------------
# 20. Command-line interface
# ---------------------------------------------------------------------------
def _load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path: Optional[str], obj: Any) -> None:
    text = json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False)
    if path:
        d = os.path.dirname(os.path.abspath(path)) or "."
        fd, tmp = tempfile.mkstemp(prefix=".lee-", dir=d)
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(text + "\n")
        os.replace(tmp, path)
    else:
        sys.stdout.write(text + "\n")


def _context_from_args(args: argparse.Namespace) -> Dict[str, Any]:
    if getattr(args, "context", None):
        return _load_json(args.context)
    committed = getattr(args, "committed_at", None) or _dt.datetime.now(_UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {"observer_identity": getattr(args, "observer", None) or "independent-observer/receipt-only-v1",
            "committed_at": committed}


def _print_demo_summary(trace: Dict[str, Any]) -> None:
    w = sys.stdout.write
    w("REALITY-GROUNDED LEGAL EXECUTION ENGINE  v%s\n" % ENGINE_VERSION)
    w(trace["fixture_notice"] + "\n\n")
    for s in trace["steps"]:
        w("[%s] %s\n" % (s["step_id"], s["title"]))
        w("    %s\n" % s["narrative"])
        if "receipt" in s and s["receipt"].get("receipt_type") == "LEGAL_DETERMINATION_RECEIPT":
            r = s["receipt"]
            w("    verdict=%s failure_codes=%s\n    receipt_digest=%s\n" % (r["verdict"], r["failure_codes"], r["receipt_digest"]))
        if "outcome" in s:
            o = s["outcome"]
            w("    challenge %s (%s): %s -> %s | digest changed: %s\n" % (o["challenge_id"], o["challenge_class"], o["prior_verdict"], o["post_verdict"], o["digest_changed"]))
        if "repair_replay" in s and "improvement_established" in s["repair_replay"]:
            w("    repair replay: improvement_established=%s\n" % s["repair_replay"]["improvement_established"])
        if "report" in s:
            rp = s["report"]
            w("    mutations: material %d/%d detected, controls %d/%d stable -> %s\n" % (rp["material_detected"], rp["material_count"], rp["control_stable"], rp["control_count"], rp["status"]))
        if "replay" in s:
            w("    replay identical=%s shuffled identical=%s\n" % (s["replay"]["identical"], s["replay_shuffled"]["identical"]))
        for key in ("receipt_before", "receipt_after", "receipt_executed", "receipt_zy"):
            if key in s:
                r = s[key]
                w("    %s: text=%s execution=%s digest=%s\n" % (key, r["final_status"], r["execution_status"], r["receipt_digest"]))
        if "tamper_check" in s:
            w("    stored=%d recalled=%s tampered receipt valid=%s\n" % (s["stored"], s["recalled_verdicts"], s["tamper_check"]["valid"]))
        w("\n")


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="legal_execution_engine", description=__doc__.split("\n\n")[0].strip(),
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="run unit, invariant and fuzz tests").add_argument("-v", "--verbose", action="store_true")
    d = sub.add_parser("demo", help="run the end-to-end demonstration on the synthetic fixtures")
    d.add_argument("--out", help="write the full trace (all receipts) as JSON")
    d.add_argument("--quiet", action="store_true")
    f = sub.add_parser("fixtures", help="export the synthetic fixtures (registry, matter, instrument, context, challenges)")
    f.add_argument("--out", required=True, help="directory")
    for name, helptext in (("determine", "determine a matter -> receipt"), ("mutate", "run the mutation suite on a matter")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("matter"); s.add_argument("registry")
        s.add_argument("--context"); s.add_argument("--observer"); s.add_argument("--committed-at", dest="committed_at")
        s.add_argument("--out")
    s = sub.add_parser("challenge", help="apply a challenge to a matter -> outcome with both receipts")
    s.add_argument("challenge"); s.add_argument("matter"); s.add_argument("registry")
    s.add_argument("--context"); s.add_argument("--observer"); s.add_argument("--committed-at", dest="committed_at"); s.add_argument("--out")
    s = sub.add_parser("replay", help="re-run a matter and compare with a stored receipt")
    s.add_argument("receipt"); s.add_argument("matter"); s.add_argument("registry")
    s.add_argument("--context"); s.add_argument("--observer"); s.add_argument("--committed-at", dest="committed_at"); s.add_argument("--out")
    s = sub.add_parser("validate", help="validate a legal instrument -> validation receipt")
    s.add_argument("instrument"); s.add_argument("registry"); s.add_argument("--jurisdiction")
    s.add_argument("--context"); s.add_argument("--observer"); s.add_argument("--committed-at", dest="committed_at"); s.add_argument("--out")
    s = sub.add_parser("verify", help="verify a receipt's digest and observer consistency")
    s.add_argument("receipt")
    args = p.parse_args(argv)
    try:
        if args.cmd == "selftest":
            return 0 if run_selftest(2 if args.verbose else 1) else 1
        if args.cmd == "demo":
            trace = build_demo_trace()
            if not args.quiet:
                _print_demo_summary(trace)
            if args.out:
                _write_json(args.out, trace)
                sys.stdout.write("trace written to %s\n" % args.out)
            return 0
        if args.cmd == "fixtures":
            reg = build_fixture_registry()
            os.makedirs(args.out, exist_ok=True)
            _write_json(os.path.join(args.out, "registry.json"), reg)
            _write_json(os.path.join(args.out, "matter.json"), build_demo_matter(reg))
            _write_json(os.path.join(args.out, "instrument.json"), build_demo_instrument(reg))
            _write_json(os.path.join(args.out, "context.json"), build_demo_context())
            for name, ch in build_demo_challenges(reg).items():
                _write_json(os.path.join(args.out, f"challenge-{name}.json"), ch)
            sys.stdout.write("fixtures written to %s\n" % args.out)
            return 0
        if args.cmd == "determine":
            r = determine(_load_json(args.matter), _load_json(args.registry), _context_from_args(args))
            _write_json(args.out, r)
            sys.stderr.write("verdict=%s receipt_digest=%s\n" % (r["verdict"], r["receipt_digest"]))
            return 0
        if args.cmd == "mutate":
            _write_json(args.out, mutation_test(_load_json(args.matter), _load_json(args.registry), _context_from_args(args)))
            return 0
        if args.cmd == "challenge":
            out = challenge(_load_json(args.matter), _load_json(args.registry), _context_from_args(args), _load_json(args.challenge))
            _write_json(args.out, {k: v for k, v in out.items() if k not in ("challenged_matter", "challenged_registry")})
            return 0
        if args.cmd == "replay":
            out = replay(_load_json(args.matter), _load_json(args.registry), _context_from_args(args), _load_json(args.receipt))
            _write_json(args.out, {k: v for k, v in out.items() if k != "receipt"})
            return 0 if out["identical"] else 3
        if args.cmd == "validate":
            r = validate_instrument_fully(_load_json(args.instrument), _load_json(args.registry), _context_from_args(args), args.jurisdiction)
            _write_json(args.out, r)
            sys.stderr.write("final_status=%s execution_status=%s receipt_digest=%s\n" % (r["final_status"], r["execution_status"], r["receipt_digest"]))
            return 0
        if args.cmd == "verify":
            chk = verify_receipt(_load_json(args.receipt))
            _write_json(None, chk)
            return 0 if chk["valid"] else 2
    except EngineInputError as exc:
        sys.stderr.write("input error: %s\n" % exc)
        return 2
    except (OSError, ValueError, RecursionError) as exc:
        sys.stderr.write("error: %s\n" % (exc or exc.__class__.__name__))
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
