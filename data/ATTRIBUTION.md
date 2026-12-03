# Data Attribution and Provenance

## Committed fixtures

- `data/sample/calls.jsonl` and `gold.jsonl` are project-authored synthetic test fixtures.
- They contain no real customer data. The test PAN is a synthetic payment test value used to validate detection and redaction; it must not appear in outputs.
- These fixtures are intended for functional smoke/regression tests, not representative performance or general accuracy claims.

## External data usage

No external dataset is required by `make run`. Add an entry below before using or copying external data.

| Dataset/resource | URL | Accessed date | Version/commit | Licence/terms checked | Split | SHA-256 | Local transform/use | Redistributed? |
|---|---|---|---|---|---|---|---|---|
| [none yet] | | | | | | | | |

Before each external dataset is used, inspect its current official card/release and record the source URL, date, exact version, terms, split, checksum, and transformation. Never assume an earlier note guarantees current access/licence terms.
