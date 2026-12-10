import ssl
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


def build_engine(url: str, **kwargs) -> Engine:
    """Create an engine for psycopg (deployed) or pg8000 (local Windows dev, where
    the psycopg binary can be blocked). pg8000 rejects libpq-style query options,
    so they are translated into an SSL context."""
    parsed = make_url(url)
    connect_args: dict = {}
    if parsed.drivername == "postgresql+pg8000":
        query = dict(parsed.query)
        sslmode = query.pop("sslmode", None)
        query.pop("channel_binding", None)
        parsed = parsed.set(query=query)
        if sslmode and sslmode != "disable":
            connect_args["ssl_context"] = ssl.create_default_context()
    # Neon compute sleeps after idle minutes; pre_ping recovers dropped connections.
    return create_engine(parsed, pool_pre_ping=True, connect_args=connect_args, **kwargs)


@lru_cache
def get_engine() -> Engine:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return build_engine(url)


def get_db() -> Iterator[Session]:
    session = sessionmaker(bind=get_engine())()
    try:
        yield session
    finally:
        session.close()


@lru_cache
def get_sessions() -> sessionmaker[Session]:
    """A session factory, for code that opens its own short transactions (token refresh,
    background jobs)."""
    return sessionmaker(bind=get_engine())
