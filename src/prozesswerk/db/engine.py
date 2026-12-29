"""Server-side database configuration shared by Alembic and bootstrap."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, Engine, create_engine, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

SCHEMA_HEAD = "0048"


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


class _Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PROZESSWERK_", env_ignore_empty=True, hide_input_in_errors=True
    )


class _Overrides(_Settings):
    """Complete URLs, for Compose, the tests and unusual servers."""

    database_url: SecretStr | None = None
    data_database_url: SecretStr | None = None


class _Server(_Settings):
    # A name, or an address. The port has its own variable.
    db_host: str = Field(
        default="127.0.0.1", pattern=r"^([^:/@?]+|[0-9a-fA-F.]*(:[0-9a-fA-F.]*){2,7})$"
    )
    db_port: int = 5432
    db_name: str
    db_options: str = Field(default="", pattern=r"^(\?.*)?$")


class _RuntimeServer(_Server):
    db_runtime_password: SecretStr


class _ReaderLogin(_Settings):
    db_reader_password: SecretStr | None = None


def server_url(username: str, password: SecretStr) -> URL:
    """Address the configured database with the given login.

    PROZESSWERK_DATABASE_URL names the server if it is set. Otherwise the
    PROZESSWERK_DB_* variables do.
    """
    override = _Overrides().database_url
    if override is not None:
        url = make_url(override.get_secret_value())
    else:
        server = _Server()
        url = URL.create(
            "postgresql+psycopg",
            host=server.db_host,
            port=server.db_port,
            database=server.db_name,
            query=make_url(f"postgresql+psycopg:///{server.db_options}").query,
        )
    return url.set(username=username, password=password.get_secret_value())


def runtime_url() -> URL:
    """Return the address of the engine's own login, "runtime"."""
    override = _Overrides().database_url
    if override is not None:
        return make_url(override.get_secret_value())
    return server_url("runtime", _RuntimeServer().db_runtime_password)


def reader_url() -> URL | None:
    """Return the address of the login that reads form values, if there is one."""
    override = _Overrides().data_database_url
    if override is not None:
        return make_url(override.get_secret_value())
    password = _ReaderLogin().db_reader_password
    return None if password is None else server_url("reader", password)


def database_engine(url: URL | None = None) -> Engine:
    """Build a psycopg engine that hides bound values from SQL diagnostics."""
    url = url or runtime_url()
    if url.drivername != "postgresql+psycopg":
        raise ArgumentError("invalid_database_driver")
    return create_engine(url, hide_parameters=True, isolation_level="READ COMMITTED")
