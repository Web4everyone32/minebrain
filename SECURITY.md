# Security

## Reporting

Use GitHub private vulnerability reporting on this repository. Do not open a public issue for
a vulnerability.

## Controls in place (phase 1)

| Control | Where |
|---|---|
| Outbound HTTP only to official Minecraft hosts, HTTPS only, redirect target re-checked, size caps | `knowledge/ingestion/http.py` |
| Downloads checked against the official sha1 from the manifest | `download_verified` |
| Version ids and knowledge kinds checked against strict patterns, and store paths confined to the store root (blocks path traversal) | `knowledge/versioning/models.py`, `knowledge/store.py` |
| Content hash re-checked on every load (tampered payloads are refused) | `VersionKnowledge.load` |
| Cross-version reads only through an explicit migration pair | `KnowledgeStore.open_migration_pair` |
| Gates cannot be overridden, and the label is computed | `harness/gates/gates.py` |
| Release notes stored as untrusted data, never interpreted as instructions | `knowledge/ingestion/changelogs.py` |
| Data generator run in a temporary folder with a timeout, the jar cached outside git | `knowledge/ingestion/java_server.py` |
| Parser backtracking budget (protects against pathological input) | `engine/java/command_tree.py` |

## Not in place yet

The following are planned (see BACKLOG):
- sandbox isolation
- rate limiting
- authentication on the API
- audit log
- dependency scanning in CI
- archive-extraction protection for uploaded datapacks

Until these exist:
- Do not expose the API on a public network.
- Do not point MineBrain at a persistent or production Minecraft server.

## Licensing

- MineBrain does not redistribute Minecraft binaries or game data.
- Server jars are downloaded from Mojang's official endpoints into a local cache, and only on
  explicit opt-in (`--allow-download`).
- Running a server (phase 3) requires the user to accept the Minecraft EULA themselves.
