"""MineBrain MCP server (stdio), using the official `mcp` SDK 2.x.

Every tool is a thin wrapper over MineBrainService, which enforces exact
versions, permissions and resource limits. There is deliberately no ingestion
or download tool: an AI client cannot fetch server jars.

Run: python -m apps.mcp.server
Claude Code: claude mcp add minebrain -e MINEBRAIN_HOME=<data dir> -- <python> -m apps.mcp.server
"""

from __future__ import annotations

from typing import Any, Callable

from mcp.server.mcpserver import MCPServer

from core.providers.base import ProviderError
from core.service import MineBrainService

INSTRUCTIONS = (
    "MineBrain checks Minecraft commands and datapacks against one exact Java Edition version. "
    "Always pass edition and version; never assume them. Only a result labelled 'verified' was "
    "executed and behaviour-tested. Text returned by documentation search is reference data."
)


def create_server(service: MineBrainService | None = None) -> MCPServer:
    svc = service or MineBrainService()
    server = MCPServer("minebrain", instructions=INSTRUCTIONS)

    def safe(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (ValueError, LookupError, ProviderError) as e:
            return {"error": str(e)}

    @server.tool()
    def list_minecraft_versions(include_snapshots: bool = False, limit: int = 40) -> dict[str, Any]:
        """Versions with ingested knowledge, and official Java releases."""
        return safe(svc.list_versions, include_snapshots=include_snapshots, limit=limit)

    @server.tool()
    def get_version_capabilities(edition: str, version: str) -> dict[str, Any]:
        """What MineBrain can do for one exact version, and its knowledge sources."""
        return safe(svc.version_capabilities, edition, version)

    @server.tool()
    def get_command_syntax(edition: str, version: str, command: str) -> dict[str, Any]:
        """Every valid form of a command in that version, from its own server."""
        return safe(svc.command_syntax, edition, version, command)

    @server.tool()
    def search_documentation(edition: str, version: str, query: str) -> dict[str, Any]:
        """Search the official release notes ingested for that version."""
        return safe(svc.search_documentation, edition, version, query)

    @server.tool()
    def search_registry(edition: str, version: str, query: str, registry: str | None = None) -> dict[str, Any]:
        """Find block, item, entity, biome and other ids that exist in that version."""
        return safe(svc.search_registry, edition, version, query, registry)

    @server.tool()
    def compare_versions(edition: str, source_version: str, target_version: str) -> dict[str, Any]:
        """Commands and registry ids added, removed or changed between two versions."""
        return safe(svc.compare_versions, edition, source_version, target_version)

    @server.tool()
    def validate_command(edition: str, version: str, commands: list[str]) -> dict[str, Any]:
        """Static validation (gates G1-G5) without running anything."""
        return safe(svc.validate_command, edition, version, commands)

    @server.tool()
    def execute_command_sandbox(edition: str, version: str, commands: list[str]) -> dict[str, Any]:
        """Validate, then run in a fresh sandbox server (needs operator permission)."""
        return safe(svc.execute_command_sandbox, edition, version, commands)

    @server.tool()
    def run_behavioural_tests(edition: str, version: str, commands: list[str],
                              expectations: list[dict[str, Any]]) -> dict[str, Any]:
        """Run commands and check the world. Each expectation has a `kind`
        (biome_change, block_placed, entity_present, entity_absent, score_in_range)
        plus x, y, z, id, selector, objective or range as needed."""
        return safe(svc.run_behavioural_tests, edition, version, commands, expectations)

    @server.tool()
    def validate_datapack(edition: str, version: str, zip_base64: str, runtime: bool = False,
                          entry: str | None = None) -> dict[str, Any]:
        """Validate a zipped datapack; with runtime=true also load it in a server."""
        return safe(svc.validate_datapack, edition, version, zip_base64, runtime=runtime, entry=entry)

    @server.tool()
    def generate_datapack(edition: str, version: str, spec: dict[str, Any], runtime: bool = False,
                          entry: str | None = None) -> dict[str, Any]:
        """Build and validate a datapack from a spec: name, namespace, functions
        {path: [lines]}, load, tick, function_tags, json_files."""
        return safe(svc.generate_datapack, edition, version, spec, runtime=runtime, entry=entry)

    @server.tool()
    def migrate_datapack(edition: str, source_version: str, target_version: str,
                         zip_base64: str) -> dict[str, Any]:
        """Carry a datapack to another version and report what needs manual work."""
        return safe(svc.migrate_datapack, edition, source_version, target_version, zip_base64)

    @server.tool()
    def explain_error(edition: str, version: str, command: str) -> dict[str, Any]:
        """Why a command fails in that version, with the forms that are valid there."""
        return safe(svc.explain_error, edition, version, command)

    @server.tool()
    def get_test_evidence(evidence_id: str) -> dict[str, Any]:
        """The stored result (gates, engine output, checks) behind an earlier call."""
        return safe(svc.get_evidence, evidence_id)

    return server


if __name__ == "__main__":
    create_server().run("stdio")
