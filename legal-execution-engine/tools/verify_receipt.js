// Independent re-implementation of the engine's canonical form, digest and
// observer, used by the demo to verify receipts in the browser. No dependencies.
(function (root) {
  'use strict';
  function esc(s) {
    let out = '"';
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i);
      if (c === 0x22) out += '\\"';
      else if (c === 0x5c) out += '\\\\';
      else if (c === 0x0a) out += '\\n';
      else if (c === 0x0d) out += '\\r';
      else if (c === 0x09) out += '\\t';
      else if (c === 0x08) out += '\\b';
      else if (c === 0x0c) out += '\\f';
      else if (c < 0x20 || c > 0x7e) out += '\\u' + c.toString(16).padStart(4, '0');
      else out += s[i];
    }
    return out + '"';
  }
  function canonical(v) {
    if (v === null) return 'null';
    if (v === true) return 'true';
    if (v === false) return 'false';
    if (typeof v === 'number') {
      if (!Number.isInteger(v)) throw new Error('non-integer number in canonical form');
      return String(v);
    }
    if (typeof v === 'string') return esc(v);
    if (Array.isArray(v)) return '[' + v.map(canonical).join(',') + ']';
    if (typeof v === 'object') {
      const keys = Object.keys(v).sort();
      return '{' + keys.map(k => esc(k) + ':' + canonical(v[k])).join(',') + '}';
    }
    throw new Error('unsupported type ' + typeof v);
  }
  const K = [0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2];
  function rr(v, n) { return (v >>> n) | (v << (32 - n)); }
  function sha256hex(str) {
    const bytes = new TextEncoder().encode(str);
    const l = bytes.length, bitLen = l * 8;
    const padLen = (((l + 9) + 63) >> 6) << 6;
    const buf = new Uint8Array(padLen); buf.set(bytes); buf[l] = 0x80;
    const dv = new DataView(buf.buffer);
    dv.setUint32(padLen - 8, Math.floor(bitLen / 0x100000000));
    dv.setUint32(padLen - 4, bitLen >>> 0);
    const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    const W = new Uint32Array(64);
    for (let off = 0; off < padLen; off += 64) {
      for (let i = 0; i < 16; i++) W[i] = dv.getUint32(off + i * 4);
      for (let i = 16; i < 64; i++) {
        const s0 = rr(W[i - 15], 7) ^ rr(W[i - 15], 18) ^ (W[i - 15] >>> 3);
        const s1 = rr(W[i - 2], 17) ^ rr(W[i - 2], 19) ^ (W[i - 2] >>> 10);
        W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
      }
      let a = H[0], b = H[1], c = H[2], d = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
      for (let i = 0; i < 64; i++) {
        const S1 = rr(e, 6) ^ rr(e, 11) ^ rr(e, 25);
        const ch = (e & f) ^ (~e & g);
        const t1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
        const S0 = rr(a, 2) ^ rr(a, 13) ^ rr(a, 22);
        const mj = (a & b) ^ (a & c) ^ (b & c);
        const t2 = (S0 + mj) >>> 0;
        h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
      H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
    }
    return H.map(x => x.toString(16).padStart(8, '0')).join('');
  }
  function digest(obj) { return 'sha256:' + sha256hex(canonical(obj)); }
  function receiptBodyDigest(receipt) {
    const body = {};
    for (const k of Object.keys(receipt)) if (k !== 'receipt_digest') body[k] = receipt[k];
    return digest(body);
  }

  // ---- independent observer: re-derives the verdict from the receipt's element matrix ----
  const UNVERIFIED = ['NOT_FOUND', 'UNBOUND', 'DIGEST_MISMATCH', 'JURISDICTION_MISMATCH', 'CHAIN_BROKEN'];
  function kleene(rs) { let st = 'SATISFIED'; for (const r of rs) { if (r === 'NOT_SATISFIED') return 'NOT_SATISFIED'; if (r === 'UNKNOWN') st = 'UNKNOWN'; } return st; }
  function exceptionResult(as, els) {
    if (UNVERIFIED.includes(as)) return ['UNKNOWN', ['AUTHORITY_UNVERIFIED']];
    if (as === 'TEMPORAL_UNKNOWN') return ['UNKNOWN', ['TEMPORAL_STATUS_UNKNOWN']];
    if (as === 'NOT_OPERATIVE') return ['NOT_AVAILABLE', []];
    const c = kleene(els);
    if (c === 'UNKNOWN') return ['UNKNOWN', ['FACT_UNKNOWN']];
    return [c, []];
  }
  function ruleResult(type, as, els, excs) {
    if (UNVERIFIED.includes(as)) return ['UNKNOWN', ['AUTHORITY_UNVERIFIED']];
    if (as === 'TEMPORAL_UNKNOWN') return ['UNKNOWN', ['TEMPORAL_STATUS_UNKNOWN']];
    if (as === 'NOT_OPERATIVE') return ['NOT_OPERATIVE', []];
    const c = kleene(els);
    if (c === 'NOT_SATISFIED') return ['INAPPLICABLE', []];
    if (c === 'UNKNOWN') return ['UNKNOWN', ['FACT_UNKNOWN']];
    if (excs.some(x => x[0] === 'SATISFIED')) return [type === 'PROHIBITORY' ? 'PERMITTED_BY_EXCEPTION' : 'INAPPLICABLE', []];
    const unk = excs.filter(x => x[0] === 'UNKNOWN');
    if (unk.length) { const codes = new Set(['MANDATORY_EXCEPTION_UNRESOLVED']); for (const x of unk) for (const c2 of x[1]) codes.add(c2); return ['UNKNOWN', Array.from(codes).sort()]; }
    return [type === 'PROHIBITORY' ? 'PROHIBITED' : 'PERMITTED', []];
  }
  function aggregate(rules, hierarchy, residualStatus, gating) {
    const idx = {}; hierarchy.forEach((n, i) => { idx[n] = i; });
    const lvl = r => (r.level in idx ? idx[r.level] : hierarchy.length);
    const failures = gating.slice();
    const dispositions = [];
    const active = rules.filter(r => r.result !== 'INAPPLICABLE' && r.result !== 'NOT_OPERATIVE');
    const prohibited = active.filter(r => r.result === 'PROHIBITED');
    const unknown = active.filter(r => r.result === 'UNKNOWN');
    const permitted = active.filter(r => r.result === 'PERMITTED');
    const standing = [];
    for (const p of prohibited) {
      const overriddenBy = [], unresolvedBy = [], conflictsWith = [];
      for (const q of permitted.concat(unknown)) {
        if (q.rule_id === p.rule_id || q.rule_type !== 'PERMISSIVE') continue;
        const declared = (q.overrides || []).includes(p.rule_id) || (p.subject_to || []).includes(q.rule_id);
        const yields = (q.subject_to || []).includes(p.rule_id);
        if (declared) (q.result === 'PERMITTED' ? overriddenBy : unresolvedBy).push(q.rule_id);
        else if (yields) continue;
        else if (lvl(q) <= lvl(p)) (q.result === 'PERMITTED' ? conflictsWith : unresolvedBy).push(q.rule_id);
      }
      let disp = 'STANDING';
      if (overriddenBy.length) disp = 'OVERRIDDEN';
      else if (unresolvedBy.length) disp = 'UNRESOLVED';
      else if (conflictsWith.length) disp = 'CONFLICT';
      else standing.push(p.rule_id);
      dispositions.push({ rule_id: p.rule_id, disposition: disp, unresolved_by: unresolvedBy, conflicts_with: conflictsWith });
    }
    const unresolvedD = dispositions.filter(d => d.disposition === 'UNRESOLVED' || d.disposition === 'CONFLICT');
    const involved = new Set(); for (const d of unresolvedD) for (const id of d.unresolved_by.concat(d.conflicts_with)) involved.add(id);
    const unknownProh = unknown.filter(r => r.rule_type === 'PROHIBITORY');
    const unknownPerm = unknown.filter(r => r.rule_type === 'PERMISSIVE');
    let verdict;
    if (gating.length) verdict = 'UNKNOWN';
    else if (standing.length) verdict = 'ILLEGAL';
    else if (unresolvedD.length || unknownProh.length) {
      verdict = 'UNKNOWN';
      for (const d of unresolvedD) failures.push(d.disposition === 'UNRESOLVED' ? 'OVERRIDE_UNRESOLVED' : 'SOURCE_CONFLICT');
      for (const r of unknown) if (r.rule_type === 'PROHIBITORY' || involved.has(r.rule_id)) failures.push(...r.failure_codes);
    }
    else if (permitted.length) verdict = 'LEGAL';
    else if (active.some(r => r.result === 'PERMITTED_BY_EXCEPTION') && residualStatus === 'VERIFIED') verdict = 'LEGAL';
    else if (residualStatus === 'VERIFIED') verdict = 'LEGAL';
    else if (unknownPerm.length) { verdict = 'UNKNOWN'; for (const r of unknownPerm) failures.push(...r.failure_codes); }
    else { verdict = 'UNKNOWN'; failures.push('NO_OPERATIVE_BASIS'); }
    return { verdict, failure_codes: Array.from(new Set(failures)).sort() };
  }
  function observe(receipt) {
    const rules = receipt.rules.map(r => {
      const excs = r.exceptions.map(x => exceptionResult(x.authority_status, x.elements.map(e => e.result)));
      const [res, codes] = ruleResult(r.rule_type, r.authority_status, r.elements.map(e => e.result), excs);
      return { rule_id: r.rule_id, rule_type: r.rule_type, result: res, level: r.level, overrides: r.overrides, subject_to: r.subject_to, failure_codes: codes };
    });
    const residual = receipt.resolution.residual_basis;
    const agg = aggregate(rules, receipt.resolution.hierarchy, residual ? residual.status : null, receipt.resolution.gating_failures);
    const recomputed = {}; rules.forEach(r => { recomputed[r.rule_id] = r.result; });
    const recorded = {}; receipt.rules.forEach(r => { recorded[r.rule_id] = r.result; });
    let rulesAgree = true; for (const k of Object.keys(recorded)) if (recorded[k] !== recomputed[k]) rulesAgree = false;
    const obsDisagree = receipt.observation && receipt.observation.agrees === false;
    // the engine forces UNKNOWN when its own observer disagrees; mirror that
    const expectedVerdict = obsDisagree ? 'UNKNOWN' : agg.verdict;
    return { recomputed_verdict: expectedVerdict, recorded_verdict: receipt.verdict, rules_agree: rulesAgree,
             agrees: rulesAgree && expectedVerdict === receipt.verdict, failure_codes: agg.failure_codes };
  }
  function verifyReceipt(receipt) {
    const expected = receiptBodyDigest(receipt);
    const digestOk = expected === receipt.receipt_digest;
    let obs = null;
    if (receipt.receipt_type === 'LEGAL_DETERMINATION_RECEIPT') obs = observe(receipt);
    return { digest_ok: digestOk, expected_digest: expected, recorded_digest: receipt.receipt_digest,
             observer: obs, valid: digestOk && (obs === null || obs.agrees) };
  }
  root.LEEVerify = { canonical, sha256hex, digest, receiptBodyDigest, observe, verifyReceipt };
})(typeof globalThis !== 'undefined' ? globalThis : this);
if (typeof module !== 'undefined' && module.exports) module.exports = globalThis.LEEVerify;

