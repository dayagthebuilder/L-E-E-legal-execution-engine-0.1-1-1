# LEE — the Legal Execution Engine. Master README.

This document is the complete picture of LEE: what it is, the model it implements, every
data shape, every rule of the algorithm, every output field, every command, every key, every
check, the fixtures it ships with, the guarantees it makes, and how to put real law behind it.
Everything described here is in this folder and runs offline with Python 3.9 or newer and
nothing else.

```
INPUT      a request: proposition + facts + jurisdiction + time + candidate rules,
           against a registry of authority, under an explicit execution context
  |
ALGORITHM  1 ground  >  2 verify  >  3 decompose  >  4 decide  >  5 observe  >  6 receipt
  |
OUTPUT     a response: verdict  LEGAL | ILLEGAL | UNKNOWN
           + failure codes + a receipt that binds the verdict to verified law and verified facts
```

**The one principle.** A legal conclusion acquires evidentiary weight only when its decisive
premises are grounded in authentic, operative legal authority and independently established
facts. Prose has an authority weight of zero. Uncertainty is never silently converted into
permission or prohibition: it propagates to `UNKNOWN`, with the reason on the receipt.

---

## Contents

1. [Quick start](#1-quick-start)
2. [The model LEE implements](#2-the-model-lee-implements)
3. [Package layout and the role of every file](#3-package-layout-and-the-role-of-every-file)
4. [Vocabulary: every closed enumeration](#4-vocabulary-every-closed-enumeration)
5. [Data model: exact shapes](#5-data-model-exact-shapes)
6. [The determination algorithm, rule by rule](#6-the-determination-algorithm-rule-by-rule)
7. [The determination receipt, field by field](#7-the-determination-receipt-field-by-field)
8. [Legal drafting: instrument validation](#8-legal-drafting-instrument-validation)
9. [The assurance loop: challenge, repair, replay, mutation, memory](#9-the-assurance-loop-challenge-repair-replay-mutation-memory)
10. [The input/output algorithm (`lee_io.py`)](#10-the-inputoutput-algorithm-lee_iopy)
11. [The terminal UI (`lee_tui.py`)](#11-the-terminal-ui-lee_tuipy)
12. [The end-to-end runner (`run_end_to_end.py`)](#12-the-end-to-end-runner-run_end_to_endpy)
13. [The release gate (`lee_gate.py`)](#13-the-release-gate-lee_gatepy)
14. [The fixtures: two synthetic legal orders, one matter, one contract](#14-the-fixtures-two-synthetic-legal-orders-one-matter-one-contract)
15. [The demonstration register S1–S11 and its sealed outputs](#15-the-demonstration-register-s1s11-and-its-sealed-outputs)
16. [Guarantees: determinism, offline, hardening, tests](#16-guarantees-determinism-offline-hardening-tests)
17. [Putting real law behind LEE: the adapter guide](#17-putting-real-law-behind-lee-the-adapter-guide)
18. [Worked example: a matter from scratch](#18-worked-example-a-matter-from-scratch)
19. [Command reference](#19-command-reference)
20. [Troubleshooting and FAQ](#20-troubleshooting-and-faq)
21. [Scope, limits and non-claims](#21-scope-limits-and-non-claims)
22. [Version history](#22-version-history)

---

## 1. Quick start

```
python run.py e2e                  # the complete experience in one command, then the terminal UI
python run.py                      # the terminal UI          (Windows: run.bat   macOS/Linux: ./run.sh)
python run.py gate                 # the release gate: complete, intact, offline, deterministic, tested?
python run.py io examples/determination.json          # one request in, one response out
python run.py io - < request.json > response.json     # stdin -> stdout
python run.py selftest             # engine + algorithm tests
python run.py demo                 # the eleven-entry demonstration register
python run.py help
```

Run the gate first. `GATE READY: 13/13` means every check passed on this machine; the report is in
`GATE_REPORT.json`. The terminal UI shows the sealed-integrity status in its header at every start.

Requirements: Python 3.9+. Nothing to install. No network is used (it is blocked by the UI, the
runner and the gate). Node.js is optional (independent JavaScript verification of receipts).

---

## 2. The model LEE implements

LEE is a reference implementation of a 31-section analytical model of a *reality-grounded legal
execution engine*. The model's central distinction is that a legal claim is not legal reality:

```
legal reasoning   !=  legal authority
citation          !=  verified authority
contract wording  !=  enforceability
model confidence  !=  legality
law remembered    !=  law verified
law found         !=  law applicable
law applicable    !=  factual elements satisfied
```

A language model (or a person) is a **proposer**: it supplies candidate rules, elements and
exceptions. It is never a source of law. The transition is `MODEL RECALL -> CANDIDATE HYPOTHESIS`,
never `MODEL RECALL -> LAW`. A hypothesis becomes authority only when it is bound, by digest, to
legal material that exists outside the model: the **registry**. Facts likewise count only when
bound to evidence records authenticated by digest.

The determination is the terminal result of a traceable chain:

```
REAL-WORLD ACT -> LEGALLY RELEVANT FACTS -> JURISDICTION -> AUTHORITY -> OPERATIVE LEGAL RULE
-> LEGAL ELEMENTS -> EXCEPTIONS / DEFENSES / OVERRIDES -> OBSERVATION -> VERDICT -> RECEIPT
```

The three verdicts have exact meanings:

| verdict | meaning |
|---|---|
| `LEGAL` | the applicable authority and the established facts support the permissibility or validity of the tested act within the exact question asked |
| `ILLEGAL` | they support the conclusion that the act violates an operative requirement or prohibition |
| `UNKNOWN` | at least one load-bearing factual, jurisdictional, temporal, authoritative or interpretive link is unresolved |

Everything else in the model follows from treating law as **versioned** (what was operative for
*this* act, in *this* jurisdiction, at *this* time), treating facts as having **epistemic states**
(observed, supported, alleged, inferred, disputed, unknown), decomposing rules into **elements**
evaluated independently, examining **exceptions and overrides** before concluding, having an
**independent observer** re-derive the result, and preserving everything in a **receipt** whose
digest changes whenever any material input changes. A legal instrument is handled the same way:
generation is separate from validation, clause validity is separate from contract validity, and
text validity is separate from legal execution.

The 25 functional layers of the model map to this code as follows:

| # | layer | where |
|---|---|---|
| 1 | proposition intake | `validate_matter`, `normalize_matter` |
| 2 | factual normalization | `fact_receipt` (epistemic status × evidence digest) |
| 3 | jurisdiction determination | `registry["jurisdictions"]`; gating failure `JURISDICTION_UNKNOWN` |
| 4 | authority-graph construction | hierarchy + `parent_authority` chain (`verify_authority`) |
| 5 | authoritative-source acquisition | registry records (`official_source_location`, `retrieved_at`) |
| 6 | source authentication | `authority_text_digest(record) == rule.bound_content_digest` |
| 7 | temporal validation | `temporal_status` (effective dates, lifecycle) |
| 8 | rule extraction | `matter["rules"]`: hypotheses bound to sources |
| 9 | legal-element extraction | `rule["elements"]` with typed operators |
| 10 | fact-to-element mapping | `evaluate_element` (type-strict comparison) |
| 11 | exception and defense analysis | `rule["exceptions"]`, `exception_result_from_parts` |
| 12 | conflict-of-laws analysis | `foreign_elements` + `conflict_of_laws_resolution` |
| 13 | authority conflict resolution | `aggregate_verdict` (declared overrides, hierarchy, `SOURCE_CONFLICT`) |
| 14 | legal verdict computation | `aggregate_verdict` (three-valued, load-bearing analysis) |
| 15 | independent observation | `independent_observation` (receipt-only re-derivation) |
| 16 | receipt production | `determine` -> `LEGAL_DETERMINATION_RECEIPT` |
| 17 | adversarial legal challenge | `challenge`, `apply_operations` (17 challenge classes) |
| 18 | exact replay | `replay`, `repair_replay`, `instrument_repair_replay` |
| 19 | earned-memory storage | `ReceiptStore` (receipts only; verified on load) |
| 20 | legal drafting | the instrument model (clauses as legal operations) |
| 21 | clause-level validation | `validate_clause` (six test families) |
| 22 | whole-document validation | `whole_instrument_checks`, `governing_law_analysis` |
| 23 | formal execution validation | `execution_analysis` |
| 24 | jurisdiction adapters | per-jurisdiction hierarchy, root, residual liberty, contract law |
| 25 | self-falsification | `mutation_test`, `verify_receipt`, self-tests, the gate |

---

## 3. Package layout and the role of every file

```
run.py  run.sh  run.bat        launchers (UI by default; e2e, io, gate, selftest, demo, engine, help)
run_end_to_end.py              the complete experience in one command, 15 checked stages, then the UI
legal_execution_engine.py      THE ENGINE: model, validation, verification, decision, receipts,
                               drafting, challenge, replay, mutation, memory, fixtures, 27 self-tests, CLI
lee_io.py                      the input/output algorithm: request document -> response document
lee_tui.py                     the terminal UI
lee_gate.py                    the release gate: check / seal / manifest
fixtures/                      registry.json, matter.json, instrument.json, context.json, challenge-*.json
examples/                      eight example requests for lee_io (they reference fixtures/)
golden/GOLDEN.json             sealed digests: demo trace, demo receipts, fixture receipts, example responses
golden/demo_trace.json         the full demonstration register (every receipt, report and outcome)
tools/verify_receipt.js        independent receipt verifier in JavaScript (Node.js, no dependencies)
receipts/                      earned memory of the UI (user data; only README.txt is sealed)
work/                          wizard inputs, responses, exports, reports (user data; only README.txt is sealed)
MANIFEST.json                  SHA-256 of every sealed file, versions, required-file list, manifest digest
GATE_REPORT.json               written by the gate (not sealed)
VERSION  CHANGELOG.md          package version and history
```

The engine file is self-contained: `python legal_execution_engine.py selftest` works on its own
anywhere. The other modules import it from the same directory.

---

## 4. Vocabulary: every closed enumeration

These are the only values the engine emits or accepts; receipts use them literally.

| set | values |
|---|---|
| verdicts | `LEGAL` `ILLEGAL` `UNKNOWN` |
| element results | `SATISFIED` `NOT_SATISFIED` `UNKNOWN` |
| rule types | `PERMISSIVE` `PROHIBITORY` |
| rule results | `PROHIBITED` `PERMITTED` `PERMITTED_BY_EXCEPTION` `INAPPLICABLE` `NOT_OPERATIVE` `UNKNOWN` |
| exception results | `SATISFIED` `NOT_SATISFIED` `UNKNOWN` `NOT_AVAILABLE` |
| fact epistemic statuses | `OBSERVED` `SUPPORTED` `ALLEGED` `INFERRED` `DISPUTED` `UNKNOWN` (only the first two can establish a fact) |
| fact receipt statuses | `VERIFIED` `UNVERIFIED` `UNESTABLISHED` `NOT_FOUND` |
| authority statuses | `VERIFIED` `NOT_FOUND` `UNBOUND` `DIGEST_MISMATCH` `JURISDICTION_MISMATCH` `TEMPORAL_UNKNOWN` `NOT_OPERATIVE` `CHAIN_BROKEN` |
| authority lifecycle | `IN_FORCE` `REPEALED` `SUSPENDED` `INVALIDATED` `SUPERSEDED` |
| provenance classes | `OFFICIAL` `FIXTURE` `MIXED` |
| element operators | `EQ` `NE` `IN` `NOT_IN` `GT` `GTE` `LT` `LTE` `IS_TRUE` `IS_FALSE` `PRESENT` |
| failure codes | `AUTHORITY_UNVERIFIED` `JURISDICTION_UNKNOWN` `TEMPORAL_STATUS_UNKNOWN` `FACT_UNKNOWN` `SOURCE_CONFLICT` `PRECEDENT_CONFLICT` `CONFLICT_OF_LAWS_UNRESOLVED` `MANDATORY_EXCEPTION_UNRESOLVED` `EXECUTION_REQUIREMENT_UNKNOWN` `OVERRIDE_UNRESOLVED` `NO_OPERATIVE_BASIS` `OBSERVER_DISAGREEMENT` |
| gating failures | `JURISDICTION_UNKNOWN` `CONFLICT_OF_LAWS_UNRESOLVED` (decided before any rule is evaluated) |
| challenge classes | `wrong_jurisdiction` `wrong_authority` `fabricated_authority` `superseded_law` `repealed_law` `wrong_effective_date` `incorrect_authority_hierarchy` `unhandled_precedent` `missing_exception` `missing_statutory_element` `wrong_factual_premise` `mandatory_law_conflict` `formal_defect` `constitutional_conflict` `conflict_of_laws_error` `invalid_waiver` `execution_defect` |
| document statuses | `LEGALLY_VALIDATED` `LEGAL_CONFLICT_FOUND` `UNKNOWN` |
| clause results | `VALIDATED` `INVALID` `UNKNOWN` |
| clause test results | `PASS` `FAIL` `UNKNOWN` |
| execution statuses | `LEGALLY_EXECUTED` `NOT_EXECUTED` `UNKNOWN` |
| party capacities | `NATURAL_PERSON` `CORPORATION` `OTHER_ENTITY` |
| receipt types | `LEGAL_DETERMINATION_RECEIPT` `INSTRUMENT_VALIDATION_RECEIPT` |
| request kinds (lee_io) | `DETERMINATION` `INSTRUMENT_VALIDATION` `CHALLENGE` `REPLAY` `MUTATION_TEST` |
| response statuses (lee_io) | `OK` `INPUT_ERROR` |
| gate statuses | `READY` `READY_QUICK` `NOT_READY` |
| runner statuses | `COMPLETE` `INCOMPLETE` |

Meaning of each failure code:

| code | the link that could not be completed |
|---|---|
| `AUTHORITY_UNVERIFIED` | record missing, rule unbound, text digest mismatch, wrong jurisdiction, or enabling chain broken |
| `TEMPORAL_STATUS_UNKNOWN` | commencement or cessation date not recorded for an authority relied on |
| `FACT_UNKNOWN` | an element depends on a fact that is alleged, inferred, disputed, unverified, type-mismatched or absent |
| `MANDATORY_EXCEPTION_UNRESOLVED` | a prohibition applies on its elements, but an exception cannot be resolved |
| `OVERRIDE_UNRESOLVED` | a rule that could override or conflict with a standing prohibition is itself unresolved |
| `SOURCE_CONFLICT` | two operative authorities of equal or higher rank point different ways and no relation between them is declared |
| `JURISDICTION_UNKNOWN` | the matter's jurisdiction has no authority graph in the registry |
| `CONFLICT_OF_LAWS_UNRESOLVED` | foreign elements present without an authority-backed resolution naming this jurisdiction |
| `NO_OPERATIVE_BASIS` | nothing prohibits, but no verified permission and no verified residual-liberty authority supports `LEGAL` |
| `OBSERVER_DISAGREEMENT` | the independent re-derivation from the receipt does not match the engine's verdict |
| `PRECEDENT_CONFLICT`, `EXECUTION_REQUIREMENT_UNKNOWN` | reserved in the vocabulary; the second is reported in instrument receipts' `unresolved_issues` |

---

## 5. Data model: exact shapes

All inputs are JSON. Structural problems raise `EngineInputError` with a path-qualified message
(`matter.facts[2].value: ...`); semantic gaps (a missing fact, an unknown authority, an unknown
jurisdiction) never raise — they fail closed into `UNKNOWN` with a failure code.

### 5.1 Common rules

* **Identifiers** match `^[A-Za-z0-9][A-Za-z0-9._:\-]{0,127}$`.
* **Times** are ISO-8601: `YYYY-MM-DD` (midnight UTC) or a date-time with `Z` or an offset; naive
  date-times are read as UTC.
* **Values** (facts, element expectations) are `bool`, `int` (within ±2^53−1), `string`, or a list of
  those (≤ 1,000 items). **No floats, ever**; `null` is not a fact value. `true` is never equal to `1`.
* **Digests** are `sha256:` + 64 lowercase hex characters, computed over canonical JSON: sorted keys,
  compact separators, ASCII-only (`ensure_ascii`), no NaN.
* **Limits**: 10,000 facts, 1,000 rules, 256 elements per rule, 64 exceptions per rule, 2,000 clauses,
  200,000 authorities, 1,000,000 characters per text, chain depth 32, nesting depth 64.

### 5.2 Registry — the stand-in for external legal reality

```json
{
  "registry_id": "FIXTURE-REGISTRY-2026-03",
  "provenance_class": "FIXTURE",            // OFFICIAL | FIXTURE | MIXED
  "notice": "optional text, echoed by the UI",
  "jurisdictions": {
    "ZZ-DEMO": {
      "name": "Demo Republic (synthetic; constitutional supremacy)",
      "hierarchy": ["CONSTITUTIONAL_ORDER", "PRIMARY_LEGISLATION", "DELEGATED_LEGISLATION",
                    "BINDING_JUDICIAL_AUTHORITY", "ADMINISTRATIVE_AUTHORITY", "LOCAL_LAW", "PRIVATE_INSTRUMENT"],
      "root_authority": "ZZ-CONST-2000",            // every chain must terminate here
      "residual_liberty_authority": "ZZ-CONST-2000-art7",   // or null: "what is not prohibited is permitted"
      "precedence_policy": "HIERARCHY",             // the only policy in this version
      "contract_law": { ... see 8.1 ... }           // optional; needed for instrument validation
    }
  },
  "authorities": {
    "ZZ-DPA-2021-s44": {
      "authority_id": "ZZ-DPA-2021-s44",            // must equal the key
      "authority_type": "STATUTE",                  // free text: CONSTITUTION, STATUTE, REGULATION, JUDICIAL_DECISION, ...
      "jurisdiction": "ZZ-DEMO",
      "level": "PRIMARY_LEGISLATION",               // must be in the jurisdiction's hierarchy
      "citation": "Data Protection Act 2021 (synthetic)",
      "section": "s.44",                            // or null
      "content": "the operative wording",
      "holding": null,                              // for judicial decisions
      "official_source_location": "fixture://ZZ-DEMO/ZZ-DPA-2021-s44",
      "retrieved_at": "2026-03-01T00:00:00Z",
      "effective_from": "2021-07-01",               // null => TEMPORAL_UNKNOWN
      "effective_until": null,                      // must be after effective_from when both are set
      "lifecycle_status": "IN_FORCE",               // IN_FORCE | REPEALED | SUSPENDED | INVALIDATED | SUPERSEDED
      "parent_authority": "ZZ-CONST-2000-art40"     // the enabling authority; null only for the root
    }
  },
  "evidence": {
    "EV-TRANSFER-LOG": {
      "evidence_id": "EV-TRANSFER-LOG",             // must equal the key
      "description": "Export log from the controller's data platform",
      "source_location": "fixture://acme/platform/export-log/2026-02-14",
      "content": "the record's content",
      "recorded_at": "2026-02-20T00:00:00Z"
    }
  }
}
```

**Text identity vs. live metadata.** A rule binds to the *text identity* of an authority — the digest
of `{authority_type, jurisdiction, citation, section, content, holding}`
(`authority_text_digest`). Effective dates and lifecycle are *not* bound: they are read live and
evaluated temporally, so a repeal is a temporal event (`NOT_OPERATIVE`), not a digest mismatch. A
mutation of wording, citation, section, jurisdiction, case name or holding changes the digest and
invalidates every rule bound to the record (`DIGEST_MISMATCH`).

**Evidence identity** is the digest of `{evidence_id, source_location, content}` (`evidence_digest`).

### 5.3 Matter — the proposition and its hypotheses

```json
{
  "matter_id": "M-2026-0042",
  "proposition": {"actor": "...", "act": "what happened", "question": "the exact legal question", "...": "any canonical value"},
  "jurisdiction": "ZZ-DEMO",
  "legally_relevant_time": "2026-02-14",          // the time of the act, not of the question
  "foreign_elements": [],                          // non-empty => a conflict-of-laws resolution is required
  "conflict_of_laws_resolution": null,             // or {"applicable_jurisdiction": "ZZ-DEMO", "authority_id": "...",
                                                   //     "bound_content_digest": "sha256:...", "basis": "text"}
  "facts": [
    {"fact_id": "F-ACTOR-ROLE", "description": "...", "value": "controller",
     "epistemic_status": "OBSERVED", "evidence_id": "EV-REGISTER-EXTRACT",
     "evidence_digest": "sha256:...",               // evidence_digest(registry.evidence[evidence_id]) at observation time
     "observed_at": "2026-02-20"}
  ],
  "rules": [
    {"rule_id": "R-S44-PROHIBITION", "rule_type": "PROHIBITORY", "authority_id": "ZZ-DPA-2021-s44",
     "bound_content_digest": "sha256:...",          // authority_text_digest of the record the rule was read from; null => UNBOUND
     "description": "...",
     "elements": [
       {"element_id": "E1", "description": "...", "fact_id": "F-ACTOR-ROLE", "operator": "EQ", "value": "controller"},
       {"element_id": "E2", "description": "...", "fact_id": "F-TRANSFER-OCCURRED", "operator": "IS_TRUE"}
     ],
     "exceptions": [
       {"exception_id": "X-SAFEGUARD", "authority_id": "ZZ-TR-2022-reg9", "bound_content_digest": "sha256:...",
        "description": "...", "elements": [ ... same shape ... ]}
     ],
     "overrides": [],                              // rule_ids this rule overrides (declared, authority-backed relation)
     "subject_to": []                              // rule_ids this rule yields to
    }
  ]
}
```

Element rules: `IS_TRUE`, `IS_FALSE` and `PRESENT` take no `value`; every other operator requires one;
`IN`/`NOT_IN` require a list; `GT`/`GTE`/`LT`/`LTE` require an integer. Facts, rules, elements and
exceptions must have unique ids within their scope. A fact must carry a value — an unresolved fact
is expressed by its epistemic status, not by a missing value.

### 5.4 Context — the explicit execution context

```json
{"observer_identity": "independent-observer/receipt-only-v1", "committed_at": "2026-03-01T12:00:00Z", "operator": "demo"}
```

`committed_at` is a required, explicit input. The engine never reads the system clock inside a
determination; the gate proves it by blocking the clock. Two determinations with different
`committed_at` have different receipt digests by design (the execution context is part of the receipt).

### 5.5 Instrument — a legal document as structured operations

```json
{
  "instrument_id": "NDA-2026-0117", "instrument_type": "NDA", "version": "1",
  "governing_jurisdiction": "ZZ-DEMO", "relevant_jurisdictions": ["ZZ-DEMO"], "validation_time": "2026-03-01",
  "parties": [
    {"party_id": "P1", "name": "Acme Analytics Ltd", "role": "company", "capacity": "CORPORATION", "habitual_jurisdiction": "ZZ-DEMO",
     "signatory": {"name": "Chief Operating Officer", "authority_evidence_id": null, "authority_evidence_digest": null}},
    {"party_id": "P2", "name": "Employee (data engineer)", "role": "employee", "capacity": "NATURAL_PERSON", "habitual_jurisdiction": "ZZ-DEMO"}
  ],
  "definitions": {"Confidential Information": "..."},
  "clauses": [
    {"clause_id": "C2", "purpose": "post-employment non-compete", "text": "...",
     "effect": {"type": "NON_COMPETE", "obligor": "P2", "duration_months": 120,
                "legitimate_interest": "...", "geographic_scope": "..."},    // effect parameters are free-form, by type
     "uses_terms": ["Confidential Information"], "defines": [{"term": "...", "text": "..."}], "precedence": false}
  ],
  "execution": {
    "signatures": [{"party_id": "P1", "signed": true, "evidence_id": "EV-NDA-SIG-P1", "evidence_digest": "sha256:..."}],
    "witnessed": false, "notarized": false, "registered": false, "delivered": true,
    "effective_date": "2026-03-01",
    "conditions_precedent": [{"description": "...", "satisfied": true}]
  }
}
```

Effect types used by the fixtures and understood by the mandatory-rule evaluators:
`CONFIDENTIALITY_OBLIGATION`, `NON_COMPETE` (`obligor`, `duration_months`, `legitimate_interest`,
`geographic_scope`), `WAIVER` (`waiving_party`, `waived_right`, `express`), `GOVERNING_LAW`
(`jurisdiction`, `carve_out_mandatory_protections`), `TERMINATION` (`obligor`, `beneficiary`,
`notice_days`), `LIMITATION_OF_LIABILITY` (`excluded_categories`), `PENALTY`, `RETURN_OF_PROPERTY`,
`REMEDY`. Any other type is accepted; it is tested against whatever rules name it. Duration-like
fields (`duration_months`, `notice_days`, `deadline_days`) must be integers.

### 5.6 Challenge — a declarative attack

```json
{"challenge_id": "CH-REV-01", "challenge_class": "repealed_law",
 "assertion": "Regulation 9 was revoked with effect from 2026-01-01",
 "operations": [{"op": "set_authority", "authority_id": "ZZ-TR-2022-reg9",
                 "fields": {"effective_until": "2026-01-01", "lifecycle_status": "REPEALED"}}]}
```

Operations are applied to deep copies of the matter and registry; the originals are never touched.

| op | fields | effect |
|---|---|---|
| `set_matter` | `fields` | update top-level matter fields (e.g. `jurisdiction`, `legally_relevant_time`) |
| `set_fact` / `add_fact` / `remove_fact` | `fact_id`, `fields` / `fact` / `fact_id` | edit, add or remove a fact |
| `set_authority` / `add_authority` / `remove_authority` | `authority_id`, `fields` / `authority` / `authority_id` | edit, add or delete a registry record |
| `add_rule` / `remove_rule` / `set_rule` | `rule` / `rule_id` / `rule_id`, `fields` | hypotheses |
| `rebind_rule` | `rule_id`, `authority_id`, `bound_content_digest?` | point a rule at another authority (unbound unless a digest is given) |
| `add_element` / `set_element` | `rule_id`, `element` / `element_id`, `fields`, optional `exception_id` | elements of a rule or of one of its exceptions |
| `add_exception` / `remove_exception` | `rule_id`, `exception` / `exception_id` | exceptions |
| `set_evidence` / `add_evidence` | `evidence_id`, `fields` / `evidence` | evidence records |
| `set_jurisdiction` | `jurisdiction`, `fields` | edit a jurisdiction entry |

Instrument operations (`apply_instrument_operations`): `set_clause`, `set_effect`, `add_clause`,
`remove_clause`, `set_definition`, `remove_definition`, `set_execution`, `set_signature`,
`set_party`, `set_instrument`.

---

## 6. The determination algorithm, rule by rule

`determine(matter, registry, context) -> receipt` is a pure function. Inputs are deep-copied,
validated and never mutated. The matter is **normalized** first: facts, rules, elements,
exceptions, `overrides`, `subject_to` and `foreign_elements` are sorted by id, so the order in which
they were supplied changes nothing (the receipt digest is presentation-independent).

### Stage 1 — ground

1. **Jurisdiction.** If `matter.jurisdiction` has no entry in `registry.jurisdictions`: gating
   failure `JURISDICTION_UNKNOWN`. The hierarchy used for precedence is that jurisdiction's.
2. **Conflict of laws.** If `foreign_elements` is non-empty: a `conflict_of_laws_resolution` is
   required, its authority must verify (bound by digest, see stage 2), and its
   `applicable_jurisdiction` must equal the matter's jurisdiction; otherwise gating failure
   `CONFLICT_OF_LAWS_UNRESOLVED`. A gating failure makes the verdict `UNKNOWN` whatever the rules say.
3. **Facts.** Every fact gets a **fact receipt** with a status:

| condition | `status` | `evidence_status` |
|---|---|---|
| epistemic status not `OBSERVED`/`SUPPORTED` | `UNESTABLISHED` | `NOT_EVALUATED` |
| no `evidence_id` or no `evidence_digest` | `UNVERIFIED` | `MISSING` |
| evidence id not in the registry | `NOT_FOUND` | `NOT_FOUND` |
| `evidence_digest(registry.evidence[id]) != fact.evidence_digest` | `UNVERIFIED` | `DIGEST_MISMATCH` |
| otherwise | `VERIFIED` | `VERIFIED` |

Only a `VERIFIED` fact can satisfy or defeat an element.

### Stage 2 — verify (every authority a rule, exception, resolution or residual basis relies on)

`verify_authority(registry, authority_id, bound_digest, jurisdiction, t)` applies these checks in
order and stops at the first failure:

1. no record → `NOT_FOUND` ("law remembered is not law verified")
2. `record.jurisdiction != matter.jurisdiction` → `JURISDICTION_MISMATCH`
3. rule has no `bound_content_digest` → `UNBOUND`
4. `authority_text_digest(record) != bound_content_digest` → `DIGEST_MISMATCH` (stale extraction or tampered text)
5. the record itself at time `t`: `TEMPORAL_UNKNOWN` or `NOT_OPERATIVE` (see the table)
6. the **chain of delegated authority** is walked from the record through `parent_authority` to the
   jurisdiction's `root_authority`: a cycle, a depth over 32, a missing link, a link in another
   jurisdiction, an enabling link that is not operative at `t`, or a chain that terminates somewhere
   other than the root → `CHAIN_BROKEN`; an enabling link with unknown temporal status → `TEMPORAL_UNKNOWN`
7. otherwise `VERIFIED`

Temporal status of a record at time `t`:

| condition | status |
|---|---|
| `effective_from` is null | `TEMPORAL_UNKNOWN` |
| `t < effective_from` | `NOT_OPERATIVE` (not yet in force) |
| `effective_until` set and `t >= effective_until` | `NOT_OPERATIVE` (ceased) |
| `effective_until` set and `t < effective_until` | `OPERATIVE` |
| `effective_until` null and lifecycle is `REPEALED`/`SUSPENDED`/`INVALIDATED`/`SUPERSEDED` | `TEMPORAL_UNKNOWN` (cessation date not recorded) |
| otherwise | `OPERATIVE` |

The residual-liberty authority and conflict-of-laws authority are verified without binding
(`require_binding=False`, so `UNBOUND`/`DIGEST_MISMATCH` cannot occur for them); everything else
must be bound.

### Stage 3 — decompose

**Element evaluation** (`evaluate_element`): fact not in the matter → `UNKNOWN`; fact receipt not
`VERIFIED` → `UNKNOWN`; comparison not well-typed → `UNKNOWN`; otherwise `SATISFIED` /
`NOT_SATISFIED`. Comparisons are type-strict:

| operator | well-typed when | satisfied when |
|---|---|---|
| `EQ` / `NE` | actual and expected are the same kind (bool, int, string or list) | equal / not equal |
| `IN` / `NOT_IN` | expected is a list, actual is a scalar | a same-typed equal member exists / does not |
| `GT` `GTE` `LT` `LTE` | both are integers (bools excluded) | the comparison holds |
| `IS_TRUE` / `IS_FALSE` | actual is a bool | actual is true / false |
| `PRESENT` | always | always (the fact is verified) |

**Conjunction** is strong Kleene: any `NOT_SATISFIED` → `NOT_SATISFIED`; else any `UNKNOWN` →
`UNKNOWN`; else `SATISFIED` (an empty element list is vacuously `SATISFIED`).

**Exception result** (`exception_result_from_parts`): authority unverified (`NOT_FOUND`, `UNBOUND`,
`DIGEST_MISMATCH`, `JURISDICTION_MISMATCH`, `CHAIN_BROKEN`) → `UNKNOWN` with `AUTHORITY_UNVERIFIED`;
`TEMPORAL_UNKNOWN` → `UNKNOWN` with `TEMPORAL_STATUS_UNKNOWN`; `NOT_OPERATIVE` → `NOT_AVAILABLE`;
otherwise the conjunction of its elements (`UNKNOWN` carries `FACT_UNKNOWN`).

**Rule result** (`rule_result_from_parts`):

| authority status | elements | exceptions | result | failure codes |
|---|---|---|---|---|
| unverified (any of the five) | — | — | `UNKNOWN` | `AUTHORITY_UNVERIFIED` |
| `TEMPORAL_UNKNOWN` | — | — | `UNKNOWN` | `TEMPORAL_STATUS_UNKNOWN` |
| `NOT_OPERATIVE` | — | — | `NOT_OPERATIVE` | — (the rule is out of play) |
| `VERIFIED` | `NOT_SATISFIED` | — | `INAPPLICABLE` | — |
| `VERIFIED` | `UNKNOWN` | — | `UNKNOWN` | `FACT_UNKNOWN` |
| `VERIFIED` | `SATISFIED` | any `SATISFIED` | `PERMITTED_BY_EXCEPTION` (prohibitory) / `INAPPLICABLE` (permissive) | — |
| `VERIFIED` | `SATISFIED` | none satisfied, any `UNKNOWN` | `UNKNOWN` | `MANDATORY_EXCEPTION_UNRESOLVED` + the exception's own codes |
| `VERIFIED` | `SATISFIED` | none satisfied or unknown (`NOT_SATISFIED`/`NOT_AVAILABLE`) | `PROHIBITED` (prohibitory) / `PERMITTED` (permissive) | — |

For a permissive rule, "exceptions" are the conditions that disapply the permission (a revoked
licence, say).

### Stage 4 — decide (`aggregate_verdict`)

Levels come from the jurisdiction's hierarchy (index 0 is the highest authority; an authority with
no record ranks below every level). Rules with result `INAPPLICABLE` or `NOT_OPERATIVE` are out of
play. Then:

1. **Dispositions of every `PROHIBITED` rule `p`.** For every other active rule `q` that is a
   *pure* `PERMISSIVE` rule with result `PERMITTED` or `UNKNOWN`:
   * `declared` = `p.rule_id ∈ q.overrides` or `q.rule_id ∈ p.subject_to`
   * `yields` = `p.rule_id ∈ q.subject_to`
   * if `declared`: `q` `PERMITTED` → `p` is **overridden by** `q`; `q` `UNKNOWN` → `p` is **unresolved by** `q`
   * else if `yields`: nothing (the permission defers to the prohibition)
   * else if `level(q) <= level(p)` (same or higher authority, relation undeclared): `q` `PERMITTED` → `p`
     **conflicts with** `q`; `q` `UNKNOWN` → `p` is **unresolved by** `q`
   * else (a lower permission): nothing — a lower rule cannot authorize what a higher rule prohibits.

   Disposition: `OVERRIDDEN` if overridden by anything; else `UNRESOLVED` if unresolved by anything;
   else `CONFLICT` if conflicting; else `STANDING`.
2. **Gating failure** present → `UNKNOWN` (`basis.kind = GATING_FAILURE`).
3. **Any `STANDING` prohibition** → `ILLEGAL` (`STANDING_PROHIBITION`, with the rule ids). Every other
   unknown rule is recorded in `non_load_bearing_unknown_rules`: its resolution could not change this verdict.
4. **Any `UNRESOLVED`/`CONFLICT` disposition, or any `UNKNOWN` prohibitory rule** → `UNKNOWN`
   (`UNRESOLVED_RULES`) with `OVERRIDE_UNRESOLVED` / `SOURCE_CONFLICT` and the codes of every unknown
   rule that is prohibitory or involved in a disposition; unknown permissive rules not involved are non-load-bearing.
5. **Any `PERMITTED` rule** → `LEGAL` (`PERMISSIVE_RULE`); unknown permissive rules are non-load-bearing.
6. **A `PERMITTED_BY_EXCEPTION` rule and a `VERIFIED` residual-liberty authority** → `LEGAL`
   (`EXCEPTION_PLUS_RESIDUAL_LIBERTY`).
7. **A `VERIFIED` residual-liberty authority** → `LEGAL` (`RESIDUAL_LIBERTY`).
8. **Any unknown permissive rule** (it might be the only basis) → `UNKNOWN` with its codes.
9. Otherwise → `UNKNOWN` with `NO_OPERATIVE_BASIS`.

Consequences worth knowing: a fabricated or unverifiable *permission* can never turn `ILLEGAL` into
`LEGAL` (it can at most leave the determination incomplete when it claims an override), and it
cannot make a grounded `LEGAL` uncertain when it is not load-bearing; an unverifiable *prohibition*
always makes a would-be `LEGAL` uncertain; "nothing prohibits it" becomes `LEGAL` only on a verified
residual-liberty authority, never by default.

### Stage 5 — observe

`independent_observation(draft)` takes the draft receipt through a JSON round trip (severing any
object identity with engine state) and re-derives every rule result and the verdict from the
recorded parts only: authority statuses, element results, exception results, levels, `overrides`,
`subject_to`, the hierarchy, the residual-basis status and the gating failures. If any rule result
or the verdict differs, the verdict is forced to `UNKNOWN` and `OBSERVER_DISAGREEMENT` is added.
The observation is stored on the receipt. (The JavaScript verifier is a second, independent
implementation of the same re-derivation.)

### Stage 6 — receipt

Invariants enforced before sealing: `UNKNOWN` ⇔ failure codes present; a `LEGAL` verdict can never
coexist with a failure code (defensively forced to `UNKNOWN` if it ever did). Then
`receipt_digest = digest(receipt without receipt_digest)`.

---

## 7. The determination receipt, field by field

`LEGAL_DETERMINATION_RECEIPT` (see `golden/demo_trace.json` for complete instances):

| field | content |
|---|---|
| `receipt_type`, `engine_version`, `model_version` | `LEGAL_DETERMINATION_RECEIPT`, `1.0.0`, `analytical-model/31-sections` |
| `determination_class`, `official_act` | `ENGINE_LEGAL_DETERMINATION`, `false` — an engine determination is never an official act |
| `matter_id`, `matter_digest` | the matter and the digest of its normalized form |
| `proposition`, `proposition_digest` | the proposition as given, and its digest (the key used for recall) |
| `jurisdiction`, `legally_relevant_time` | as given |
| `registry_id`, `registry_provenance_class` | which legal reality answered, and whether it is `OFFICIAL` or a `FIXTURE` |
| `conflict_of_laws` | null or `{applicable_jurisdiction, authority_id, authority_status, basis}` |
| `fact_receipts[]` | per fact: `fact_id, description, value, epistemic_status, source, source_digest, observed_at, evidence_status, status, detail` |
| `legal_authorities[]` | per authority touched (rules, exceptions, chain links, residual basis, resolution): `authority_id, authority_status, verification_detail, chain[{authority_id, level, temporal}], authority_type, citation, section, level, jurisdiction, official_source_location, retrieved_at, content_digest, effective_from, effective_until, lifecycle_status, parent_authority, provenance_class` |
| `authority_chain_digest` | digest of `[{authority_id, content_digest, authority_status, effective_from, effective_until}]` sorted by id |
| `rules[]` | per rule: `rule_id, rule_type, description, authority_id, bound_content_digest, authority_status, authority_detail, level, elements[{element_id, description, fact_id, operator, expected, result, detail}], exceptions[{exception_id, description, authority_id, authority_status, bound_content_digest, elements[], result, detail, failure_codes}], overrides, subject_to, result, failure_codes` |
| `legal_elements[]` | the flattened element matrix: `element` (`rule/element` or `rule/exception/element`), `rule_id, exception_id, description, authority_receipts, fact_receipts, result` |
| `resolution` | `hierarchy, gating_failures, residual_basis{authority_id, status}, basis{kind, rule_ids, authority}, dispositions[{rule_id, disposition, overridden_by, unresolved_by, conflicts_with}], precedence_policy, non_load_bearing_unknown_rules, notes` |
| `failure_codes` | sorted, deduplicated |
| `observer_identity`, `observation` | the observer's name; `{observer_identity, method, recomputed_verdict, recorded_verdict, recomputed_rule_results, agrees}` |
| `execution_context`, `execution_context_digest` | `{engine_version, model_version, observer_identity, committed_at, operator, registry_id, registry_provenance_class}` and its digest |
| `commit_point` | digest of `{matter_digest, authority_chain_digest, execution_context_digest}` |
| `verdict` | `LEGAL`, `ILLEGAL` or `UNKNOWN` |
| `receipt_digest` | digest of everything above |

`verify_receipt(receipt)` re-checks the digest, re-runs the observer, and checks the invariants
without re-running the engine. It is what the store, the replay and the `verify` command use.

---

## 8. Legal drafting: instrument validation

`validate_instrument_fully(instrument, registry, context, jurisdiction=None)` returns an
`INSTRUMENT_VALIDATION_RECEIPT`. The optional `jurisdiction` validates the same instrument under
another jurisdiction adapter (the fixture's cross-jurisdiction demonstration).

### 8.1 The jurisdiction's `contract_law` block

```json
"contract_law": {
  "freedom_of_contract_authority": "ZZ-CA-2010-s3",     // the legal basis for private ordering
  "effect_basis": {"SOME_EFFECT": "authority-id"},        // optional per-effect basis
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
     "constraint": {"type": "PROTECTED_PARTY_HABITUAL_LAW", "protected_roles": ["employee", "consumer"]}}
  ],
  "public_policy_prohibited_effects": {"PENALTY": "ZZ-CA-2010-s41"},
  "formalities": {"NDA": {"authority_id": "ZZ-CA-2010-s9", "writing_required": true, "signature_required": true,
                          "witness_required": false, "notarization_required": false, "registration_required": false}},
  "enforceability_conditions": {"NON_COMPETE": {"authority_id": "ZZ-EMP-2019-s12", "required_fields": ["legitimate_interest", "geographic_scope"]}}
}
```

Constraint evaluators (`_evaluate_constraint`) — each returns `PASS`, `FAIL` or `UNKNOWN`:

| type | applies when | FAIL | UNKNOWN |
|---|---|---|---|
| `MAX_DURATION_MONTHS` | the clause's `obligor` has `when_party_role` (or no role filter) | `duration_months > value` | no obligor / obligor not a party / no duration |
| `MIN_NOTICE_DAYS` | the party *receiving* notice (`beneficiary` if stated, else any party other than the obligor) has the protected role | `notice_days < value` | beneficiary or obligor not a party / no notice period |
| `NON_WAIVABLE_RIGHTS` | the `waiving_party` has the protected role | `waived_right ∈ value` | waiving party unknown / right not identified |
| `PROTECTED_PARTY_HABITUAL_LAW` | a party has a protected role | that party's `habitual_jurisdiction` differs from the chosen law and the clause does not set `carve_out_mandatory_protections: true` | habitual jurisdiction not recorded / no jurisdiction chosen |
| `NON_EXCLUDABLE_LIABILITY` | always | `excluded_categories ∩ value ≠ ∅` | categories not enumerated |
| anything else | — | — | `UNKNOWN` (no evaluator in this version) |

### 8.2 Clause-level validation (six test families)

| test | PASS | FAIL | UNKNOWN |
|---|---|---|---|
| `legal_basis` | the effect's basis authority (per-effect, else freedom of contract) is `VERIFIED` | basis `NOT_OPERATIVE` | no basis recorded / basis otherwise unverified / jurisdiction unknown |
| `mandatory_law_conflict` | no mandatory rule targets the effect, or every applicable rule passes (a `NOT_OPERATIVE` rule passes) | a constraint fails | rule authority unverified, or the constraint cannot be evaluated |
| `formal_requirements` | formalities verified and satisfied | writing required but no operative text; a `WAIVER` without `express: true` | no formalities recorded for the instrument type / authority unverified |
| `public_policy` | effect not in the prohibited map (or the prohibition is not operative) | effect prohibited by a verified authority | authority unverified |
| `enforceability_conditions` | no conditions, or all `required_fields` stated | an undefined term is used (`uses_terms` not in definitions) | some required fields not stated / authority unverified |
| `temporal_validity` | every authority relied on is operative | any is `NOT_OPERATIVE` | any is temporally unverifiable |

Clause result: any `FAIL` → `INVALID`; else any `UNKNOWN` → `UNKNOWN`; else `VALIDATED`. The
receipt keeps both the worst result per family (`tests`, the Section-15 matrix) and every
individual test (`test_details`).

### 8.3 Whole-instrument checks

Evaluated: `CONFLICTING_DEFINITIONS` (a clause defines a term differently from the definitions),
`AMBIGUITY` (a used term is undefined), `CONTRADICTION` / `INCONSISTENT_TERMINATION` /
`INCONSISTENT_REMEDIES` / `JURISDICTION_CONFLICT` (clauses with the same effect type and obligor but
different parameters; two governing-law clauses), `IMPOSSIBLE_OBLIGATION` (a duration, notice or
deadline ≤ 0), `JURISDICTION_CONFLICT` (a governing-law clause that names a jurisdiction other
than the instrument's), `INTERNAL_PRECEDENCE_CONFLICT` (more than one clause claims precedence).
Not evaluated and declared as such: `UNINTENDED_RISK_ALLOCATION`.

**Governing law** (`governing_law_analysis`): the choice is `PASS` when a governing-law clause
exists and the jurisdiction's `choice_of_law_authority` verifies; otherwise
`CONFLICT_OF_LAWS_UNRESOLVED` is added to the unresolved list. Every other `relevant_jurisdictions`
entry that is in the registry has its own mandatory rules applied to every clause (**overriding
mandatory rules**); one not in the registry is unresolved.

**Execution** (`execution_analysis`): formalities of the instrument type (signature per party with
authenticated evidence; witness, notarization, registration flags), corporate authority for every
`CORPORATION` party (signatory evidence authenticated by digest), conditions precedent, and an
effective date. Any `FAIL` → `NOT_EXECUTED`; else any `UNKNOWN` → `UNKNOWN`; else `LEGALLY_EXECUTED`.

**Final status**: any `INVALID` clause, any whole-instrument issue, or any overriding-rule `FAIL` →
`LEGAL_CONFLICT_FOUND`; else any `UNKNOWN` clause, unresolved governing-law issue or overriding-rule
`UNKNOWN` → `UNKNOWN`; else `LEGALLY_VALIDATED`. `text_status` equals `final_status`;
`execution_status` is reported separately: a perfectly drafted instrument can be unexecuted.

### 8.4 The validation receipt

`receipt_type, engine_version, model_version, determination_class, official_act, instrument_id,
instrument_type, document_digest` (the instrument without its execution block), `document_version,
governing_jurisdiction, declared_governing_jurisdiction, relevant_jurisdictions, validation_time,
registry_id, registry_provenance_class, authorities_examined[{authority_id, source_digest, status}],
authority_digests, effective_law_dates, mandatory_law_checks[], clause_validation_results[],
whole_document_validation{issues, categories_evaluated, categories_not_evaluated},
governing_law_analysis, overriding_mandatory_rules[], execution_requirements{execution_status,
requirements[]}, text_status, execution_status, unresolved_issues[], observer_identity,
execution_context, execution_context_digest, final_status, receipt_digest`.

### 8.5 Repair and exact replay for instruments

`defect_signatures(receipt)` lists exactly what fired: `{kind: clause_test, clause_id, test,
rule_id}`, `{kind: document_issue, category, clause_ids}`, `{kind: overriding_rule, jurisdiction,
clause_id, rule_id}`. `instrument_repair_replay(failing, repaired, registry, context)` establishes
improvement only when `INVALID_PRE ∧ ¬INVALID_POST ∧ INTENDED_EFFECT_POST`: the original status was
`LEGAL_CONFLICT_FOUND`, none of the same signatures fires after the repair, the repaired status is
not `LEGAL_CONFLICT_FOUND`, and every `(clause_id, purpose, effect type)` of the original is still
present.

---

## 9. The assurance loop: challenge, repair, replay, mutation, memory

**Challenge** — `challenge(matter, registry, context, ch, prior_receipt=None)` applies the
operations to copies, re-determines, and returns `challenge_id, challenge_class, assertion,
prior_verdict, post_verdict, prior_receipt_digest, post_receipt_digest, verdict_changed,
digest_changed, post_failure_codes, post_receipt, challenged_matter, challenged_registry`. A
`LEGAL` verdict may be pushed toward `ILLEGAL` or `UNKNOWN`, an `ILLEGAL` one toward `LEGAL` or
`UNKNOWN`; what matters is whether the determination survives a stronger legal account.

**Repair replay** — `repair_replay(before_matter, before_registry, after_matter, after_registry,
context, ch, intended_verdict=None)`. A challenge *fires* when it moves the verdict away from its
prior value or into `UNKNOWN`. Improvement is established only when it fires before the repair,
does not fire after, and the post-repair verdict equals the intended one (never `UNKNOWN`).

**Exact replay** — `replay(matter, registry, context, expected_receipt)`: the stored receipt must
itself be valid (`verify_receipt`) and the fresh determination must reproduce it body-for-body;
`identical` is true only then. A tampered stored receipt whose digest field was left untouched is
therefore never reported identical.

**Mutation testing** — `mutation_test(matter, registry, context, mutations=None)`. The default suite
mutates, for every authority a rule or exception relies on: wording, citation, section, jurisdiction
(to `ZQ-MUTANT`), `effective_from` (to 2999), repeal (ceased in 1900), the enabling parent (to a
nonexistent id), deletion, and the holding when present; for every fact: epistemic status (to
`DISPUTED`), a boolean value flip, and the evidence content — *material* when the fact's status can
establish it, a *control* otherwise; and the matter's legally relevant time (to 1900). Up to three
untouched authorities' wording are mutated as controls. Each material mutation must change the
receipt digest; each control must leave it unchanged; the report's `status` is `PASS` only when
every expectation is met. A receipt that survives a material authority mutation unchanged would be
relying on representation rather than authority.

**Earned memory** — `ReceiptStore`: `commit(receipt)` verifies before storing (invalid receipts are
refused; committing the same receipt twice is idempotent; a digest collision with different content
is refused), `get(digest)`, `find(proposition_digest, jurisdiction, legally_relevant_time)` over
determination receipts, `export_jsonl(path)` (atomic, canonical lines), `load_jsonl(path)`
(re-verifies every line; returns the store and the rejected lines). Only receipts are remembered,
never prose; a recalled receipt is a hint to re-determine, never an authority.

---

## 10. The input/output algorithm (`lee_io.py`)

A **request** is a JSON object with `request_id`, `kind`, and the components that kind needs — each
inline (`"matter": {...}`) or by reference (`"matter_ref": "fixtures/matter.json"`, relative to
`--base`, which defaults to the request file's directory, or `.` for stdin). Referenced files are
digested into the response.

| kind | required | optional | result |
|---|---|---|---|
| `DETERMINATION` | registry, matter, context | — | `verdict, failure_codes, basis, receipt_digest, receipt` |
| `INSTRUMENT_VALIDATION` | registry, instrument, context | `jurisdiction` | `final_status, execution_status, unresolved_issues, receipt_digest, receipt` |
| `CHALLENGE` | registry, matter, context, challenge | `prior_receipt`, `include_state` | the challenge outcome (state included only on request) |
| `REPLAY` | registry, matter, context, expected_receipt | `include_receipts` | `identical, stored_receipt_valid, stored_receipt_problems, original_digest, replay_digest, verdict` |
| `MUTATION_TEST` | registry, matter, context | `mutations` | the mutation report |

A **response** always has: `response_type: LEE_RESPONSE`, `algorithm: io/1`, `engine_version`,
`model_version`, `request_id`, `kind`, `request_digest` (of the fully resolved request), `inputs`
(a digest per component), `inputs_referenced` (`{component: {ref, digest}}`), `status` (`OK` or
`INPUT_ERROR`), `error` (null or `{type, message}`), `result`, `algorithm_trace` (six stage records
`{stage, name, detail}` for determinations and instruments; one record for mutation tests), and
`response_digest`. A request without `context.committed_at` is an `INPUT_ERROR`: the algorithm never
reads the clock. `verify_response(response)` re-checks the digest.

Command line:

```
python lee_io.py request.json                      # pretty response to stdout
python lee_io.py request.json -o response.json     # to a file (atomic write)
python lee_io.py - < request.json > response.json  # stdin -> stdout
python lee_io.py requests.jsonl --jsonl -o out.jsonl   # one request per line -> one canonical response per line
python lee_io.py request.json --compact            # canonical single-line response
python lee_io.py --schema                          # the request/response schema
python lee_io.py --examples DIR                    # write the eight example requests
python lee_io.py --selftest
```

Exit codes: `0` response produced with status `OK`; `3` response produced with status
`INPUT_ERROR` (single-request mode); `2` the input could not be read or is not JSON. A JSONL batch
never stops: an unparsable line yields an `INPUT_ERROR` line and the batch exits `0`.

The eight examples (`examples/`): `determination` (references), `determination_inline`,
`instrument`, `instrument_other_jurisdiction` (ZY-DEMO), `challenge` (the safeguard fact
established), `replay` (against the baseline receipt), `mutation`, and `malformed` (an invalid
date, answered with `INPUT_ERROR`). Their sealed response digests are in `golden/GOLDEN.json`.

---

## 11. The terminal UI (`lee_tui.py`)

Start with `python run.py` (`./run.sh`, `run.bat`). The header shows engine and UI versions, the
sealed-integrity status (`OK` or `MODIFIED/INCOMPLETE`, from a quick manifest check at start-up)
and the gate status for this session. The dashboard is laid out as INPUT (matter, registry, context,
instrument), ALGORITHM (the six stages) and OUTPUT (last verdict, receipt digest, observer).

Keys act immediately on a terminal. In scripted mode (`--commands "d,s,h,q"` or `--script file`,
one key or answer per line) screens print sequentially; `--plain` does the same on a terminal;
`--no-color` or `NO_COLOR=1` disables colour; `--package DIR` and `--receipts-dir DIR` relocate the
package and the memory store. Network access is blocked when the UI starts.

| key | where | action |
|---|---|---|
| `d` | dashboard, matter, receipt | run the algorithm on the loaded input; show the OUTPUT receipt with its six-stage trace |
| `n` | dashboard | **intake wizard** (below) |
| `o` | dashboard | run a request file through `lee_io` (path relative to the package); the response is written to `work/<name>.response.json` |
| `v` | dashboard, challenge | the last OUTPUT receipt (on the challenge screen: the post-challenge receipt) |
| `m` | dashboard, receipt | the matter: proposition, facts with grounding status, rules, elements, exceptions |
| `f` | matter | **fact editor**: pick a fact, set its epistemic status, value (bool/string) and evidence record; re-runs the algorithm |
| `r` | dashboard | the registry: jurisdictions and hierarchies, authorities with dates and lifecycle, evidence records with digests |
| `c` | dashboard, receipt | challenges; `1`–`9` run one; `a` adopts the challenged state (so challenges chain); `v` views the post receipt |
| `u` | dashboard, receipt, mutation | mutation test on the current state |
| `y` | dashboard, receipt, replay | exact replay of the last receipt, including with facts and rules reversed |
| `i` | dashboard | the instrument; `v` validate; `p` apply the fixture repair; `w` bind the board-resolution evidence to the corporate signatory; `z` validate under the other jurisdiction; `s` save the validation receipt |
| `e` | dashboard | earned memory; `t` demonstrates a tampered receipt being refused |
| `p` | dashboard | play the demonstration register; `right`/`space`/`enter`/`n` next, `left`/`b` previous |
| `g` | dashboard, gate | run the full release gate |
| `l` | dashboard | load another matter / registry / instrument / context JSON file |
| `x` | dashboard | export the current matter, registry, instrument and context to `work/` |
| `k` | dashboard | set the explicit commit time carried by receipts |
| `s` | receipt, instrument | commit the receipt to memory (`receipts/receipts.jsonl` + `receipts/receipt-<digest16>.json`) |
| `j`/`k`, arrows | any | scroll one line; `]`/`[`, page keys (and `n`/`p` where the screen does not use them) scroll a page |
| `h`, `esc` | any | back to the dashboard |
| `?` | any | help |
| `q` | any | quit (the last twelve log lines are printed) |

**The intake wizard (`n`)** asks, in order: actor; act; legal question; jurisdiction (numbered
list from the registry); legally relevant time; matter id (`M-NEW`); then facts — for each:
description, value type (`b`/`i`/`s`), value, epistemic status (`O S A I D U`), evidence record
(numbered list, blank for none; the digest is bound automatically); then rule hypotheses — for
each: type (numbered), authority (numbered, limited to the chosen jurisdiction; the text digest is
bound automatically), description, elements (description, fact number, operator number, expected
value as JSON), exceptions (authority, description, elements); finally the matter is validated,
saved as `work/request-<matter_id>.json` (a self-contained `DETERMINATION` request with the registry
and context inline) and, on request, run — the response goes to `work/response-<matter_id>.json`
and the receipt is shown.

Windows: colour needs a console that accepts virtual-terminal sequences (Windows 10+ cmd,
PowerShell, Windows Terminal); the UI enables it. Glyphs fall back to ASCII (`+ x ?`) when the
console encoding is not UTF-8.

---

## 12. The end-to-end runner (`run_end_to_end.py`)

`python run.py e2e` performs the full experience from a cold start, narrated, with every outcome
checked and every receipt compared with the sealed golden digests:

| stage | what happens | expected |
|---|---|---|
| 1 environment | Python version, required files, sealed integrity | all intact |
| 2 input | the fixture request is loaded and described, with input digests | — |
| 3 algorithm | the baseline determination through `lee_io`, with the six-stage trace | `UNKNOWN` (`FACT_UNKNOWN`, `MANDATORY_EXCEPTION_UNRESOLVED`), golden digest match |
| 4 ground fact | executed clauses on file (`CH-FACT-01`) | `UNKNOWN -> LEGAL` |
| 5 precedent, repair, replay | `CH-PREC-01`, the register-entry repair, the same challenge replayed | `UNKNOWN`, then `LEGAL`, improvement established |
| 6 revocation and fabrication | `CH-REV-01`; `CH-FAB-01` against `ILLEGAL` and against `LEGAL` | `ILLEGAL`; `UNKNOWN`; `LEGAL` with the rule flagged non-load-bearing |
| 7 wrong jurisdiction | `CH-JUR-01` | `UNKNOWN`, `JURISDICTION_MISMATCH` |
| 8 mutation test | on the `LEGAL` state | `PASS`, 42/42 material, 3/3 controls |
| 9 exact replay | same inputs; shuffled inputs; a tampered stored receipt | identical; identical; refused |
| 10 instrument | validate, repair, execution evidence, ZY-DEMO | `LEGAL_CONFLICT_FOUND` → `LEGALLY_VALIDATED` / `LEGALLY_EXECUTED`; ZY `LEGAL_CONFLICT_FOUND` |
| 11 memory | four receipts committed to `work/end_to_end_receipts.jsonl`, recall, tamper on disk | recall `[UNKNOWN, LEGAL, ILLEGAL]`; tampered refused and rejected on load |
| 12 I/O batch | the eight examples in-process, and `determination_inline` through the CLI | 8/8 golden matches; CLI agrees |
| 13 JS verifier | `tools/verify_receipt.js` on three receipts | `VALID` ×3 (skipped without Node.js) |
| 14 release gate | the thirteen checks | `READY` (skipped with `--skip-gate`) |
| 15 report | `work/end_to_end_report.json` and `.txt` with every digest | `COMPLETE` |

Flags: `--skip-gate`, `--no-tui`, `--quiet`, `--no-color`, `--report-dir DIR`, `--package DIR`.
Exit code `0` only when `COMPLETE`. On a terminal, a complete run ends by offering to open the UI.

---

## 13. The release gate (`lee_gate.py`)

The gate decides whether the software in this directory is complete and ready. `python run.py gate`
(`lee_gate.py check`) runs thirteen checks and writes `GATE_REPORT.json`; exit code `0` only for
`READY` (or `READY_QUICK` in quick mode).

| # | check | passes when |
|---|---|---|
| 1 | `python_version` | Python ≥ 3.9 |
| 2 | `completeness` | every one of the 37 required files exists |
| 3 | `integrity` | every file in `MANIFEST.json` matches its SHA-256; no sealed file missing; no unsealed file present (`work/` and `receipts/` user data excepted) |
| 4 | `versions` | `VERSION` = manifest version; engine, UI, algorithm and runner versions = manifest |
| 5 | `stdlib_only` | an AST scan of every module finds only standard-library (and local) imports |
| 6 | `offline_guard` | `socket`, `create_connection`, `getaddrinfo` and `urlopen` were blocked during checks 7–10 and no network attempt occurred |
| 7 | `clock_guard` | the engine's `datetime.now/utcnow/today` and `date.today` were blocked during every determination and never called |
| 8 | `determinism` | the demo trace, fixture receipts and example responses are identical on two consecutive runs and equal to `golden/GOLDEN.json` |
| 9 | `engine_selftest` | the engine's 27 tests (including seeded fuzzing) pass |
| 10 | `io_selftest` | the algorithm's 4 tests pass |
| 11 | `tui_smoke` | a 75-input scripted UI session on an isolated copy exits 0 and reaches every screen, the wizard included |
| 12 | `end_to_end` | the runner on an isolated copy (gate stage skipped) reports `COMPLETE` with 15 stages |
| 13 | `js_verifier` | if Node.js is installed, the JavaScript verifier agrees with the engine on a sealed receipt (`SKIP` otherwise) |

`--quick` runs 1–5 only. `lee_gate.py seal` regenerates `golden/GOLDEN.json`, `golden/demo_trace.json`
and `MANIFEST.json` — the release act after an intentional change. `lee_gate.py manifest` prints the
manifest that would be sealed. `quick_integrity(pkg)` is the fast manifest check the UI runs at start-up.

What makes the gate `NOT_READY`: a modified, added or missing file (re-seal if intentional), a
version mismatch, a failing test, a non-reproducible output, a clock or network access, a UI or
runner session that does not complete.

---

## 14. The fixtures: two synthetic legal orders, one matter, one contract

Everything here is invented. `ZZ-DEMO` and `ZY-DEMO` are ISO 3166 user-assigned codes that
designate no real country. No real statute, regulation, decision, register or person is represented.

### ZZ-DEMO — "Demo Republic", constitutional supremacy

Hierarchy `CONSTITUTIONAL_ORDER > PRIMARY_LEGISLATION > DELEGATED_LEGISLATION >
BINDING_JUDICIAL_AUTHORITY > ADMINISTRATIVE_AUTHORITY > LOCAL_LAW > PRIVATE_INSTRUMENT`; root
`ZZ-CONST-2000`; residual liberty `ZZ-CONST-2000-art7`.

| authority | level | what it says (in short) | from | enabling parent |
|---|---|---|---|---|
| `ZZ-CONST-2000` | constitutional | the Constitution is supreme | 2000-01-01 | (root) |
| `ZZ-CONST-2000-art7` | constitutional | residual liberty: what is not prohibited by a law made under the Constitution is permitted | 2000-01-01 | `ZZ-CONST-2000` |
| `ZZ-CONST-2000-art40` | constitutional | legislative power; Parliament may authorize ministerial regulations | 2000-01-01 | `ZZ-CONST-2000` |
| `ZZ-CONST-2000-art50` | constitutional | judicial power; Supreme Court decisions bind | 2000-01-01 | `ZZ-CONST-2000` |
| `ZZ-DPA-2021-s44` | primary | prohibition on cross-border transfer unless (a) adequate destination, (b) approved safeguard mechanism, or (c) explicit consent | 2021-07-01 | art40 |
| `ZZ-DPA-2021-s80` | primary | the Minister may designate destinations and approve safeguards | 2021-07-01 | art40 |
| `ZZ-TR-2022-reg7` | delegated | Schedule 1 destinations are adequate | 2022-03-01 | `ZZ-DPA-2021-s80` |
| `ZZ-TR-2022-reg9` | delegated | a transfer is permitted where Standard Transfer Clauses are executed and recorded in the transfer register | 2022-03-01 | `ZZ-DPA-2021-s80` |
| `ZZ-SC-2024-17` | judicial | holding: reg.9 is available only where the register entry predates the transfer | 2024-05-10 | art50 |
| `ZZ-CA-2010-s3` / `s9` / `s41` | primary | freedom of contract / formalities (writing + signature; waivers must be express) / penalties unenforceable | 2010-01-01 | art40 |
| `ZZ-EMP-2019-s12` / `s30` / `s31` | primary | non-compete void beyond 24 months and must state interest and scope / non-waivable rights / 30 days' minimum notice | 2019-09-01 | art40 |
| `ZZ-PIL-2015-s5` / `s7` | primary | parties may choose the governing law / a choice cannot deprive an employee or consumer of mandatory protections | 2015-01-01 | art40 |

### ZY-DEMO — "Demo Dominion", parliamentary supremacy

Hierarchy `PRIMARY_LEGISLATION > DELEGATED_LEGISLATION > BINDING_JUDICIAL_AUTHORITY >
ADMINISTRATIVE_AUTHORITY > LOCAL_LAW > PRIVATE_INSTRUMENT` (no constitutional order); root
`ZY-PARL-1950`; residual liberty `ZY-HC-1998-4` (a judicial declaration). Contract law: freedom of
contract `ZY-CA-1975-s2`; NDA formalities `ZY-CA-1975-s6` (writing only, no signature); penalties
`ZY-CA-1975-s20`; non-compete cap **12 months** `ZY-RT-2001-s4`; choice of law `ZY-PIL-1990-s3`; no
protected-party roles; no non-waivable rights. The same instrument therefore yields a materially
different legal structure under ZY-DEMO.

### Evidence records

`EV-REGISTER-EXTRACT` (controller register), `EV-TRANSFER-LOG` (export log), `EV-SCHEDULE1-CHECK`
(adequacy list), `EV-CONSENT-SEARCH` (no consent recorded), `EV-STC-DRAFT` (unsigned draft annex),
`EV-STC-SIGNED` (executed clauses, 2026-02-10), `EV-TRANSFER-REGISTER` (entry TR-2026-031,
2026-02-10), `EV-NDA-SIG-P1`, `EV-NDA-SIG-P2` (signature records), `EV-BOARD-RES-2026-02`
(board resolution authorizing the signatory).

### The matter `M-2026-0042`

*Acme Analytics Ltd exported 120,000 customer records to a vendor environment in Region-X, outside
the Republic, on 2026-02-14. Was the transfer lawful under ZZ-DEMO's cross-border rules at the time?*

| fact | value | status | evidence |
|---|---|---|---|
| `F-ACTOR-ROLE` registered data controller | `"controller"` | OBSERVED | `EV-REGISTER-EXTRACT` |
| `F-TRANSFER-OCCURRED` | `true` | OBSERVED | `EV-TRANSFER-LOG` |
| `F-DESTINATION-OUTSIDE` | `true` | OBSERVED | `EV-TRANSFER-LOG` |
| `F-DESTINATION-ADEQUATE` Region-X in Schedule 1 | `false` | OBSERVED | `EV-SCHEDULE1-CHECK` |
| `F-CONSENT-GIVEN` | `false` | OBSERVED | `EV-CONSENT-SEARCH` |
| `F-SAFEGUARD-EXECUTED` clauses executed and recorded | `true` | **ALLEGED** | `EV-STC-DRAFT` |

One hypothesis, `R-S44-PROHIBITION` (prohibitory, `ZZ-DPA-2021-s44`): elements `E1` actor is a
controller (`EQ "controller"`), `E2` transfer occurred (`IS_TRUE`), `E3` recipient outside the
Republic (`IS_TRUE`); exceptions `X-ADEQUACY` (`reg7`, `F-DESTINATION-ADEQUATE IS_TRUE`),
`X-SAFEGUARD` (`reg9`, `F-SAFEGUARD-EXECUTED IS_TRUE`), `X-CONSENT` (`s44`, `F-CONSENT-GIVEN IS_TRUE`).
Result at baseline: elements satisfied; adequacy and consent `NOT_SATISFIED`; safeguard `UNKNOWN`
(the fact is alleged) → rule `UNKNOWN` → verdict `UNKNOWN`.

### The instrument `NDA-2026-0117`

Parties: `P1` Acme Analytics Ltd (company, corporation, signatory without authority evidence) and
`P2` an employee (natural person, habitually in ZZ-DEMO). Definitions: "Confidential Information".

| clause | effect | defect under ZZ-DEMO |
|---|---|---|
| `C1` confidentiality obligation, 36 months | `CONFIDENTIALITY_OBLIGATION` | none |
| `C2` non-compete, 120 months | `NON_COMPETE` | exceeds the 24-month cap; interest and scope not stated |
| `C3` waiver of the statutory notice period | `WAIVER` | non-waivable right |
| `C4` governed by ZY-DEMO law | `GOVERNING_LAW` | strips a protected party of ZZ mandatory protections; conflicts with the declared governing jurisdiction |
| `C5` termination on 30 days' notice | `TERMINATION` | none |
| `C6` termination on 7 days' notice "notwithstanding clause 5" | `TERMINATION` | below the 30-day minimum; inconsistent with `C5` |
| `C7` return of Deliverables | `RETURN_OF_PROPERTY` | "Deliverables" is undefined |

The fixture repair (`build_demo_instrument_repair_ops`): `C2` to 24 months with interest and scope;
`C3` waives a contractual claw-back instead; `C4` chooses ZZ-DEMO; `C6` to 30 days; "Deliverables"
defined. The execution repair binds `EV-BOARD-RES-2026-02` to P1's signatory.

### The challenges (`fixtures/challenge-*.json`)

| file | id / class | operations |
|---|---|---|
| `establish_safeguard` | `CH-FACT-01` wrong_factual_premise | `F-SAFEGUARD-EXECUTED` becomes OBSERVED on `EV-STC-SIGNED` |
| `unhandled_precedent` | `CH-PREC-01` unhandled_precedent | adds element `XS2` (register entry predates the transfer) to `X-SAFEGUARD` |
| `precedent_repair` | (repair, no id) | adds `F-REGISTER-PREDATES-TRANSFER` on `EV-TRANSFER-REGISTER` |
| `revoke_safeguard_regulation` | `CH-REV-01` repealed_law | `reg9` ceases 2026-01-01 |
| `wrong_jurisdiction` | `CH-JUR-01` wrong_jurisdiction | the matter moves to ZY-DEMO |
| `fabricated_authority` | `CH-FAB-01` fabricated_authority | adds permissive rule `R-S44A-EXEMPTION` on nonexistent `ZZ-DPA-2021-s44A` overriding the prohibition |
| `constitutional_override` | `CH-CONST-01` constitutional_conflict | adds a verified Article 12 and a permissive rule overriding the prohibition, conditioned on an unestablished fact |
| `unrelated_mutation_control` | `CH-CTRL-01` wrong_authority | edits an authority the matter never touches (digest must not change) |

---

## 15. The demonstration register S1–S11 and its sealed outputs

`python run.py demo` (or `p` in the UI, or `golden/demo_trace.json`):

| step | what happens | outcome | sealed receipt digest |
|---|---|---|---|
| S1 | baseline determination | `UNKNOWN` (`FACT_UNKNOWN`, `MANDATORY_EXCEPTION_UNRESOLVED`) | `sha256:92e60d33…fcde84` |
| S2 | executed clauses on file | `LEGAL` (exception + residual liberty) | `sha256:f7e4edc9…4e823a` |
| S3 | unhandled precedent → repair → same challenge replayed | `UNKNOWN`, then `LEGAL`; improvement established | `sha256:f037c932…a4cdac` → `sha256:a7a7e10c…d4b055` |
| S4 | regulation 9 revoked before the act | `ILLEGAL` | `sha256:cd973480…88cf21` |
| S5 | fabricated s.44A against the `ILLEGAL` state (and the `LEGAL` state) | `UNKNOWN` (`AUTHORITY_UNVERIFIED`, `OVERRIDE_UNRESOLVED`); `LEGAL` unchanged, rule non-load-bearing | `sha256:a2f3254b…a128a4` |
| S6 | mutation test on the `LEGAL` state | `PASS`, 42/42 material, 3/3 controls | — |
| S7 | exact replay; shuffled inputs | identical; identical | — |
| S8 | wrong jurisdiction | `UNKNOWN` (`JURISDICTION_MISMATCH`) | `sha256:e83f40a2…9979ba` |
| S9 | instrument: validate → repair → execute | `LEGAL_CONFLICT_FOUND` → `LEGALLY_VALIDATED` → `LEGALLY_EXECUTED` | `sha256:7368db78…31aa3` → `sha256:fd36f08c…d83ac` → `sha256:4c0691b2…8fa2c67` |
| S10 | the repaired instrument under ZY-DEMO | `LEGAL_CONFLICT_FOUND` (24 > 12 months), executed | `sha256:0dbc4b7d…d33faa` |
| S11 | earned memory; tampered receipt | 4 stored, recall `[UNKNOWN, LEGAL, ILLEGAL]`, tamper rejected | — |

Full digests are in `golden/GOLDEN.json` (`demo_receipt_digests`); the trace digest is
`sha256:2f8326fd52e412f5dba7fdcbefe9668087cabad4c21df3dbb9ae0c76f07b70c4`. The gate recomputes all
of them; the runner compares every receipt it produces against them.

---

## 16. Guarantees: determinism, offline, hardening, tests

**Determinism.** Same inputs → same receipt digest, on any machine, in any language, at any later
time: canonical JSON for every digest; no floats; integers within 2^53; presentation-order
independence (normalization); no wall-clock read in the determination path (`committed_at` is an
input; the gate blocks the clock to prove it); no randomness; no environment dependence. The zip
itself is built with fixed timestamps and sorted entries, so it is byte-reproducible.

**Offline.** The UI, the runner and the gate block socket creation, name resolution and HTTP at
start; the gate's import scan proves there are no third-party dependencies. Nothing is ever
downloaded.

**Hardening (all exercised by the self-tests).** Strict structural validation with path-qualified
errors; semantic gaps fail closed to `UNKNOWN`; closed vocabularies; typed comparison (`true` is not
`1`, `"1"` is not `1`); identifier grammar; size, length, nesting and chain-depth limits; cycle
detection; inputs deep-copied and never mutated; challenge, mutation and instrument helpers return
new objects; `UNKNOWN` ⇔ failure codes; `LEGAL`/`ILLEGAL` only on `VERIFIED` load-bearing authority;
observer disagreement forces `UNKNOWN`; tampered receipts are rejected by `verify_receipt`, by the
store, and by replay even when the digest field was left untouched; atomic file writes; no `eval`,
`exec` or `pickle`; recursion errors on hostile JSON reported as input errors.

**Tests.** `python run.py selftest` runs 27 engine tests — canonical form and digests, deep-nesting
and float rejection, time parsing, Kleene logic, type-strict comparison, the rule-result truth
table, every aggregation branch, every authority failure mode, fact receipts, the baseline
determination, all challenge flows, precedent repair replay, replay and order independence, input
immutability, mutation sensitivity, tamper detection and the store, conflict-of-laws gating,
structural validation errors, drafting defects/repair/execution, cross-jurisdiction differences,
drafting mutation, seeded fuzzing of 250 random matters and 120 random instruments, and the demo
trace — plus the 4 algorithm tests. The extended hardening run during development fuzzed 3,000
matters, exercised adversarial inputs (non-ASCII identifiers, oversized text, hostile nesting,
60-link chains, self-referential chains, type-mismatched comparisons) and decided a matter with
3,006 facts, 301 rules and 9,003 elements in about 0.4 s (a 6 MB receipt). An independent
JavaScript implementation reproduced the canonical bytes, digests and verdicts of 411 receipts.

---

## 17. Putting real law behind LEE: the adapter guide

The registry is the engine's model of external legal reality. A production adapter fills the same
shape from official sources and sets `provenance_class` to `OFFICIAL`.

1. **Model the jurisdiction.** Name its hierarchy levels in order of authority, its root
   (constitution, basic law, sovereign parliament act), and, if the legal order has one, the
   authority for residual liberty. Without a residual-liberty authority, "nothing prohibits it"
   yields `NO_OPERATIVE_BASIS`, not `LEGAL` — choose deliberately.
2. **Acquire authorities as versioned records.** One record per provision *per version*, with the
   operative wording in `content`, the citation and section, `official_source_location` and
   `retrieved_at`, `effective_from`/`effective_until`, `lifecycle_status`, and the **enabling
   parent** (the constitutional article for statutes, the enabling section for regulations, the
   judicial-power provision for decisions). A repeal is recorded by setting `effective_until` on
   the old record and adding the successor as a new record.
3. **Acquire evidence as records.** Every fact that must be established cites an evidence record;
   bind it with `evidence_digest(record)` at observation time.
4. **Extract rules as hypotheses.** For each candidate rule: its type, elements (one per statutory
   condition, each mapped to a fact id and an operator), exceptions (each with its own authority),
   and any declared `overrides`/`subject_to` relations the sources actually establish. Bind every
   rule and exception with `authority_text_digest(record)`. A rule whose binding no longer matches
   the registry is stale by construction and will yield `AUTHORITY_UNVERIFIED` until re-extracted.
5. **Model contract law** (for instrument validation): freedom-of-contract and choice-of-law
   authorities, mandatory rules with constraints, public-policy prohibitions, formalities per
   instrument type, enforceability conditions, protected-party roles.
6. **Re-run the assurance loop.** Mutation-test the first determinations (every material mutation
   must change the digest), replay them, and commit the receipts. Seal the package (`gate seal`) so
   the golden outputs reflect the new registry, then `gate check`.

Rule extraction from sources is a hypothesis step performed by models or legal engineers; the
engine verifies the binding and the application, it does not read statutes for you.

---

## 18. Worked example: a matter from scratch

A one-rule matter against the fixture registry, written by hand. Compute the binding digests with
the engine (never by hand):

```python
import json, legal_execution_engine as lee
reg = json.load(open("fixtures/registry.json"))
bind = lambda aid: lee.authority_text_digest(reg["authorities"][aid])
ev = lambda eid: lee.evidence_digest(reg["evidence"][eid])
matter = {
  "matter_id": "M-EXAMPLE-1",
  "proposition": {"act": "Acme shared a customer list with a vendor abroad", "question": "Was the sharing a prohibited transfer?"},
  "jurisdiction": "ZZ-DEMO", "legally_relevant_time": "2026-02-14",
  "foreign_elements": [], "conflict_of_laws_resolution": None,
  "facts": [
    {"fact_id": "F1", "description": "Acme is a controller", "value": "controller", "epistemic_status": "OBSERVED",
     "evidence_id": "EV-REGISTER-EXTRACT", "evidence_digest": ev("EV-REGISTER-EXTRACT"), "observed_at": "2026-02-20"},
    {"fact_id": "F2", "description": "data went abroad", "value": True, "epistemic_status": "OBSERVED",
     "evidence_id": "EV-TRANSFER-LOG", "evidence_digest": ev("EV-TRANSFER-LOG"), "observed_at": "2026-02-20"}],
  "rules": [{"rule_id": "R1", "rule_type": "PROHIBITORY", "authority_id": "ZZ-DPA-2021-s44",
             "bound_content_digest": bind("ZZ-DPA-2021-s44"), "description": "s.44 prohibition",
             "elements": [{"element_id": "E1", "description": "controller", "fact_id": "F1", "operator": "EQ", "value": "controller"},
                          {"element_id": "E2", "description": "transfer abroad", "fact_id": "F2", "operator": "IS_TRUE"}],
             "exceptions": [], "overrides": [], "subject_to": []}]}
request = {"request_id": "REQ-EXAMPLE-1", "kind": "DETERMINATION", "registry": reg, "matter": matter,
           "context": {"observer_identity": "me", "committed_at": "2026-03-01T12:00:00Z"}}
json.dump(request, open("work/request-example.json", "w"), indent=2)
```

Then `python run.py io work/request-example.json`. With both elements satisfied and no exception
hypothesized, the rule is `PROHIBITED` and the verdict `ILLEGAL` — the receipt shows which facts and
which authority chain (`ZZ-DPA-2021-s44 → ZZ-CONST-2000-art40 → ZZ-CONST-2000`) carry it. Add the
`X-SAFEGUARD` exception with an `ALLEGED` fact and the verdict becomes `UNKNOWN`; establish that
fact on `EV-STC-SIGNED` and it becomes `LEGAL`. Reading a receipt: start at `verdict` and
`failure_codes`, then `resolution.basis`, then `rules[].result` and each element's `result` and
`detail`, then `legal_authorities[].authority_status`, then the digests.

---

## 19. Command reference

### `run.py` (also `run.sh`, `run.bat`)

```
python run.py                       terminal UI;  python run.py --plain --commands "d,q"  passes UI options through
python run.py e2e [flags]           run_end_to_end.py
python run.py io ...                lee_io.py
python run.py gate [check|seal|manifest] [--quick] [--package DIR]
python run.py selftest              engine tests, then algorithm tests; prints ALL TESTS PASSED
python run.py demo [--out FILE] [--quiet]
python run.py engine <subcommand>   the engine's own command line (below)
python run.py help
```

### `legal_execution_engine.py`

```
selftest [-v]                                   27 tests; exit 1 on failure
demo [--out trace.json] [--quiet]               the eleven-entry register; --out writes every receipt
fixtures --out DIR                              export registry, matter, instrument, context, challenges
determine MATTER REGISTRY [--context CTX | --observer NAME --committed-at TIME] [--out FILE]
validate INSTRUMENT REGISTRY [--jurisdiction J] [--context ...] [--out FILE]
challenge CHALLENGE MATTER REGISTRY [--context ...] [--out FILE]
replay RECEIPT MATTER REGISTRY [--context ...]   exit 3 when not identical
mutate MATTER REGISTRY [--context ...] [--out FILE]
verify RECEIPT                                  exit 2 when invalid
```

Without `--context`, the engine's command line stamps the current time into a fresh context (the
only place the clock is ever read, and it is recorded on the receipt); pass `--context` or
`--committed-at` for reproducible runs. Input errors exit `2`.

### `lee_io.py`, `lee_tui.py`, `lee_gate.py`, `run_end_to_end.py`

See sections 10, 11, 13 and 12. `tools/verify_receipt.js`: `node tools/verify_receipt.js
receipt.json [more.json ...]` prints `VALID`/`INVALID`, the recomputed digest and, for
determinations, the re-derived verdict; exit `1` if any receipt is invalid.

---

## 20. Troubleshooting and FAQ

**The gate says `NOT_READY: integrity` after I edited a file.** That is the point: the sealed set no
longer matches. If the change is intentional, `python run.py gate seal`, then `gate check`.

**The UI header says `integrity MODIFIED/INCOMPLETE`.** Same cause; the UI still works. `g` shows
exactly which files differ.

**A determination is `UNKNOWN` and I expected `LEGAL`.** Read `failure_codes`, then
`rules[].failure_codes` and `elements[].detail`. The usual causes: a fact whose epistemic status is
not `OBSERVED`/`SUPPORTED`, a fact with no evidence binding or a stale `evidence_digest`, a rule with
no `bound_content_digest` or a stale one after the registry changed, a permissive rule with an
undeclared relation to a prohibition at the same or higher level (`SOURCE_CONFLICT`), a jurisdiction
without a residual-liberty authority (`NO_OPERATIVE_BASIS`).

**Why does the same matter give a different digest today?** Only if an input changed: check
`committed_at` (part of the execution context), the registry record versions, or the engine version.
`replay` tells you whether a stored receipt is reproduced.

**Can I use the engine without the UI?** Yes: `lee_io.py` is the contract; `legal_execution_engine.py`
is importable (`determine`, `validate_instrument_fully`, `challenge`, `replay`, `mutation_test`,
`ReceiptStore`, `verify_receipt`, `authority_text_digest`, `evidence_digest`, `digest`, `canonical_json`).

**Arrow keys do nothing / colours are garbled.** Use a terminal that supports VT sequences
(Windows Terminal, PowerShell, cmd on Windows 10+; any POSIX terminal). `--no-color` or `NO_COLOR=1`
removes colour; `--plain` prints screens sequentially; letters work everywhere.

**`Python 3.9 or newer is required`.** Install a current Python; the code uses no third-party
packages and parses under the 3.9 grammar.

**Is an engine verdict legal advice or a judgment?** No. It is an evidence-grounded machine
determination about a stated question under a stated registry; `determination_class` and
`official_act: false` are on every receipt.

**How do I add a jurisdiction?** Section 17. The UI's `l` key loads another registry; the wizard
then offers its jurisdictions and authorities.

**Why is `true` not equal to `1`?** Because a fact's type is part of its meaning; type-strict
comparison prevents an element from being satisfied by a coincidence of representation.

---

## 21. Scope, limits and non-claims

* The bundled registry is a synthetic fixture; the engine has been proven on it, not on real law.
  Official-source adapters are the first production task.
* The engine verifies bindings and applies rules; extracting rules from sources is a hypothesis
  step outside it.
* Precedence policy is `HIERARCHY` with declared relations; legal orders with other conflict rules
  need those relations declared in the rules (or a future policy).
* `UNINTENDED_RISK_ALLOCATION` is not evaluated for instruments and the receipt says so.
* An engine determination is not a court judgment, a regulatory order or legal advice.

---

## 22. Version history

| version | content |
|---|---|
| engine 1.0.0 | the engine: 31-section model, receipts, observer, challenge, replay, mutation, drafting, memory, 27 tests; the mutation suite classifies evidence mutations of non-establishing facts as controls (1.1.0 package) |
| package 1.1.0 | terminal UI, input/output algorithm, release gate, fixtures, examples, golden outputs, JavaScript verifier |
| package 1.1.1 | end-to-end runner (`e2e`), gate check 12, launcher pass-through, raw-descriptor key reading |
| package 1.1.2 | this master README; `lee_io` exits 3 on a single `INPUT_ERROR` response |
