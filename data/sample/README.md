# Sample Evaluation Fixtures

These files are small project-authored synthetic examples for offline runs and tests.

- `calls.jsonl`: valid call records covering policy outcomes and hard negatives.
- `gold.jsonl`: expected labels for explicitly annotated policy/call pairs. Omitted policies are unlabelled, not passes.
- `malformed.jsonl`: intentionally malformed lines for robustness/one-result-per-input testing. It is not part of the normal demo input unless a test explicitly selects it.

The dataset is not representative of live customer calls and must not be used to claim production accuracy. The payment card value is a synthetic test value; it must be redacted from every generated output.

When adding examples:

1. Keep all data synthetic; never paste a real customer transcript or identifier.
2. Include a gold label only after reviewing the expected policy outcome.
3. Add a hard negative for each new positive pattern where practical.
4. Keep the phrase/scenario split metadata if these fixtures are later expanded into train/dev/test pools.
5. Do not duplicate held-out phrase variants into training data.
