# MineBrain

MineBrain is a version-aware development platform for Minecraft Java Edition. It checks commands
and datapacks against **the target version's own data and server**, so a command is only called
good when that version of the game agrees.

An AI model can propose commands. The game decides whether they are right.

> **Status: early.** Tested on Java 26.4 and 1.21.4. No live AI model has been called yet, the
> Docker sandbox has never run (only the unisolated local backend has), and Bedrock is not
> implemented. See [SYSTEM.md](SYSTEM.md) and [BACKLOG.md](BACKLOG.md).

## What you can do

- **Check commands** for an exact version, with errors underlined as you type.
- **Run them in that version's server** and test what actually changed in the world.
- **Build datapacks** from a JSON spec, load-test them, export a ZIP and migrate between versions.
- **Search and compare versions:** commands, syntax and IDs.
- **Generate commands with AI** (Claude, ChatGPT, Gemini, Ollama or LM Studio).
- **Use it from** a web UI, the command line, a REST API or an MCP client.

## What the result labels mean

| Label | Meaning |
|---|---|
| `verified` | Ran in that version's server, passed its behaviour test and was re-checked |
| `partially_validated` | Parsed or ran, but not everything was proven |
| `static_validation_only` | Valid for the version's syntax and registries; nothing was run |
| `rejected` | A check failed |

## Quick start

You need:

- Python 3.12 or later and [uv](https://docs.astral.sh/uv/)
- Node 22, for the web UI
- Java 25 for Minecraft 26.4, or Java 21 for 1.21.4

```powershell
uv venv --python 3.13 .venv
```

```powershell
uv pip install --python .venv/Scripts/python.exe -e ".[dev,claude,mcp]"
```

Download a game version. This fetches the official server jar (about 64 MB) from Mojang into
`.minebrain/cache`:

```powershell
.venv/Scripts/python -m apps.cli.main ingest java 26.4 --allow-download
```

Build the web UI and start it:

```powershell
npm --prefix apps/web ci
```

```powershell
npm --prefix apps/web run build
```

```powershell
.venv/Scripts/python -m uvicorn apps.api.main:app
```

Open http://127.0.0.1:8000/ and **choose a version**. MineBrain never picks one for you.

On macOS or Linux, use `.venv/bin/python`.

## Running commands in a real server

Read the [Minecraft EULA](https://aka.ms/MinecraftEULA) and record your acceptance if you agree:

```powershell
.venv/Scripts/python -m apps.cli.main eula accept
```

With Docker running, the server is meant to run isolated in a container (not yet tested).
Without Docker it runs directly on your machine in a temporary folder. **That is not isolation:**
only run commands and datapacks you trust.

The command line uses the local server automatically. The web UI, API and MCP server refuse to
unless you opt in before starting them:

```powershell
$env:MINEBRAIN_ALLOW_LOCAL_SANDBOX = "1"
```

## AI generation

Each provider needs its own credential:

| Provider | Credential | Model name |
|---|---|---|
| Claude | `ant auth login`, or `ANTHROPIC_API_KEY` | Optional |
| ChatGPT (OpenAI) | `OPENAI_API_KEY` | Required |
| Gemini | `GEMINI_API_KEY` | Required |
| Ollama, LM Studio | None; the model runs locally | Required |

Set the variable before starting the server, or paste a Claude, OpenAI or Gemini key under
**Settings** in the web UI. A key typed there stays in that browser tab and is not saved to disk.
A ChatGPT or Gemini app subscription is not an API key.

So far this has only been tested with stand-in models. Generation produces commands, not whole
datapacks.

## Command line

Check a command:

```powershell
.venv/Scripts/python -m apps.cli.main validate --edition java --version 26.4 "execute as @a run say hi"
```

Run it and test the result:

```powershell
.venv/Scripts/python -m apps.cli.main validate --edition java --version 26.4 --runtime --expect-block 0 -55 0 minecraft:stone "setblock 0 -55 0 minecraft:stone"
```

Generate from a description:

```powershell
.venv/Scripts/python -m apps.cli.main generate --edition java --version 26.4 --runtime "put a gold block at 0 -55 0"
```

Build, check and migrate a datapack:

```powershell
.venv/Scripts/python -m apps.cli.main datapack build spec.json --edition java --version 26.4 --out pack.zip
```

```powershell
.venv/Scripts/python -m apps.cli.main datapack validate pack.zip --edition java --version 26.4 --runtime
```

```powershell
.venv/Scripts/python -m apps.cli.main datapack migrate pack.zip --edition java --from-version 1.21.4 --version 26.4
```

## MCP server

From the repository folder:

```powershell
claude mcp add minebrain -e MINEBRAIN_HOME="$PWD/.minebrain" -- "$PWD/.venv/Scripts/python.exe" -m apps.mcp.server
```

Other MCP clients can use the same stdio command. It has been tested with a Python MCP client,
not yet through Claude Code.

## How it avoids version mixing

- Every piece of knowledge lives in exactly one namespace, such as `java/26.4`.
- Versions come from Mojang's official manifest, ordered by the manifest itself.
- The command tree and registries for a version are generated by that version's official server.
- Every command passes gates G1-G8. No caller or model can override a failed gate.

## Security

The API is built for one local user: keep it on `127.0.0.1`. Set `MINEBRAIN_API_TOKEN` to require
a token. See [SECURITY.md](SECURITY.md) for the controls and their limits.

## Development

`pytest` runs offline:

```powershell
.venv/Scripts/python -m pytest -q
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for opt-in server tests and the project's rules.

## License

Apache-2.0. Minecraft is a trademark of Mojang AB. This project is not affiliated with Mojang or
Microsoft.
