# Worklog

## 2026-12-12: Phase 1 foundation and Phase 2 start

**Environment found.** The repository was empty (GitHub `Web4everyone32/minebrain`, no commits).
- Python 3.13 runs in `.venv` through uv. The system default is 3.11, which is below the
  required 3.12.
- Java 25.0.1 is installed. Docker is installed, but the daemon was not running.

**Authoritative sources checked, live:**
- `https://piston-meta.mojang.com/mc/game/version_manifest_v2.json`:
  - 932 versions; latest release `26.4` (2026-12-08); latest snapshot `26.4.1-rc-1`.
  - The release list mixes `26.x` and `1.21.x` ids, which confirms that ordering must come
    from the manifest and not from semver.
- Per-version JSON for 26.4:
  - `javaVersion.majorVersion = 25`.
  - Server jar is 64,185,881 bytes, sha1 `61082a6d…`.
- Per-version JSON for 1.21.4: Java 21; server jar 56,880,250 bytes.
- Release notes:
  - The section page `https://feedback.minecraft.net/hc/en-us/sections/360001186971-Release-Changelogs`
    returns HTTP 403 to automated clients.
  - The Zendesk API `…/api/v2/help_center/en-us/sections/360001186971/articles.json` returns
    HTTP 200 with 277 articles.
  - The newest article is "Minecraft Java Edition - 26.4".

**Built:**
- Version models and manifest resolver.
- The namespace-isolated knowledge store, which keeps support states and their evidence.
- Allowlisted HTTP.
- Server-report ingestion. *Unexercised*: the jar has not been downloaded.
- Release-notes ingestion.
- The Brigadier-rule command-tree parser, with argument readers and registry, block-state
  and tag checks.
- Gates G1-G8, with the label computed rather than supplied.
- Command IR and renderer, the CLI, and three API endpoints.

**Evidence:** `pytest`: 70 passed; after the G8 fix, the count is unchanged and the G8 assertion was added (offline; synthetic fixtures plus a trimmed copy of the real
manifest).

**Not verified:**
- The parser has not run against a real `commands.json`.
- The jar data-generator invocation has not been run.
- No runtime execution exists.

**Next:** BACKLOG P0 items 1-4.

## 2026-12-12: First real ingestion (java/26.4)

The user approved the server jar download.
`minebrain ingest java 26.4 --allow-download` did the following:
- Downloaded the 64,185,881-byte jar and checked it against sha1 `61082a6d…`.
- Ran the data generator, which took about 15 seconds.
- Stored `commands_tree`, `registries`, `blocks`, `datapack_index` (8,768 vanilla data files)
  and `version_info` (`pack_version` data 129.0, resource 104.0; protocol 778).

**Real data exposed two bugs:**
1. 26.4 uses a different report format:
   - Argument nodes are `"argument": {"type": "minecraft:integer", …}`, not
     `parser`/`properties`.
   - Entity properties are `players_only`/`single_result`, and score holders use `multiple`.
   - The primitive types are `minecraft:*`, not `brigadier:*`.
   - The first self-test still **passed with 0 parsers**. Commands would have come out as
     inconclusive, not wrongly passed, but the self-test now fails when any argument node
     has no parser, and demotes the namespace.
   - A format adapter (`normalize_argument`) handles both formats.
2. Configured features live in `worldgen/feature` in 26.4. The static registry was renamed to
   `worldgen/feature_type`. Feature ids are now checked against whichever candidate folder
   this version's own data contains.

**Coverage:** all 59 argument types in 26.4 have a reader. Keyword and SNBT-like types check
shape only and are reported as needing runtime validation.

**Evidence:**
- `pytest`: 105 passed, including 33 regression tests against the real 26.4 data.
- The data catches Bedrock-only `testfor`, removed `replaceitem`, the pre-1.13 `effect`
  syntax, unknown entities and biomes, and invalid block-state values.
- `fillbiome ~ ~ ~ ~ ~ ~ minecraft:cherry_grove` reaches `static_validation_only`.

**Still not verified:**
- No runtime execution.
- The legacy report format has not been checked against a real older version.
- No independent reviewer.

## 2026-12-12: Runtime, AI layer and datapacks

- The user accepted the Minecraft EULA; acceptance is recorded in the local data directory.
- Ingested java/1.21.4 (84 commands, 51 argument types, legacy report format).
- Sandbox runtime, engine-scored execution, behaviour tests and reviewer. The reference test
  (one biome cell changed, neighbours unchanged) is `verified` on 26.4; a too-wide fill fails
  G7; the same correct command fails on 1.21.4.
- Providers, retrieval, agents, brain and memory. No live model call has been made.
- Datapacks end to end on both versions. A missing function `return` had made a working
  `function` call look unparsed; fixed, then tightened so an echoed parse error cannot fake it.
- Datapack function lines now pass the same command policy as typed commands.

**Evidence:** `pytest` 155 passed, 4 skipped (the opt-in runtime tests, which passed 4/4 with
the local backend earlier the same day).


## 2026-12-12: Platform

- Service layer, REST API with jobs and SSE, MCP server, web UI.
- Real checks: `/tests/run` returned `verified` on 26.4; a stdio MCP client listed 14 tools and
  got an explanation for `testfor`; in the browser the biome test returned `verified` on 26.4 and
  a datapack load-tested as `partially_validated` on 1.21.4.
- Fixed: results that had run without a behaviour test were labelled `static_validation_only`.
- `pytest`: 167 passed, 4 skipped.
- Not done: Docker backend (daemon not running), live model calls, push (token scope).

Pushed to GitHub; the first CI run (test and web jobs) passed.

## 2026-12-12: UI pass

- Fixed: unlayered button styles overrode utility classes, so the active tab looked like the others.
- Added version prompt, plain-language verdicts, gate list, elapsed time, narrow-screen layout.
- Checked in the browser against 26.4 and 1.21.4: inline error, biome test `verified`, compare, stored evidence, datapack build.

## 2026-12-12: Provider keys in the UI

- OpenAI, Gemini and Claude keys can be entered under Settings and are used per request, not stored.
- Tested with fake keys and stand-in models only: no live OpenAI or Gemini call has been made.
