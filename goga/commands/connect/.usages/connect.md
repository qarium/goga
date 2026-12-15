# CLI Command: connect

## Purpose

CLI wrapper for the connect command. Parses click arguments and delegates business logic to `goga/connect`.

## Syntax

```
goga connect [<agent> ...] [--skills <dir>]... [--force-overwrite]
```

## Arguments

| Argument | Type | Required | Description |
|----------|------|----------|-------------|
| `agents` | tuple[str, ...] | No | Zero or more target AI agents. Omitted — re-apply the connection to every agent registered in `~/.goga/connect.yml` |

## Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `--skills` | repeatable, directory path | () | Custom-skill source directory. Each occurrence takes one directory; the passed set replaces the recorded source list in `~/.goga/connect.yml` |
| `--force-overwrite` | flag | False | Overwrite existing skills when installing from tool packages and custom sources. With no agents it overrides the persisted values of all registered agents |

## Exit code

- 0 — success
- 1 — error: no registered agents when none were passed, invalid `--skills` path (missing or not a directory), unsupported agent, download failure, pipeline installation failure

## Examples

```bash
goga connect claude
goga connect codex
goga connect claude codex cursor opencode qwen
goga connect claude --force-overwrite
# Re-apply the connection to every registered agent (prints the re-sync banner)
goga connect
# Register custom-skill sources (replace semantics) and connect
goga connect claude --skills ~/my-skills --skills ~/team-skills
# Re-apply registered agents and override their persisted force_overwrite
goga connect --force-overwrite
```

## Notes

- A missing or empty registry with no agents passed prints a hint to pass an
  agent explicitly and exits 1 — nothing is installed or purged.
- `--skills` paths are validated by the business logic before any filesystem
  mutation; a relative path is resolved against the current working directory.
