"""Database connections and schema migrations.

Connection: DATABASE_URL in .env (e.g. Supabase) if set, otherwise DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME.
Schema: numbered SQL files in migrations/, applied once each and recorded in schema_migrations.
    python db.py            create the database if needed (local only) and apply new migrations
    python db.py status     show which migrations are applied
"""
import glob
import os
import sys
from contextlib import contextmanager

import psycopg
from psycopg import sql

import config

MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")


# ---------- connections ----------

def _database_url():
    return os.getenv("DATABASE_URL", "").strip()


def _host():
    # "localhost" makes Windows try IPv6 first, adding a delay to every connection
    return "127.0.0.1" if config.DB_HOST == "localhost" else config.DB_HOST


def connect_kwargs(dbname=None, **extra):
    """Arguments for psycopg.connect / the pool. prepare_threshold=None keeps it working through
    Supabase's transaction-mode pooler, which doesn't support prepared statements."""
    base = {"prepare_threshold": None, **extra}
    url = _database_url()
    if url:
        return {"conninfo": url, **base}
    return {"host": _host(), "port": config.DB_PORT, "user": config.DB_USER, "password": config.DB_PASSWORD,
            "dbname": dbname or config.DB_NAME, **base}


def get_connection(**extra):
    """A new connection (scripts, ingest, one-line checks). Close it, or use it in a `with` block."""
    return psycopg.connect(**connect_kwargs(**extra))


_pool = None


def _get_pool():
    global _pool
    if _pool is None:
        from psycopg_pool import ConnectionPool
        kwargs = connect_kwargs()
        conninfo = kwargs.pop("conninfo", "")
        _pool = ConnectionPool(conninfo, kwargs=kwargs, min_size=1, max_size=int(os.getenv("DB_POOL_SIZE", "4")),
                               timeout=10, open=True, check=ConnectionPool.check_connection,
                               name="rag")
    return _pool


@contextmanager
def connection():
    """A pooled connection for the app: `with db.connection() as conn:`. Reuses open connections
    instead of opening a new one per query. Falls back to a plain connection if psycopg-pool is missing."""
    try:
        pool = _get_pool()
    except ImportError:
        with get_connection() as conn:
            yield conn
        return
    with pool.connection() as conn:
        yield conn


def reset_pool():
    """Close pooled connections (after the database settings change in the app)."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


# ---------- database + migrations ----------

def create_database_if_not_exists():
    """Local PostgreSQL only: create the RAG database. Hosted databases (DATABASE_URL) already exist."""
    if _database_url():
        return
    try:
        with psycopg.connect(**connect_kwargs(dbname="postgres", autocommit=True)) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (config.DB_NAME,)).fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(config.DB_NAME)))
                print(f"Database '{config.DB_NAME}' created.")
    except psycopg.Error as e:
        print(f"Database connection/creation error: {e}", file=sys.stderr)
        sys.exit(1)


def _migration_files():
    return sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "[0-9][0-9][0-9]_*.sql")))


def migrate(verbose=True):
    """Apply migrations that haven't run yet, each in its own transaction. Returns the names applied."""
    applied_now = []
    with get_connection() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                            version TEXT PRIMARY KEY,
                            applied_at TIMESTAMPTZ DEFAULT now())""")
        conn.commit()
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
        for path in _migration_files():
            version = os.path.basename(path)
            if version in done:
                continue
            with open(path, encoding="utf-8") as f:
                script = f.read().replace("{EMBEDDING_DIM}", str(int(config.EMBEDDING_DIM)))
            try:
                with conn.transaction():
                    conn.execute(script)
                    conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
            except psycopg.Error as e:
                print(f"Migration {version} failed: {e}", file=sys.stderr)
                raise
            applied_now.append(version)
            if verbose:
                print(f"Applied migration {version}")
    if verbose and not applied_now:
        print("Database schema is up to date.")
    return applied_now


def status():
    with get_connection() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, "
                     "applied_at TIMESTAMPTZ DEFAULT now())")
        done = dict(conn.execute("SELECT version, applied_at FROM schema_migrations").fetchall())
    target = "DATABASE_URL" if _database_url() else f"{_host()}:{config.DB_PORT}/{config.DB_NAME}"
    print(f"Database: {target}")
    for path in _migration_files():
        v = os.path.basename(path)
        print(f"  {'applied ' + done[v].strftime('%Y-%m-%d %H:%M') if v in done else 'PENDING'}  {v}")


def init_db():
    """Create the database if needed (local) and bring the schema up to date."""
    print("Initializing database schema...")
    create_database_if_not_exists()
    try:
        migrate()
    except psycopg.Error as e:
        print(f"Failed to initialize database schema: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "status":
        status()
    else:
        init_db()
