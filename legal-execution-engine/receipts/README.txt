receipts/

Earned memory of the terminal UI. Pressing s on a receipt screen commits the
receipt here:

  receipts.jsonl            append-only store, one canonical receipt per line,
                            re-verified on every load (a tampered line is rejected)
  receipt-<digest16>.json   the same receipt, pretty-printed, named by its digest

Only receipts are remembered, never prose. Files in this directory are user
data and are not part of the sealed release (the release gate ignores them).
