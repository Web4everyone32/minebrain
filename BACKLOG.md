# Backlog

Priority order. Correctness before feature count. Java Edition first.
An item is complete only when it has evidence (tests, logs, or a WORKLOG entry).

## Done (evidence in WORKLOG)

Java 26.4 and 1.21.4 ingestion; sandbox runtime, behaviour tests and reviewer; provider
adapters, agents, brain and project memory; datapack generation, validation and migration.

## Next

1. Run the Docker sandbox backend (needs Docker Desktop running and its terms accepted).
2. Exercise a real LLM provider (needs a credential) and record results.
3. Push to GitHub (the token needs the `workflow` scope for `.github/workflows/ci.yml`).

## Later

4. Web UI: git history, past conversations, live runtime log, editing pack files in place.
5. Value sets for keyword arguments (`gamemode`, `heightmap`, `entity_anchor`, ...) and
   per-version `@n` availability, derived at runtime.
6. Behaviour-test types for triggers, cleanup and repeated execution.
7. PostgreSQL + pgvector behind `KnowledgeStore`, Redis-backed jobs, OpenTelemetry.
8. Bedrock: separate ingestion, validator and BDS runtime.
9. Benchmark dataset and metrics. No numbers are published until measured.
10. Security audit and dependency scanning.

## Known technical debt

- The selector option keys are a constant documented since 1.13, not derived per version.
- NBT, SNBT, text components and item components are checked for shape only.
- The `datapack_index` tag lookup tries both the singular and plural folder names.
- G3 is a fixed plan, because there is no planner yet.
