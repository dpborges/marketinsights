"""`mi`: the Market Insights command line.

uv run mi --help
uv run mi sector summary --periods 1M
uv run mi technical relative-strength --symbols NVDA,MSFT --periods 1M,3M
"""

import typer

from .sector_service_cli import sector_app
from .technical_cli import technical_app

app = typer.Typer(help="Market Insights CLI", no_args_is_help=True)
app.add_typer(sector_app, name="sector")
app.add_typer(technical_app, name="technical")


if __name__ == "__main__":
    app()
