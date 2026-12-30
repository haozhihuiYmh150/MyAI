# Financial reconciliation fixture

This fixture is fully synthetic and reproducible. No real bank, customer, or accounting records are included.

- Generator: `generate.py`
- Random seed: `20260601`
- Customers: 500
- Unique invoices: 10,000
- Ledger rows: 10,004 (including duplicate ledger rows)
- Bank rows: 10,010 (including duplicate bank rows)
- Planned exceptions: 23 BANK_ONLY, 17 LEDGER_ONLY, 12 AMOUNT_MISMATCH, 4 DUPLICATE_BANK, 4 DUPLICATE_LEDGER
- Planned normal edge cases: 6 split payments, 5 merged payment groups, 15 alias/no-reference matches, 9 cross-month matches

`inputs/reconciliation_rules.md` defines the matching rules and `exceptions.csv` schema. `expected.json` is written by the deterministic generator from the injected scenarios.
