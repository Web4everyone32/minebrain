# ADR 0005: Test fixtures are never authoritative

Status: accepted (2026-12-12).

## Decision

The synthetic report fixtures under `tests/fixtures/` are hand-built in the real report
formats. They carry `SourceType.TEST_FIXTURE`. G2 rejects them unless the caller passes
`allow_test_fixtures=True`, which only tests do. The trimmed manifest fixture is a real copy,
labelled as such.
