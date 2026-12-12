# MineBrain system description

This file describes what exists **now**. Planned work is in [BACKLOG.md](BACKLOG.md).

## Status (2026-12-12)

| Area | State |
|---|---|
| Versions ingested | java/26.4 (current report format) and java/1.21.4 (legacy format). |
| Static validation (G1-G5) | Implemented; regression-tested against the real reports of both versions. |
| Sandbox + runtime (G6) | Implemented. **Local backend** (host JVM, temp directory) exercised on 26.4 and 1.21.4. The **Docker backend is written but has never run**: Docker Desktop was not running. |
| Behaviour tests (G7), reviewer (G8) | Implemented. A command or datapack can be labelled `verified`. |
| LLM providers | Claude (official SDK), OpenAI, LM Studio, Ollama, Gemini adapters. **None has called a live model**: no API credential was available. The Claude adapter is tested against a fake client only. |
| Agents, brain, project memory | Implemented. The retry loop was exercised on real 26.4 with a scripted stand-in for the model. |
| Datapacks | Generate, validate, load-test, behaviour-test, ZIP export, migrate. Run end to end on 26.4 and 1.21.4. |
| CLI | `versions`, `ingest`, `status`, `validate`, `generate`, `datapack`, `memory`, `eula` |
| REST API | All endpoints in the spec, plus command syntax, compare and evidence. Jobs with SSE progress. |
| MCP server | 14 tools over stdio (official `mcp` SDK 2.x). Exercised once with a real stdio client. |
| Web UI | React + TypeScript + Monaco: workspace, datapacks, knowledge, activity, projects. Exercised in a browser against 26.4 and 1.21.4. Not built: git history, past conversations, runtime log stream, file editing of packs. |
| PostgreSQL, Redis, OpenTelemetry, Docker Compose, Bedrock | **Not implemented.** |

Observed version differences that matter:
- 26.4 requires `min_format`/`max_format` in `pack.mcmeta` (`pack_format` above 81 logs an error);
  1.21.4 uses `pack_format` 61.
- A datapack with an invalid recipe **stops the 26.4 server from starting**; 1.21.4 logs a parse
  error and carries on.
- The same single-cell `fillbiome` passes the biome behaviour test on 26.4 and fails it on 1.21.4.

## Pipeline as built

```
CLI / REST / brain
  -> run_validation()                core/orchestration/validation_pipeline.py
     G1 edition + exact version      VersionRef; namespace must be >= ingested
     G2 knowledge for that namespace authoritative sources only, self-test passed
     G3 plan                         acceptance probes must parse for this version
     G4 syntax                       CommandTree.parse() over the version's commands.json
     G5 registry / schema            unverifiable content -> inconclusive
     G6 runtime execution            fresh server; engine scoreboard result per command
     G7 behavioural acceptance       world checks before and after, fresh server
     G8 independent review           re-derives every claim from raw evidence
  -> label: verified | static_validation_only | partially_validated | rejected
```

`core/service.py` is the one layer behind REST and MCP; it enforces sandbox permission and limits.
Datapacks follow the same gates in `datapacks/validation/validate.py`. The label is computed
from gate statuses; no caller or model can set it. `core/policies/commands.py` refuses
server-control commands, both typed directly and inside datapack functions.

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
