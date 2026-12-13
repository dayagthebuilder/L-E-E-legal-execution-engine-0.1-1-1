# Changelog

## 1.1.2 — master README

- `README.md` rewritten as the master document: the model, every data shape, every rule of the
  algorithm, receipt fields, drafting validation, the assurance loop, the I/O contract, the UI, the
  runner, the gate, the fixtures and their sealed outputs, guarantees, the adapter guide, a worked
  example, the command reference, troubleshooting, scope.
- `lee_io.py` exits 3 when a single request yields `INPUT_ERROR` (batches still never stop).

## 1.1.1 — end-to-end runner

- `run_end_to_end.py` (`python run.py e2e`): the complete experience in one command, fifteen checked
  stages from a cold start to the report, every receipt compared with the sealed golden digests,
  then the terminal UI. The release gate runs it as its twelfth check.
- Launcher passes UI options through (`python run.py --plain --commands ...`); terminal escape
  sequences are read from the raw descriptor so arrow and page keys work on every terminal.

## 1.1.0 — package release

- Terminal UI (`lee_tui.py`, `run.py`): dashboard laid out as INPUT → ALGORITHM → OUTPUT; matter,
  registry, receipt, challenge, mutation, replay, instrument, memory, demonstration and gate screens;
  intake wizard that builds a matter bound to registry authorities; fact editor; request-file runner;
  explicit commit clock; scripted mode for tests.
- Input/output algorithm (`lee_io.py`): one request document in, one response document out; five
  request kinds; inline or referenced components with digests; JSONL batch; stdin/stdout; schema;
  example requests; self-test.
- Release gate (`lee_gate.py`): completeness, SHA-256 manifest integrity, version agreement,
  standard-library-only import scan, offline guard, clock guard, determinism against sealed golden
  outputs, engine and algorithm self-tests, scripted UI smoke test, optional Node.js verifier;
  `seal` regenerates golden outputs and the manifest.
- Independent JavaScript verifier (`tools/verify_receipt.js`).
- Fixtures, example requests and golden outputs shipped in the package.
- Engine: the default mutation suite now classifies an evidence-content mutation as a control when the
  fact it backs is not in an establishing epistemic state (its receipt must not change). Receipt
  digests are unchanged; the engine version stays 1.0.0.

## 1.0.0 — engine

- `legal_execution_engine.py`: reference implementation of the 31-section analytical model
  (tri-state verdicts, authority registry with digest-bound rules, chain and temporal verification,
  element matrix, exceptions and overrides, receipts, independent observer, challenge, replay,
  mutation testing, drafting validation, earned memory, self-tests and fuzzing).
