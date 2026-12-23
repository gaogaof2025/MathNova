from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url


def _engine(dsn: str) -> Engine:
    url = make_url(dsn)
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise ValueError("Learning documents require PostgreSQL with the psycopg driver")
    if "connect_timeout" not in url.query:
        url = url.update_query_dict({"connect_timeout": "5"})
    return create_engine(url.set(drivername="postgresql+psycopg"), pool_pre_ping=True)


class DocumentMigrationError(RuntimeError):
    """Safe to report from the command line without exposing the DSN."""


def migrate(dsn: str) -> None:
    try:
        engine = _engine(dsn)
        try:
            with engine.begin() as connection:
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('rag:migrations', 0))"))
                config = Config()
                config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
        finally:
            engine.dispose()
    except DocumentMigrationError:
        raise
    except Exception as error:
        raise DocumentMigrationError(
            f"PostgreSQL document migration failed ({type(error).__name__}). "
            "Check the database URL, connectivity and schema permissions."
        ) from None
