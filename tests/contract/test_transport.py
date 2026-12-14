"""ADR-0010: prove the CLI test transport works without a live server."""

import asyncio

import httpx2
import typer
from fastapi import FastAPI
from typer.testing import CliRunner


def test_typer_to_fastapi() -> None:
    app = FastAPI()
    cli = typer.Typer()

    @app.get("/probe/{value}")
    def probe(value: int) -> dict[str, int]:
        return {"result": value + 1}

    async def request(value: int) -> int:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="https://example.org"
        ) as client:
            response = await client.get(f"/probe/{value}")
            response.raise_for_status()
            return response.json()["result"]

    @cli.command()
    def invoke(value: int) -> None:
        typer.echo(asyncio.run(request(value)))

    result = CliRunner().invoke(cli, ["41"], catch_exceptions=False)
    assert result.exit_code == 0
    assert result.stdout == "42\n"
