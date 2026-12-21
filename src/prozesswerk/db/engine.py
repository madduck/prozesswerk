"""Server-side database configuration shared by Alembic and bootstrap."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

SCHEMA_HEAD = "0024"


def database_ready(engine: Engine) -> bool:
    """Require a reachable database with precisely this build’s schema revision."""
    try:
        with engine.connect() as connection:
            revisions = (
                connection.exec_driver_sql("SELECT version_num FROM alembic_version")
                .scalars()
                .all()
            )
    except SQLAlchemyError:
        return False
    return revisions == [SCHEMA_HEAD]


class DatabaseSettings(BaseSettings):
    """Read the database credential from the deployment environment."""

    model_config = SettingsConfigDict(
        env_prefix="PROZESSWERK_", hide_input_in_errors=True
    )
    database_url: SecretStr


def database_engine(credential: SecretStr | None = None) -> Engine:
    """Build a psycopg engine that hides bound values from SQL diagnostics."""
    url = make_url((credential or DatabaseSettings().database_url).get_secret_value())
    if url.drivername != "postgresql+psycopg":
        raise ArgumentError("invalid_database_driver")
    return create_engine(url, hide_parameters=True, isolation_level="READ COMMITTED")