// ---------------------------------------------------------------------------
// Command line: node tools/verify_receipt.js receipt.json [more.json ...]
// Re-serializes each receipt canonically, re-hashes it with SHA-256 and, for a
// determination receipt, re-derives the verdict from the element matrix.
// Exit code 0 when every receipt is VALID, 1 otherwise.  No dependencies.
// ---------------------------------------------------------------------------
if (typeof require !== 'undefined' && typeof module !== 'undefined' && require.main === module) {
  const fs = require('fs');
  const files = process.argv.slice(2);
  if (!files.length) { console.error('usage: node verify_receipt.js receipt.json [more.json ...]'); process.exit(2); }
  let bad = 0;
  for (const f of files) {
    let r;
    try { r = JSON.parse(fs.readFileSync(f, 'utf8')); } catch (e) { console.log(`${f}: INVALID (${e.message})`); bad++; continue; }
    const res = globalThis.LEEVerify.verifyReceipt(r);
    const obs = res.observer ? ` observer ${res.observer.recomputed_verdict} (${res.observer.agrees ? 'agrees' : 'DISAGREES'})` : '';
    console.log(`${f}: ${res.valid ? 'VALID' : 'INVALID'} digest ${res.digest_ok ? 'ok' : 'MISMATCH'}${obs} ${res.expected_digest}`);
    if (!res.valid) bad++;
  }
  process.exit(bad ? 1 : 0);
}
