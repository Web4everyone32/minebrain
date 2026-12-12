# MineBrain system description

This file describes what exists **now**. Planned work is in [BACKLOG.md](BACKLOG.md).

## Status (2026-12-12)

| Area | State |
|---|---|
| Java version resolution from the official manifest | Implemented and tested offline. Live fetch verified once by hand on 2026-12-12 (latest release 26.4). |
| Knowledge store (namespace-isolated, hashed records, support states) | Implemented and tested. File-backed. PostgreSQL + pgvector are not started. |
| Server-report ingestion (`--reports` data generator) | **Run for java/26.4** on 2026-12-12: 94 commands, 97 registries, 59 argument types, `pack_version` data 129 / resource 104. Both report formats are handled. |
| Release-notes ingestion (Minecraft Feedback / Zendesk API) | Implemented. Tested with a stubbed page. The API endpoint was confirmed live by hand. |
| Command-tree parser + argument readers (Java) | Implemented. Tested against the **real 26.4 reports** (33 regression tests) and synthetic fixtures. All 59 argument types in 26.4 have a reader. Some check only shape or keyword form and report the rest as needing runtime validation. |
| Gates G1-G8 | G1-G5 are implemented. G6/G7 return `not_available` because there is no sandbox yet. G8 returns `not_available` because there is no reviewer agent yet. |
| Command IR + deterministic renderer | Implemented and tested. Nothing generates IR yet. |
| CLI | `versions`, `ingest java`, `ingest release-notes`, `status`, `validate` |
| REST API | `GET /versions`, `GET /versions/{edition}/{version}`, `POST /commands/validate` |
| LLM providers, agents, brain, memory, MCP, web UI, sandbox, datapacks, Bedrock | **Not implemented.** Each of these folders has a README saying so. |

No output from MineBrain is labelled `verified` today: the computed label can be at most
`static_validation_only`.

## Pipeline as built

```
CLI / REST
  -> run_validation()                core/orchestration/validation_pipeline.py
     G1 edition + exact version      VersionRef; namespace must be >= ingested
     G2 knowledge for that namespace JavaKnowledge.load(); authoritative sources only;
                                     state must be >= static_validation_available
     G3 plan                         fixed plan for "validate supplied commands"
     G4 syntax                       CommandTree.parse() over the version's commands.json
     G5 registry / schema            registry ids, block-state properties, tags;
                                     unverifiable content -> inconclusive
     G6/G7 runtime / behaviour       not_available (phase 3)
     G8 independent review           not_available (phase 4)
  -> label: verified | static_validation_only | partially_validated | rejected
```

The label is computed from the gate statuses. No code path lets a caller or a model set it.

## Knowledge layout

`$MINEBRAIN_HOME` (default `./.minebrain`, git-ignored):

```
cache/java_version_manifest_v2.json
cache/jars/<sha1>.jar                     official server jar, never committed
knowledge/java/<version>/state.json       support state + evidence history
knowledge/java/<version>/<kind>.json      payload
knowledge/java/<version>/<kind>.record.json
```

Kinds: `release_metadata`, `commands_tree`, `registries`, `blocks`,
`datapack_index`, `version_info`, `release_notes`.

## Key modules

- `knowledge/versioning/models.py`: `Edition`, `VersionRef`, `KnowledgeRecord`, `SupportState`, `SourceType`
- `knowledge/versioning/manifest.py`: manifest parsing and resolution (ordered by the manifest, never by semver)
- `knowledge/store.py`: namespace-scoped store; `open_migration_pair()` is the only way to read two versions at once
- `knowledge/ingestion/java_server.py`: discover, extract_reports, self_test
- `knowledge/ingestion/changelogs.py`: official release notes
- `knowledge/ingestion/http.py`: allowlisted, size-capped, sha1-checked fetches
- `engine/java/command_tree.py`: Brigadier-rule parser over `commands.json`
- `engine/java/arguments.py`: argument readers keyed by report parser names
- `engine/java/registries.py`: registry, block-state and tag lookups
- `engine/validators/java_static.py`: per-line static validation
- `engine/compiler/ir.py`: command IR and renderer
- `harness/gates/gates.py`: gate model and label computation
