import sqlite3
from pathlib import Path
from src.config import DB_PATH, SQL_DIR


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    schema_sql = (SQL_DIR / "01_bronze_schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    conn.commit()


def refresh_gold_views(conn: sqlite3.Connection) -> None:
    views_sql = (SQL_DIR / "03_gold_views.sql").read_text(encoding="utf-8")
    conn.executescript(views_sql)
    conn.commit()


def reset_warehouse_tables(conn: sqlite3.Connection) -> None:
    tables = [
        "bronze_strength_sets",
        "bronze_activities",
        "bronze_daily_metrics",
        "dim_exercise_mapping",
        "silver_strength_sets",
        "silver_activities",
        "silver_daily_metrics",
        "silver_dedup_log",
    ]
    for tbl in tables:
        conn.execute(f"delete from {tbl}")
    conn.commit()
