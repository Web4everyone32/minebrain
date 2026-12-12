# CLAUDE.md

Follow [AGENTS.md](AGENTS.md). Project state: [SYSTEM.md](SYSTEM.md). Plan: [BACKLOG.md](BACKLOG.md).

## Commands

```powershell
uv venv --python 3.13 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m apps.cli.main versions
.venv/Scripts/python -m apps.cli.main validate --edition java --version 26.4 "give @a diamond"
.venv/Scripts/python -m uvicorn apps.api.main:app --reload
```

## Conventions

- Python 3.12 or later, standard library first. Core code uses dataclasses, and pydantic is
  used only at the API edge.
- The top-level packages follow the spec layout: `apps`, `core`, `knowledge`, `engine`,
  `harness`, `datapacks`.
- Unit tests must run offline. Network and real-report tests are opt-in through markers.
