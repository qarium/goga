from __future__ import annotations

from pathlib import Path

import click

from ...connect import connect as connect_logic


@click.command()
@click.argument("agents", nargs=-1)
@click.option("--force-overwrite", is_flag=True, default=False, help="Overwrite existing tool and custom skills")
@click.option(
    "--skills",
    "skills",
    multiple=True,
    type=click.Path(path_type=Path),
    help="Custom-skill source directory (repeatable; replaces the recorded set)",
)
@click.pass_context
def connect(
    ctx: click.Context,
    agents: tuple[str, ...],
    force_overwrite: bool = False,
    skills: tuple[Path, ...] = (),
) -> None:
    """Connect goga skills and commands to one or more AI agent configurations.

    Without agents, re-applies the recorded connection to every agent
    registered in ~/.goga/connect.yml.

    \b
    Examples:
      goga connect
      goga connect claude
      goga connect claude codex cursor
      goga connect claude --skills ~/my-skills
      goga connect --skills ~/my-skills --skills ~/more-skills
    """
    agents_arg = list(agents) if agents else None
    skills_arg = list(skills) if skills else None

    exit_code = connect_logic(agents=agents_arg, force_overwrite=force_overwrite, skills=skills_arg)
    ctx.exit(exit_code)
