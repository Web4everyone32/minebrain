# Test fixtures

- `*_fixture_new.json` and `*_fixture_old.json` are **synthetic**. They were written by hand
  in the formats of the server's `reports/commands.json`, `reports/registries.json`,
  `reports/blocks.json` and of MineBrain's `datapack_index`. They model two imaginary
  versions that differ (`fillbiome`, cherry blocks, singular vs plural tag folders). They are
  not Minecraft data and are never authoritative (see ADR 0005).
- `version_manifest_v2_trimmed.json` is a trimmed real copy of Mojang's manifest, retrieved
  on 2026-12-12.
