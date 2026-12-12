# Knowledge sources

| Source | Type | Used for | Status |
|---|---|---|---|
| https://piston-meta.mojang.com/mc/game/version_manifest_v2.json | official | version list, order, per-version JSON urls | live-checked 2026-12-12 |
| per-version JSON (piston-meta) | official | release type and time, Java requirement, server download and sha1 | live-checked |
| server jar `--reports` (piston-data) | official, generated locally | commands.json, registries.json, blocks.json | run for 26.4 on 2026-12-12 |
| vanilla data inside the server jar | official | data-driven registry ids, tags, `version.json` pack formats | run for 26.4 on 2026-12-12 |
| https://feedback.minecraft.net/hc/en-us/sections/360001186971-Release-Changelogs (Zendesk API) | official | release notes per version | API live-checked; HTML page returns 403 to bots |
| Microsoft Learn Bedrock docs | official | Bedrock (phase 7) | not started |

Community-documented assumptions currently in code. They are labelled in the code and listed
under technical debt in BACKLOG.md:
- the Java selector variables `@p`, `@a`, `@r`, `@s` and `@e`
- the selector option names (stable since the 1.13 command rewrite)
- `@n`, which is treated as version-dependent and reported as unverified
