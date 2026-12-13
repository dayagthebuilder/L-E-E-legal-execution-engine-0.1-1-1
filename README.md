# Legal Execution Engine — offline release

A reality-grounded legal execution engine: one request document in, one response document out.
The response is a verdict — `LEGAL`, `ILLEGAL` or `UNKNOWN` — bound to verified law and verified
facts and preserved in a receipt that anyone can replay and re-hash.

```
INPUT      proposition + facts + jurisdiction + time + candidate rules
           against a registry of authority, under an explicit execution context
  |
ALGORITHM  1 ground  >  2 verify  >  3 decompose  >  4 decide  >  5 observe  >  6 receipt
  |
OUTPUT     verdict + failure codes + receipt (+ digests of every input)
```

Everything in this folder runs offline with a standard Python 3.9+ installation. There are no
dependencies to install, nothing is downloaded, and nothing inside a determination reads the clock.
The same input bytes always produce the same output digest — on any machine, in any year.

## Quick start

```
python run.py e2e                  # the complete experience in one command, then the terminal UI
python run.py                      # terminal UI            (Windows: run.bat,  macOS/Linux: ./run.sh)
python run.py gate                 # release gate: is this copy complete, intact, offline, deterministic, tested?
python run.py io examples/determination.json          # the input/output algorithm on an example request
python run.py io - < request.json > response.json     # stdin -> stdout
python run.py selftest             # engine + algorithm tests
python run.py demo                 # the eleven-entry demonstration register
python run.py help
```

Run the gate first. `GATE READY` means every check passed on this machine; the report is written to
`GATE_REPORT.json`. `NOT_READY` names the failing check (a modified or missing file, a failing test,
a non-reproducible output). The terminal UI shows the sealed-integrity status in its header at every
start and runs the full gate with `g`.

## The end-to-end runner (`run_end_to_end.py`)

`python run.py e2e` performs the full experience from a cold start, narrated, with every outcome
checked and every receipt compared with the sealed golden digests:

1. environment and package integrity
2. INPUT: the request (proposition, facts, rule hypotheses, registry, explicit commit time)
3. ALGORITHM: the six stages and the OUTPUT receipt (`UNKNOWN`, with the reason)
4. grounding a fact: executed clauses on file (`LEGAL`)
5. an unhandled precedent (`UNKNOWN`), the repair, and the same challenge replayed (`LEGAL`, improvement established)
6. authority revoked (`ILLEGAL`); a fabricated authority against `ILLEGAL` (`UNKNOWN`, never `LEGAL`) and against `LEGAL` (flagged, zero weight)
7. wrong jurisdiction (`UNKNOWN`, `JURISDICTION_MISMATCH`)
8. source and fact mutation testing (every material mutation detected, controls stable)
9. exact replay, shuffled replay, and a tampered stored receipt refused
10. drafting: validate, repair, execute, validate under the other jurisdiction
11. earned memory, recall and tamper detection on disk
12. the input/output algorithm as a batch of eight example requests against golden digests, and through stdin/stdout
13. independent verification in JavaScript (optional, needs Node.js)
14. the release gate
15. the report (`work/end_to_end_report.json` and `.txt`, with every receipt digest)

`--skip-gate` leaves out stage 14, `--no-tui` ends without offering the UI, `--quiet` prints only
the stage lines. Exit code 0 only when the run is `COMPLETE`. The release gate runs this runner
itself (stage 14 excluded) as one of its checks.

## The terminal UI

