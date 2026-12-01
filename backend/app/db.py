import logging
from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


def _make_engine(url: str) -> Engine:
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
    engine = create_engine(url, connect_args=connect_args)
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # type: ignore[no-untyped-def]
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return engine


log = logging.getLogger(__name__)

settings.data_dir.mkdir(parents=True, exist_ok=True)
engine = _make_engine(settings.db_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


def init_db() -> None:
    from app import models  # noqa: F401  (register models)

    Base.metadata.create_all(engine)  # creates missing tables (and their indexes)
    _upgrade_existing_tables()
    if engine.dialect.name == "sqlite":
        setup_search_index()


# Full-text search over article titles and excerpts (SQLite FTS5, kept in sync by triggers).
# Plain words (diacritics ignored); word variants are handled at query time by prefix matching
# (see app/search.py). The Porter stemmer was dropped: it indexes "deploying" as "deploi" but
# "deployments" as "deploy", so the two never matched.
_FTS_TOKENIZER = "unicode61 remove_diacritics 2"
_FTS_SQL = [
    f"""CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
        title, excerpt, content='items', content_rowid='id', tokenize='{_FTS_TOKENIZER}')""",
    """CREATE TRIGGER IF NOT EXISTS items_fts_ai AFTER INSERT ON items BEGIN
        INSERT INTO items_fts(rowid, title, excerpt) VALUES (new.id, new.title, coalesce(new.excerpt, ''));
    END""",
    """CREATE TRIGGER IF NOT EXISTS items_fts_ad AFTER DELETE ON items BEGIN
        INSERT INTO items_fts(items_fts, rowid, title, excerpt) VALUES ('delete', old.id, old.title, coalesce(old.excerpt, ''));
    END""",
    """CREATE TRIGGER IF NOT EXISTS items_fts_au AFTER UPDATE OF title, excerpt ON items BEGIN
        INSERT INTO items_fts(items_fts, rowid, title, excerpt) VALUES ('delete', old.id, old.title, coalesce(old.excerpt, ''));
        INSERT INTO items_fts(rowid, title, excerpt) VALUES (new.id, new.title, coalesce(new.excerpt, ''));
    END""",
]


def setup_search_index() -> None:
    with engine.begin() as conn:
        row = conn.execute(text("SELECT sql FROM sqlite_master WHERE name = 'items_fts'")).first()
        if row is not None and _FTS_TOKENIZER not in (row[0] or ""):
            # Built with an older tokenizer: rebuild it.
            for trigger in ("items_fts_ai", "items_fts_ad", "items_fts_au"):
                conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger}"))
            conn.execute(text("DROP TABLE items_fts"))
            row = None
        existed = row is not None
        for statement in _FTS_SQL:
            conn.execute(text(statement))
        if not existed:
            conn.execute(text("INSERT INTO items_fts(items_fts) VALUES ('rebuild')"))
            log.info("built the search index")


def _sql_literal(value: object) -> str | None:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return None


def _upgrade_existing_tables() -> None:
    """Lightweight schema upgrade: add columns and indexes that newer code expects.

    `create_all` only creates missing tables. Data is kept forever, so when a release adds a
    column to an existing table we add it here (with its scalar default) instead of requiring a
    fresh database. Destructive changes (renames, type changes) would still need a real migration.
    """
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {column.type.compile(engine.dialect)}'
                default = column.default
                if default is not None and default.is_scalar and (literal := _sql_literal(default.arg)) is not None:
                    ddl += f" DEFAULT {literal}"
                conn.execute(text(ddl))
                log.info("schema upgrade: added %s.%s", table.name, column.name)
            for index in table.indexes:
                index.create(conn, checkfirst=True)
