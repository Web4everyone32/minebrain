from __future__ import annotations

from datapacks.generator.build import DatapackSpec, build
from datapacks.validation.validate import scan
from engine.validators.java_static import JavaKnowledge
from harness.execution.runtime import MinecraftRuntime, ran_function
from harness.sandbox.server import CommandOutput
from knowledge.versioning.models import Edition, VersionRef
from tests.unit.test_datapacks import NEW


class EchoingServer:
    """Mimics the engine: a parse error echoes the input, the score stays -1."""

    backend = "fake"

    def console(self, command):
        if command.startswith("scoreboard players get"):
            return CommandOutput(command, ["System chat: #mb has -1 [mb_ok]"])
        if command.startswith("execute store"):
            typed = command.split(" run ", 1)[1]
            return CommandOutput(command, ["System chat: Incorrect argument for command",
                                           f"System chat: ...mb_ok run {typed}<--[HERE]"])
        return CommandOutput(command, [])


def test_echoed_text_cannot_fake_a_function_success():
    rt = MinecraftRuntime(EchoingServer())
    for command in ("givee Running function x", "function demo:x Running function demo:x"):
        assert rt.run(command).status == "not_parsed", command


def test_ran_function_needs_the_exact_engine_line():
    assert ran_function("function demo:a", ["System chat: Running function demo:a"])
    assert ran_function("function a", ["System chat: Running function minecraft:a"])
    assert not ran_function("function demo:a", ["System chat: Running function demo:ab"])
    assert not ran_function("function demo:a", ["System chat: ...run function demo:a<--[HERE]"])
    assert not ran_function("say Running function demo:a", ["System chat: Running function demo:a"])


def test_datapack_functions_obey_the_command_policy(store):
    knowledge = JavaKnowledge.load(store.version(VersionRef(Edition.JAVA, "fixture-new")))
    spec = DatapackSpec(name="p", namespace="demo", load=["go"],
                        functions={"go": ["stop", "execute as @a run op @s", "$ban $(name)"]})
    _, syntax, _ = scan(build(spec, NEW), NEW, knowledge)
    blocked = [i for i in syntax if i.severity == "error" and "policy" in i.message]
    assert [i.line for i in blocked] == [1, 2, 3]
