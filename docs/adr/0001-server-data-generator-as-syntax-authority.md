# ADR 0001: The server's data generator is the syntax authority for Java Edition

Status: accepted (2026-12-12). Exercised on 26.4, which uses the newer `"argument": {"type": …}` node format; both formats are supported.

## Context

Brigadier alone does not know Minecraft's argument types, registries or command set. Wiki
syntax lags releases and mixes versions together. LLM memory is worse.

## Decision

For each Java version, the official server is run with its data generator:

```
java -DbundlerMainClass=net.minecraft.data.Main -jar server.jar --reports
```

The command and registry knowledge comes from its outputs: `commands.json`,
`registries.json` and `blocks.json`. Ids for data-driven registries (biomes, enchantments,
tags) are listed from the vanilla data bundled inside that version's jar.

## Consequences

- Command syntax is exactly the target version's, and adding a new version needs no code.
- Argument types that are new or renamed show up as unknown parser names. They are reported
  as unverified, never guessed.
- The jar is downloaded (and sha1-verified) only on explicit opt-in. It is cached locally and
  never redistributed.
- Some argument contents (SNBT, text components, item components) are not described by the
  reports. These need runtime validation (G6).
