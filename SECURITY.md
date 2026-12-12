# Security

## Reporting

Use GitHub private vulnerability reporting on this repository. Do not open a public issue for
a vulnerability.

## Controls in place

| Control | Where |
|---|---|
| Outbound HTTP only to official Minecraft hosts, HTTPS only, redirect target re-checked, size caps | `knowledge/ingestion/http.py` |
| Downloads checked against the official sha1 | `download_verified` |
| Version ids, project names and evidence ids checked against strict patterns; store paths confined | `knowledge/`, `core/memory`, `core/service.py` |
| Content hash re-checked on every load | `VersionKnowledge.load` |
| Gates cannot be overridden; the label is computed | `harness/gates/gates.py` |
| Server-control commands refused, typed or inside datapack functions; packs with macros are not run | `core/policies/commands.py` |
| Datapack archives: path traversal and size limits | `datapacks/model.py` |
| Docker sandbox: no network, dropped capabilities, resource limits, read-only jar (**never run yet**) | `harness/sandbox/server.py` |
| API/MCP refuse the unisolated local sandbox unless the operator opts in; one sandbox at a time | `core/service.py` |
| API: local Host header only, JSON-only writes, body cap, optional bearer token, bounded job queue | `apps/api/main.py` |
| Keys typed in the web UI stay in the tab, travel in a header to the local server, and are not written to jobs, evidence or audit logs; echoed keys are redacted from provider errors | `apps/api/main.py`, `core/providers/` |
| No download tool over MCP; API ingestion needs `allow_download` | `apps/mcp/server.py`, `apps/api/main.py` |
| Model output parsed as data, rendered through the IR, acceptance criteria limited to fixed test types | `core/agents/` |
| LLM call and token budgets, bounded retries, audit log of brain runs | `core/brain/brain.py` |

## Known limits

- **The local backend is not isolation.** A server or datapack runs with your user's rights.
- The API has no users, roles or rate limiting. Do not expose it on a network.
- No dependency scanning in CI. `npm audit` was clean on 2026-12-12 (Monaco is pinned to 0.53.0
  to avoid a DOMPurify advisory); Python dependencies have not been audited.
- No third-party security review.
- Never point MineBrain at a persistent or production Minecraft server.

## Licensing

- MineBrain does not redistribute Minecraft binaries or game data.
- Server jars are downloaded from Mojang's official endpoints into a local cache, and only on
  explicit opt-in (`--allow-download`).
- Running a server (phase 3) requires the user to accept the Minecraft EULA themselves.
