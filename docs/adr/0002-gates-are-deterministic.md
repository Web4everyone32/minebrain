# ADR 0002: Gates are deterministic, and the result label is computed

Status: accepted (2026-12-12).

## Decision

- Gates G1-G8 are evaluated by harness code, in order. The first `failed` gate stops the
  pipeline, and every later gate is marked `not_run`.
- The label (`verified`, `static_validation_only`, `partially_validated` or `rejected`) is
  derived from the gate statuses. No API takes a label or an override.
- An argument that cannot be checked statically makes G5 `inconclusive`, never `passed`.
- While no runtime exists, G6 and G7 return `not_available`.

## Consequences

- An LLM can propose commands but cannot certify them.
- Today the best possible label is `static_validation_only`.
