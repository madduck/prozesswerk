"""Expose the configured application to the FastAPI CLI."""

from logging import getLogger

from prozesswerk.api.server import create_server

app = create_server()

# Uvicorn's access log includes OIDC callback query strings.
getLogger("uvicorn.access").addFilter(lambda _: False)
