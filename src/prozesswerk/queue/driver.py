"""Enqueue PgQueuer jobs in the caller’s SQLModel transaction."""

from dataclasses import dataclass
from typing import cast

from psycopg import Connection, RawCursor
from psycopg.rows import dict_row
from sqlmodel import Session


@dataclass(frozen=True)
class SessionDriver:
    """PgQueuer sync driver for a session on the PostgreSQL psycopg engine."""

    session: Session

    def fetch(self, query: str, *args: object) -> list[dict[str, object]]:
        """Run PgQueuer SQL without committing or closing the session connection."""
        connection = cast(
            Connection[tuple[object, ...]],
            self.session.connection().connection.driver_connection,
        )
        # RawCursor accepts PgQueuer’s PostgreSQL $1 parameters without rewriting SQL.
        with RawCursor(connection, row_factory=dict_row) as cursor:
            return cursor.execute(query, args).fetchall()
