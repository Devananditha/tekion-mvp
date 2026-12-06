"""ACID database abstraction: PostgreSQL (RLS + advisory locks + pooled connections) and SQLite WAL."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from pravex.state.schema import SQLITE_DDL


class ScopedTransaction:
    def __init__(self, conn: Any, dialect: str, tenant_id: str, rooftop_id: str) -> None:
        self._conn = conn
        self.dialect = dialect
        self.tenant_id = tenant_id
        self.rooftop_id = rooftop_id

    def _adapt_sql(self, sql: str) -> str:
        return sql.replace("%s", "?") if self.dialect == "sqlite" else sql

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        cur = self._conn.cursor()
        cur.execute(self._adapt_sql(sql), params)
        return cur

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        cur = self.execute(sql, params)
        row = cur.fetchone()
        if row is None:
            return None
        return dict(zip([d[0] for d in cur.description], row, strict=False))

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        cur = self.execute(sql, params)
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=False)) for r in rows]

    def acquire_rooftop_serial_lock(self) -> None:
        """Serialise all writers of one rooftop (Postgres). SQLite serialises via BEGIN IMMEDIATE."""
        if self.dialect == "postgres":
            self.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"{self.tenant_id}:{self.rooftop_id}",))


class Database:
    """Opens scoped transactions.

    PostgreSQL: a process-wide psycopg ConnectionPool; tenant scope is set with
    ``set_config(..., is_local => true)`` so it can never leak across pooled connections
    (``SET LOCAL x = $1`` is not valid with server-side bind parameters).
    """

    def __init__(self, database_url: str = "sqlite:///pravex.db", *, pool_min: int = 1, pool_max: int = 10) -> None:
        self.database_url = database_url
        self.dialect = "postgres" if database_url.startswith("postgres") else "sqlite"
        self._pool: Any = None
        self._pool_lock = threading.Lock()
        self._pool_min = pool_min
        self._pool_max = pool_max
        if self.dialect == "sqlite":
            self._sqlite_path = database_url.replace("sqlite:///", "", 1)
            self._init_sqlite()

    # ----- SQLite -----
    def _connect_sqlite(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._sqlite_path, timeout=30.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=30000;")
        return conn

    def _init_sqlite(self) -> None:
        conn = self._connect_sqlite()
        try:
            conn.executescript(SQLITE_DDL)
        finally:
            conn.close()

    # ----- PostgreSQL -----
    @property
    def pg_url(self) -> str:
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _get_pool(self) -> Any:
        if self._pool is None:
            with self._pool_lock:
                if self._pool is None:
                    from psycopg_pool import ConnectionPool

                    self._pool = ConnectionPool(
                        self.pg_url,
                        min_size=self._pool_min,
                        max_size=self._pool_max,
                        kwargs={"autocommit": False},
                        open=True,
                        timeout=30.0,
                    )
        return self._pool

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None

    def ping(self) -> bool:
        """Readiness probe: True when the database answers a trivial query."""
        if self.dialect == "sqlite":
            try:
                conn = self._connect_sqlite()
                try:
                    conn.execute("SELECT 1")
                finally:
                    conn.close()
                return True
            except sqlite3.Error:
                return False
        import psycopg
        from psycopg_pool import PoolTimeout

        try:
            with self._get_pool().connection(timeout=5.0) as conn, conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
            return True
        except (psycopg.Error, PoolTimeout, OSError):
            return False

    @contextmanager
    def begin_scoped(self, tenant_id: str, rooftop_id: str, *, write: bool = False) -> Iterator[ScopedTransaction]:
        if self.dialect == "sqlite":
            conn = self._connect_sqlite()
            try:
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                tx = ScopedTransaction(conn, "sqlite", tenant_id, rooftop_id)
                yield tx
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
            return

        with self._get_pool().connection() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT set_config('app.tenant_id', %s, true), set_config('app.rooftop_id', %s, true)",
                        (tenant_id, rooftop_id),
                    )
                tx = ScopedTransaction(conn, "postgres", tenant_id, rooftop_id)
                yield tx
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
