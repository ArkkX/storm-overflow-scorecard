"""DuckDB helpers. Loads are delete-then-insert per source unit, so reruns never duplicate."""
from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import pandas as pd

from .config import ROOT

log = logging.getLogger(__name__)
SQL_DIR = ROOT / "sql"


def connect(path: Path) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute("SET TimeZone = 'UTC'")
    con.execute((SQL_DIR / "schema.sql").read_text())
    return con


def create_views(con: duckdb.DuckDBPyConnection) -> None:
    con.execute((SQL_DIR / "views.sql").read_text())


def replace_where(con, table: str, df: pd.DataFrame, where_col: str, values: list) -> int:
    """Delete rows whose where_col is in values, then insert df. Runs in one transaction."""
    con.execute("BEGIN")
    try:
        if values:
            con.execute(f"DELETE FROM {table} WHERE {where_col} IN (SELECT unnest(?))", [list(values)])
        n = insert(con, table, df)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return n


def replace_all(con, table: str, df: pd.DataFrame) -> int:
    con.execute("BEGIN")
    try:
        con.execute(f"DELETE FROM {table}")
        n = insert(con, table, df)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return n


def insert(con, table: str, df: pd.DataFrame, or_replace: bool = False) -> int:
    if df is None or df.empty:
        return 0
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    df = df[[c for c in cols if c in df.columns]]
    con.register("_incoming", df)
    try:
        verb = "INSERT OR REPLACE" if or_replace else "INSERT"
        con.execute(f"{verb} INTO {table} BY NAME SELECT * FROM _incoming")
    finally:
        con.unregister("_incoming")
    return len(df)


def export_parquet(con, out_dir: Path, tables: list[str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for t in tables:
        dest = out_dir / f"{t}.parquet"
        con.execute(f"COPY (SELECT * FROM {t}) TO '{dest.as_posix()}' (FORMAT PARQUET)")