The dashboard is the algorithm: INPUT (the loaded matter, registry, context and instrument),
ALGORITHM (the six stages) and OUTPUT (the last verdict, its receipt digest and the independent
observer's re-derivation). Keys act immediately; `?` lists them.

| key | screen / action |
|---|---|
| `d` | run the algorithm on the loaded input and show the OUTPUT receipt with its six-stage trace |
| `n` | **new input**: the intake wizard builds a matter step by step — proposition, jurisdiction, legally relevant time, facts (value, epistemic status, evidence record), rule hypotheses bound by digest to registry authorities, their elements and exceptions — saves it as a request file in `work/` and runs it |
| `o` | run any request file (see `examples/`) through the algorithm; the response is written next to it in `work/` |
| `v` | the last OUTPUT receipt |
| `m` | the matter: facts with their grounding status, rules, elements, exceptions; `f` edits a fact and re-runs |
| `r` | the registry: jurisdictions and their authority hierarchy, authorities with effective dates and lifecycle, evidence records |
| `c` | adversarial challenges (fact established, unhandled precedent, authority revoked, fabricated authority, wrong jurisdiction, constitutional override, control); `a` adopts the challenged state so challenges can be chained |
| `u` | mutation test: every authority and fact the receipt relied on is mutated; material mutations must change the digest, controls must not |
| `y` | exact replay, including with the inputs shuffled |
| `i` | instrument validation: clause matrix, whole-document issues, governing law, execution requirements; `p` applies the fixture repair, `w` evidences the corporate signatory, `z` validates under the other jurisdiction |
| `e` | earned memory: committed receipts (`receipts/receipts.jsonl`), re-verified on load; `t` shows a tampered receipt being refused |
| `p` | play the demonstration register S1–S11 |
| `g` | run the release gate |
| `l` / `x` | load other JSON inputs / export the current state to `work/` |
| `k` | set the explicit commit time carried by receipts (the UI never reads the system clock for it) |
| `s` | on a receipt screen: commit the receipt to memory and write it as JSON |

Scripted use (for tests and automation): `python lee_tui.py --plain --commands "d,s,h,q"` or
`--script session.txt` with one key or answer per line. `--plain` prints screens sequentially
without colour; `NO_COLOR=1` or `--no-color` disables colour on a terminal.

## The input/output algorithm (`lee_io.py`)

A request is a JSON object with `request_id`, `kind` and the components that kind needs. Each
component is given inline or as a file reference (`<name>_ref`, relative to the request file).
Referenced files are digested into the response, so an output always says which inputs it answers.

| kind | components | result |
|---|---|---|
| `DETERMINATION` | registry, matter, context | verdict, failure codes, basis, receipt |
| `INSTRUMENT_VALIDATION` | registry, instrument, context, optional `jurisdiction` | final status, execution status, receipt |
| `CHALLENGE` | registry, matter, context, challenge, optional prior_receipt | prior/post verdicts and digests, post receipt |
| `REPLAY` | registry, matter, context, expected_receipt | identical?, digests |
| `MUTATION_TEST` | registry, matter, context, optional mutations | mutation report |

Every response carries `request_digest`, `inputs` (a digest per component), `algorithm_trace`
(the six stages with what each did) and `response_digest`. A malformed request produces
`status: INPUT_ERROR` with the reason instead of an exception, so batches never stop.

```
python lee_io.py --schema                         # request/response schema
python lee_io.py requests.jsonl --jsonl -o out.jsonl   # one request per line
python lee_io.py request.json --compact           # canonical single-line response
```

Example requests are in `examples/` (they reference `fixtures/`). Their sealed response digests
are in `golden/GOLDEN.json`; the gate recomputes them.

## Determinism and the receipt

* Receipts are canonical JSON (sorted keys, compact, ASCII-only, no floats) hashed with SHA-256.
* The commit time is an explicit input (`context.committed_at`). A request without it is rejected.
* Rules are hypotheses bound to the registry text they were extracted from (`bound_content_digest`
  = `authority_text_digest` of the record). A missing, stale, foreign or unchained authority yields
  `AUTHORITY_UNVERIFIED` and the verdict `UNKNOWN`; remembered law has zero weight.
* An independent observer re-derives every rule result and the verdict from the receipt alone; any
  disagreement forces `UNKNOWN`. `tools/verify_receipt.js` does the same in JavaScript
  (`node tools/verify_receipt.js receipt.json`), with no dependencies.
* `python run.py engine verify receipt.json` checks a receipt's digest and observer consistency;
  `python run.py engine replay` re-runs a matter and compares.

## The release gate (`lee_gate.py`)

`python run.py gate` runs thirteen checks and writes `GATE_REPORT.json`:

1. Python 3.9 or newer
2. completeness — every required file present
3. integrity — every file matches its SHA-256 in `MANIFEST.json`; no unsealed files
4. versions — VERSION, engine, UI, algorithm and manifest agree
5. stdlib-only — the code imports nothing outside the standard library
6. offline guard — all computations run with the network blocked
7. clock guard — all computations run with the system clock blocked
8. determinism — demo trace, fixture receipts and example responses reproduce the sealed golden digests, twice
9. engine self-tests (unit, invariant and fuzz)
10. algorithm self-tests
11. UI smoke — a scripted session through every screen, including the intake wizard
12. end-to-end — the runner completes every stage on an isolated copy
13. JavaScript verifier (optional; skipped when Node.js is absent)

`python run.py gate --quick` runs 1–5 only. After an intentional change, `python run.py gate seal`
regenerates the golden outputs and the manifest: sealing is the release act, and the gate
then verifies that copy.

## Package layout

```
run.py  run.sh  run.bat        launchers
run_end_to_end.py              the complete experience in one command
legal_execution_engine.py      the engine (31-section model; `selftest`, `demo`, `determine`, `validate`, ...)
lee_io.py                      the input/output algorithm
lee_tui.py                     the terminal UI
lee_gate.py                    the release gate (check / seal)
fixtures/                      synthetic registry, matter, instrument, context, challenges
examples/                      example requests for lee_io
golden/                        sealed outputs: GOLDEN.json (digests), demo_trace.json
tools/verify_receipt.js        independent receipt verifier (Node.js, optional)
receipts/                      earned memory (user data, not sealed)
work/                          wizard inputs, responses, exports (user data, not sealed)
MANIFEST.json                  SHA-256 of every sealed file
GATE_REPORT.json               written by the gate
```

## Adapting to a real jurisdiction

The registry is the engine's stand-in for external legal reality. A production adapter fills the
same shape from official sources — `authorities` (text, citation, section, jurisdiction, level in the
jurisdiction's hierarchy, effective dates, lifecycle, enabling parent), `jurisdictions` (hierarchy,
root authority, residual-liberty authority, contract-law rules and formalities) and `evidence`
records — and sets `provenance_class` to `OFFICIAL`. Rules are then bound to those records with
`legal_execution_engine.authority_text_digest`. See `fixtures/registry.json` for every field.

## Scope

The bundled fixtures describe synthetic jurisdictions (`ZZ-DEMO`, `ZY-DEMO`, ISO 3166 user-assigned
codes that designate no real country). No real statute, regulation, decision, register or person is
represented. An engine determination is an evidence-grounded machine determination; it is not a
court judgment, a regulatory order or legal advice, and every receipt says so.
