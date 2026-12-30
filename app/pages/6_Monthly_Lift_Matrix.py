from __future__ import annotations

from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

try:
    from src.config import DB_PATH
except Exception:
    DB_PATH = Path("data/warehouse/workouts.db")

st.set_page_config(page_title="Monthly Lift Matrix", layout="wide")
st.title("Monthly Lift Matrix")
st.caption("Year-by-year monthly breakdown of your key lifts (all weights in kg).")

DEFAULT_LIFTS = [
    "Barbell Back Squat",
    "Barbell Push Press",
    "Barbell Overhead Press",
    "Barbell Deadlift",
    "Barbell Bench Press",
    "Barbell Bent-Over Row",
    "Pull-Up",
]

METRIC_OPTIONS = {
    "Max weight lifted (kg)": ("weight_kg", "max"),
    "Total weight moved (kg)": ("set_volume_kg", "sum"),
    "Max total weight in a set (kg)": ("set_volume_kg", "max"),
    "Max Reps": ("reps", "max"),
    "Max e1RM (kg)": ("e1rm_kg", "max"),
}

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@st.cache_data(ttl=300)
def load_strength_sets(db_path_str: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path_str)
    try:
        df = pd.read_sql_query(
            """
            select
                workout_date
                , source_app
                , coalesce(canonical_exercise_name, raw_exercise_name) as exercise
                , coalesce(primary_muscle, 'unmapped') as primary_muscle
                , reps
                , weight_kg
                , e1rm_kg
                , is_warmup
            from silver_strength_sets
            where workout_date is not null
            """,
            conn,
        )
    finally:
        conn.close()
    if df.empty:
        return df
    dt = pd.to_datetime(df["workout_date"], errors="coerce")
    df["year"] = dt.dt.year
    df["month"] = dt.dt.month
    df["weight_kg"] = pd.to_numeric(df["weight_kg"], errors="coerce").fillna(0.0)
    df["reps"] = pd.to_numeric(df["reps"], errors="coerce").fillna(0).astype(int)
    df["e1rm_kg"] = pd.to_numeric(df["e1rm_kg"], errors="coerce").fillna(0.0)
    df["set_volume_kg"] = df["weight_kg"] * df["reps"]
    return df.dropna(subset=["year", "month"])


def _fmt_num(val: float) -> str:
    if pd.isna(val) or val == 0:
        return "0"
    if float(val).is_integer():
        return f"{int(val):,}"
    return f"{val:,.1f}"


def _build_year_matrix(
    df_year: pd.DataFrame,
    year: int,
    exercises: list[str],
    value_col: str,
    agg_fn: str,
) -> pd.DataFrame:
    yy = str(year)[-2:]
    month_cols = [f"{m} {yy}" for m in MONTH_LABELS]
    matrix = pd.DataFrame(0.0, index=exercises, columns=["Max"] + month_cols)

    if not df_year.empty:
        grouped = (
            df_year.groupby(["exercise", "month"])[value_col]
            .agg(agg_fn)
            .unstack(fill_value=0.0)
        )
        for ex in exercises:
            if ex in grouped.index:
                for m_idx in range(1, 13):
                    if m_idx in grouped.columns:
                        matrix.loc[ex, month_cols[m_idx - 1]] = float(grouped.loc[ex, m_idx])
                matrix.loc[ex, "Max"] = float(matrix.loc[ex, month_cols].max())

    matrix.index.name = str(year)
    return matrix


def _style_year_matrix(df_mat: pd.DataFrame):
    month_cols = [c for c in df_mat.columns if c != "Max"]

    def highlight_row_max(row: pd.Series) -> list[str]:
        row_max = row["Max"]
        styles = ["font-weight: bold;"]
        for c in month_cols:
            if row_max > 0 and row[c] == row_max:
                styles.append("background-color: #d9ead3; color: #1b5e20; font-weight: 600;")
            else:
                styles.append("")
        return styles

    return df_mat.style.apply(highlight_row_max, axis=1).format(_fmt_num)


if not DB_PATH.exists():
    st.error(f"Database not found at `{DB_PATH}`. Run `python -m src.pipeline` first.")
    st.stop()

df_all = load_strength_sets(str(DB_PATH))
if df_all.empty:
    st.info("No strength sets found in `silver_strength_sets`.")
    st.stop()

# Sidebar controls
with st.sidebar:
    st.header("Matrix Controls")
    exclude_warmups = st.checkbox("Exclude warmup sets", value=True)
    sort_newest_first = st.checkbox("Newest year first", value=True)

df_work = df_all[df_all["is_warmup"] == 0].copy() if exclude_warmups else df_all.copy()

all_exercises = sorted(df_work["exercise"].dropna().unique().tolist())
default_selected = [ex for ex in DEFAULT_LIFTS if ex in all_exercises]
if not default_selected:
    default_selected = all_exercises[:6]

all_years = sorted(df_work["year"].dropna().astype(int).unique().tolist(), reverse=sort_newest_first)

col1, col2 = st.columns([1.2, 2.8])
with col1:
    selected_metric = st.selectbox("Metric", list(METRIC_OPTIONS.keys()), index=0)
with col2:
    selected_exercises = st.multiselect(
        "Exercises",
        options=all_exercises,
        default=default_selected,
    )

selected_years = st.multiselect(
    "Years",
    options=all_years,
    default=all_years,
)

if not selected_exercises or not selected_years:
    st.warning("Select at least one exercise and one year to render the matrix.")
    st.stop()

value_col, agg_fn = METRIC_OPTIONS[selected_metric]
df_filtered = df_work[df_work["exercise"].isin(selected_exercises)]

for yr in selected_years:
    df_yr = df_filtered[df_filtered["year"] == yr]
    mat = _build_year_matrix(df_yr, yr, selected_exercises, value_col, agg_fn)
    st.subheader(f"{yr} — {selected_metric}")
    st.dataframe(
        _style_year_matrix(mat),
        use_container_width=True,
    )
