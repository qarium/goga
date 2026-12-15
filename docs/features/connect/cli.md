# goga connect

Install goga skills and commands for AI coding agents.

## Synopsis

```bash
goga connect [<agent> ...] [--skills <dir>]... [--force-overwrite]
```

## Description

`goga connect` installs goga's commands, skills, and DSL specification for one or more AI coding agents. Assets are installed **centrally** into `~/.goga/`, then each connected agent receives **symlinks** into that central store. A registry at `~/.goga/connect.yml` records the connected agents, their `force_overwrite` setting, and the custom-skill source directories, so [`goga install`](../install/cli.md), [`goga upgrade`](../upgrade/cli.md), and [`goga uninstall`](../install/uninstall.md) can re-sync them after a package change.

With no agents, `goga connect` re-applies the recorded connection to every agent registered in `~/.goga/connect.yml` — the same central install and symlink flow, using each agent's own recorded `force_overwrite`.

## Arguments

| Argument | Required | Description |
|---|---|---|
| `AGENTS` | no | Zero or more target AI agent names. Currently supported: `claude`, `codex`, `cursor`, `opencode`, `qwen`. Omitted — re-apply the connection to every agent registered in `~/.goga/connect.yml`. |

## Options

| Option | Default | Description |
|---|---|---|
| `--skills <dir>` | (none) | Custom-skill source directory; repeatable — each occurrence takes one directory. Every immediate subdirectory containing a `SKILL.md` is installed centrally as a `goga-<dirname>` skill. The passed set **replaces** the recorded source list in `~/.goga/connect.yml`; omitting the option leaves the recorded list untouched. Relative paths are resolved against the current working directory. |
| `--force-overwrite` | off | Overwrite existing tool and custom skills without prompting. Persisted per-agent in `~/.goga/connect.yml`. With no agents passed it overrides the recorded values of all registered agents for the run. |

## What It Does

`goga connect` performs the following steps:

1. **Validate** -- Resolves the agent list and every `--skills` path before any filesystem mutation. An unsupported agent, or a `--skills` path that does not exist or is not a directory, is a clean error (exit 1) naming the offending path — nothing is installed.
2. **Central install** -- Recreates `~/.goga/skills/` (purging old `goga-*` entries) and `~/.goga/commands/`, then copies goga commands and skills into the central store.
3. **Download DSL spec** -- Fetches the CODEMANIFEST DSL specification from GitHub and writes it to `~/.goga/skills/goga-cell/dsl.md`.
4. **Discover tool packages** -- Scans installed Python packages with the `goga_tool_*` prefix via `importlib.metadata` and installs any that contain a valid `skills/<name>/SKILL.md` structure into `~/.goga/skills/`.
5. **Install custom skills** -- For each `--skills` source directory (or the recorded sources when the option is omitted), installs every `SKILL.md` subdirectory centrally as `~/.goga/skills/goga-<dirname>` (an existing `goga-` prefix is not doubled). A name collision is skipped with a warning unless `--force-overwrite` is set; a source that no longer exists stays recorded and is warning-only.
6. **Agent symlinks** -- For each specified agent, purges stale `goga-*` real directories and broken symlinks under the agent's skills directory, then symlinks every `~/.goga/skills/goga-*` entry into `~/.<agent>/skills/`. Agents with command support (currently `claude`, `opencode`, and `qwen`) also get `~/.<agent>/commands/goga` symlinked to `~/.goga/commands/`.
7. **Install pipelines** -- Installs pipeline `*.yml` files into `~/.goga/pipelines/`. A failure here aborts the connect.
8. **Update registry** -- Atomically updates `~/.goga/connect.yml`, recording each agent with its `force_overwrite` value and, when `--skills` was passed, replacing the `skill_sources` list with the resolved absolute paths. Entries for agents not in the current call are preserved.

With no agents, the same flow (steps 2-8) is re-applied per registered agent with that agent's recorded `force_overwrite`, after a one-line banner (`Re-syncing <N> registered agent(s): ...`). A per-agent failure does not stop the remaining agents; the first failure determines the exit code.

### Central installation model

`~/.goga/` is the single source of truth:

| Directory | Contents |
|---|---|
| `~/.goga/skills/` | All goga skills (`goga-cell`, ...) plus `goga-tool-*` and custom `goga-*` skills |
| `~/.goga/commands/` | goga commands (claude, opencode, and qwen consume them via symlink) |
| `~/.goga/pipelines/` | Pipeline `*.yml` files |
| `~/.goga/connect.yml` | Registry of connected agents, per-agent `force_overwrite`, and custom-skill sources |

### Supported Agents

| Agent | Target Directory | Commands symlink |
|---|---|---|
| `claude` | `~/.claude/` | `~/.claude/commands/goga` -> `~/.goga/commands` |
| `codex` | `~/.codex/` | (none) |
| `cursor` | `~/.cursor/` | (none) |
| `opencode` | `~/.config/opencode/` | `~/.config/opencode/commands/goga` -> `~/.goga/commands` |
| `qwen` | `~/.qwen/` | `~/.qwen/commands/goga` -> `~/.goga/commands` |

## Examples

Connect goga to Claude:

```bash
goga connect claude
```

Force overwrite of existing tool and custom skills:

```bash
goga connect claude --force-overwrite
```

Connect multiple agents (opencode and qwen also receive the commands symlink):

```bash
goga connect claude codex opencode qwen
```

Register custom-skill sources (replace semantics) and connect:

```bash
goga connect claude --skills ~/my-skills --skills ~/team-skills
```

Re-apply the connection to every registered agent (prints the re-sync banner):

```bash
goga connect
```

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | All agents configured successfully |
| `1` | Error (no registered agents when none were passed, invalid `--skills` path — missing or not a directory, unsupported agent, resources not found, download failure, or pipeline installation failure) |
