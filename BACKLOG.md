# Backlog

Priority order. Correctness before feature count. Java Edition first.
An item is complete only when it has evidence (tests, logs, or a WORKLOG entry).

## P0: needed before any claim of real-version validation

1. ~~Run real ingestion for one release.~~ Done for 26.4 (see WORKLOG, 2026-12-12).
2. **Second real version for cross-version regression.** Ingest an older release (for
   example `1.21.4`, Java 21, ~57 MB jar) and check that the legacy report format
   (`parser`/`properties`) parses. Then assert per-version differences, such as the
   configured-feature folder rename. The 26.4 corpus is in `tests/regression/`.
3. **Value sets for keyword arguments.** `gamemode`, `heightmap`, `entity_anchor`, `team_color`,
   `scoreboard_slot`, `template_*` and `swing_animation` are read as one keyword and reported
   as unverified. Their allowed values are not in the reports, so derive them at runtime (G6)
   or by probing the server.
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
