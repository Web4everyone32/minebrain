# ADR 0004: A file-backed knowledge store comes before PostgreSQL and pgvector

Status: accepted (2026-12-12).

## Decision

Phase 1 stores namespaced JSON payloads plus their records under `$MINEBRAIN_HOME`. The
`KnowledgeStore` and `VersionKnowledge` API, which is namespace-scoped and hash-checked, is
the contract. PostgreSQL and pgvector will implement the same contract when semantic
retrieval is added. Semantic search will always filter by namespace first.

## Consequences

No services are needed to develop or test. There is no semantic search yet.
