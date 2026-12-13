"""Command line entry point. One command per pipeline stage (docs/04-architecture.md)."""

from typing import Annotated

import typer

from pvsignal import __version__

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"pvsignal {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_show_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    """Drug safety signal detection on the FDA's public adverse event data."""


@app.command()
def info() -> None:
    """Show the version and where the data directory is."""
    typer.echo(f"pvsignal {__version__}")
