# Backlog

Priority order. Correctness before feature count. Java Edition first.
An item is complete only when it has evidence (tests, logs, or a WORKLOG entry).

## P0: needed before any claim of real-version validation

1. **Run real ingestion for one release.** Example: `minebrain ingest java 26.4 --allow-download`.
   Confirm that `--reports` works with the bundler, collect the parser names from the real
   `commands.json`, and record the self-test output in WORKLOG. *Blocked: waiting for approval
   to download the 64 MB server jar.*
2. **Real-report regression tests.** Ingest at least two releases with known differences
   (for example `1.21.4` and `26.4`). Commit a small corpus of commands with expected
   per-version outcomes under `tests/regression/`. These tests are opt-in through
   `MINEBRAIN_REPORTS_VERSION`.
3. **Add readers for the remaining argument types** that the real report shows, such as
   `minecraft:gamemode`, `objective`, `team`, `color`, `time`, `uuid`, `int_range`,
   `item_slot`, `particle`, `entity_anchor`, `swizzle` and `heightmap`. Derive the value sets
   from the version's own data wherever possible. Until a reader exists, the argument is
   reported as unverified, never as passed.
4. **Settle `@n` availability per version.** Use the ingested official release notes or a
   runtime probe, and store the result as a namespace capability with its source.

## P1: Phase 3, execution harness

5. Docker sandbox: a vanilla server for the exact version, a temporary world, CPU and memory
   limits, no network, a read-only jar mount, automatic cleanup, and the EULA accepted only by
   the user.
6. Controlled execution over RCON, with an allowlist of commands per test and a timeout.
   Implement the `RuntimeBackend` protocol so that G6 works.
7. Behavioural test DSL plus the reference test "change one block's biome; neighbours
   unchanged", with expected values derived per version.
8. Automatic correction loop with a bounded retry count. Every retry goes back through the
   gates.

## P2: Phase 4, agents and brain

9. Provider adapter interface plus Claude, OpenAI, Gemini, Ollama and LM Studio adapters.
   These use documented API keys only.
10. Requirement → acceptance criteria → IR generation. The generator emits `CommandIR`, never
    trusted free text.
11. State-machine orchestration with token and time budgets, and an audit log.
12. Project memory, with validated and generated memories kept apart; export to Markdown.

## P3: Phase 5, datapacks

13. Pack format taken from `version_info` (`pack_version`), and directory layout derived from
    the version's bundled data. The singular and plural folder change is already visible in
    `datapack_index`.
14. Cross-file reference validation, a ZIP export, and load tests in the sandbox.
15. Migration engine built on `KnowledgeStore.open_migration_pair()` and tree diffs.

## P4: Phase 6, platform

16. The remaining REST endpoints, SSE progress, and an MCP server exposing the validation tools.
17. React, TypeScript and Monaco web UI.
18. PostgreSQL + pgvector behind the `KnowledgeStore` API, and Redis jobs.

## P5: Phases 7-8

19. Bedrock: separate ingestion (Microsoft Learn docs, `bedrock-samples`), a separate
    validator, and BDS runtime.
20. Benchmark dataset and metrics: contamination rate, first-pass syntax rate, and the
    others the spec lists. No numbers are published until they are measured.
21. Security audit, dependency scanning, rate limiting, observability (OpenTelemetry).

## Known technical debt

- The selector option keys are a constant documented since 1.13, not derived per version.
- NBT, SNBT, text components and item components are checked for shape only.
- The `datapack_index` tag lookup tries both the singular and plural folder names.
- G3 is a fixed plan, because there is no planner yet.
