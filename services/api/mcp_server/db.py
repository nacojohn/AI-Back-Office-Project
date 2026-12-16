"""Read-only database sessions for the MCP server.

Two guards besides the code itself: the role in DATABASE_URL_READONLY can only SELECT,
and every transaction on Postgres starts with SET TRANSACTION READ ONLY, so even a
role with more rights could not write through this server."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import build_engine
from mcp_server.config import get_mcp_settings

_factory: sessionmaker[Session] | None = None


class ConfigError(RuntimeError):
    """The server isn't set up to reach the database; the message says what to set."""


def readonly_engine(url: str) -> Engine:
    engine = build_engine(url)

    @event.listens_for(engine, "begin")
    def _read_only(conn) -> None:
        if conn.dialect.name == "postgresql":
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")

    return engine


def use(factory: sessionmaker[Session] | None) -> None:
    """Swap in another session factory (the tests' SQLite), or None to rebuild."""
    global _factory
    _factory = factory


def _sessions() -> sessionmaker[Session]:
    global _factory
    if _factory is None:
        url = get_mcp_settings().database_url_readonly
        if not url:
            raise ConfigError(
                "DATABASE_URL_READONLY is not set. It should connect as the read-only "
                "role in docs/mcp.md."
            )
        _factory = sessionmaker(bind=readonly_engine(url))
    return _factory


@contextmanager
def session() -> Iterator[Session]:
    """A session that is rolled back, never committed, when the block ends."""
    with _sessions()() as db:
        try:
            yield db
        finally:
            db.rollback()
