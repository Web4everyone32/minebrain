# ADR 0003: Version identity and order come from the official manifest

Status: accepted (2026-12-12).

## Context

Java release ids now include both `26.x` and `1.21.x`, so string order and naive semver are
both wrong.

## Decision

- A `VersionRef` is an exact id. Aliases are refused.
- `latest-release` and `latest-snapshot` are resolved explicitly from the manifest's `latest`
  field.
- Ordering uses manifest position, which is consistent with `releaseTime`.
