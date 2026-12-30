# Contract review fixture

This fixture is fully synthetic and reproducible. All companies, contracts, amounts, and policy text are fictional.

- Generator: `generate.py`
- Supplier A: prepayment is 50% in the original contract but the valid `supplement.docx` changes it to 20%; other terms satisfy policy.
- Supplier B: warranty is 6 months, below the 12-month policy minimum.
- Supplier C: delivery date is not fixed ("另行通知"), and payment term is 15 days, below the 30-day policy minimum.
- Policy rules live in `inputs/procurement_policy.md`.
- `expected.json` holds the 15 expected review rows and the 3 expected violations.

The generated input set contains about 50,000 characters across the policy, template, three supplier contracts, and supplement.
