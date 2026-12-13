"""Interfejs wiersza poleceń Cortex. Komendy pojawią się w etapie 1 (zadanie 1.10)."""

import typer

from cortex import __version__

app = typer.Typer(help="Cortex: pamięć dla AI.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """Cortex: pamięć dla AI."""


@app.command()
def version() -> None:
    """Pokaż wersję Cortex."""
    typer.echo(__version__)
