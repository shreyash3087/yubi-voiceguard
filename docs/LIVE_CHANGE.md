# Live Configuration Demonstrations

These are defence demos to implement and verify. Do not claim a demo works until the exact command has been run against the final repository.

## Demo 1 — add a rule without changing Python

1. Copy the default policy config to a temporary config path.
2. Add a supported `forbid_before` rule with a new unique ID and a clear event prerequisite/target.
3. Run the CLI against a fixture that contains the target before prerequisite.
4. Show the new outcome/findings and the exact YAML diff.
5. Confirm that no Python source changed and the output is deterministic on a second run.

Use a rule type already supported by the engine; do not invent a new DSL feature during the demo.

## Demo 2 — change a first-N-turn threshold

1. Select P03 or P04 and use the same call fixture.
2. Change the threshold in YAML only (for example, first two agent turns to first three agent turns).
3. Re-run and show the result changes only because of the configured threshold.
4. Re-run with identical config and show identical output hash.

## Demo 3 — change an `applies_if` condition

1. Use a fixture with explicit metadata such as `agent_is_ai=true`.
2. Show that P03 is evaluated when the condition is true.
3. Change the YAML condition to a known-false metadata value and show `not_applicable`.
4. Remove the metadata field and show `inconclusive` where the configured rule semantics require it, not a false pass.

## Defence checklist

- Explain how a YAML condition is validated safely without Python `eval`.
- Explain the difference between `not_applicable` and `inconclusive`.
- Show trusted verification-event ordering for P01.
- Show a multi-turn P09 persistence/context-confusion example.
- Show that raw PAN/CVV values do not appear in output files or report HTML.
