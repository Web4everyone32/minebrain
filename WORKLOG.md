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
