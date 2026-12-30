from datetime import date
from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st
from src.config import DB_PATH


def database_exists(db_path: Path = DB_PATH) -> bool:
    return db_path.exists() and db_path.stat().st_size > 0


@st.cache_data(ttl=300)
def query_df(sql: str, params: tuple = (), db_path: str = str(DB_PATH)) -> pd.DataFrame:
    conn = sqlite3.connect(db_path)
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def get_date_bounds() -> tuple[date, date]:
    df = query_df(
        """
        select
            min(activity_date) as min_date
            , max(activity_date) as max_date
        from silver_activities
        """
    )
    if df.empty or pd.isna(df.loc[0, "min_date"]):
        today = pd.Timestamp.today().date()
        return (today - pd.Timedelta(days=365)).date(), today
    return (
        pd.to_datetime(df.loc[0, "min_date"]).date(),
        pd.to_datetime(df.loc[0, "max_date"]).date(),
    )
