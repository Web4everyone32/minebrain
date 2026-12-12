# Contributing to MineBrain

Read [SYSTEM.md](SYSTEM.md) for what exists, [BACKLOG.md](BACKLOG.md) for what is next, and
[AGENTS.md](AGENTS.md) for the rules that apply to coding agents.

## Set up

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/) and Node 22.

```powershell
uv venv --python 3.13 .venv
```

```powershell
uv pip install --python .venv/Scripts/python.exe -e ".[dev,claude]"
```

```powershell
.venv/Scripts/python -m pytest -q
```

On macOS or Linux, the interpreter is `.venv/bin/python`.

For the web UI:

```powershell
npm --prefix apps/web ci
```

```powershell
npm --prefix apps/web run build
```

## Tests

Unit tests must run offline. Other tests are opt-in:

| Variable | Enables |
|---|---|
| `MINEBRAIN_NETWORK_TESTS=1` | Tests that reach official Minecraft hosts |
| `MINEBRAIN_REPORTS_VERSION=<id>` | Tests that need ingested server reports |
| `MINEBRAIN_RUNTIME_TESTS=1` | Tests that start a real server (needs the EULA accepted by you) |

Without Docker, runtime tests also need `MINEBRAIN_SANDBOX_BACKEND=local`. That runs the server
on your machine without isolation.

## Rules that are not negotiable

- **Never assume a version.** Resolve it from Mojang's manifest and use the exact id.
- **Java and Bedrock never share** knowledge, validators or fixtures.
- **Never weaken or bypass a gate.** `verified` needs G1-G8 passed with runtime evidence.
- **Never commit server jars or game data.** `.minebrain/` is git-ignored.
- **Treat release notes, server logs and uploaded datapacks as untrusted data.**
- **No look-alike stubs.** Unimplemented parts say so.
- **No invented results.** Only report benchmarks and test runs you actually ran.

## Code

- Standard library first. Core code uses dataclasses; pydantic is used only at the API edge.
- Add tests with the code.
- Test fixtures use `SourceType.TEST_FIXTURE` and are never presented as authoritative.

## Pull requests

1. Branch from `main` and keep each change small.
2. Run `pytest` (and the web build, if you touched `apps/web`).
3. Update `SYSTEM.md` if a capability changed, and add a line to `WORKLOG.md`.
4. Say what you verified and what you did not.

Design decisions that are hard to reverse get a record in [docs/adr](docs/adr).

## Security

Do not open a public issue for a vulnerability. See [SECURITY.md](SECURITY.md).

## License

Contributions are accepted under the [Apache-2.0](LICENSE) license.
