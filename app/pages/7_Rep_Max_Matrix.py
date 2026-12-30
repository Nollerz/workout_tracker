from __future__ import annotations

from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

try:
    from src.config import DB_PATH, REPO_ROOT
except Exception:
    REPO_ROOT = Path(".")
    DB_PATH = REPO_ROOT / "data/warehouse/workouts.db"

GOALS_CSV = REPO_ROOT / "config/lift_goals.csv"

st.set_page_config(page_title="Rep-Max Matrix & Goals", layout="wide")
st.title("Rep-Max Matrix & Yearly Goals")
st.caption("Heaviest weight (kg) lifted at each exact rep count (1–15) per year, plus Goals vs. Achieved.")

DEFAULT_LIFTS = [
    "Barbell Back Squat",
    "Barbell Push Press",
    "Barbell Overhead Press",
    "Barbell Deadlift",
    "Barbell Bench Press",
    "Barbell Bent-Over Row",
    "Pull-Up",
]


@st.cache_data(ttl=300)
def load_strength_sets(db_path_str: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path_str)
    try:
        df = pd.read_sql_query(
            """
            select
                workout_date
                , coalesce(canonical_exercise_name, raw_exercise_name) as exercise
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
    df["year"] = pd.to_datetime(df["workout_date"], errors="coerce").dt.year
    df["reps"] = pd.to_numeric(df["reps"], errors="coerce").fillna(0).astype(int)
    df["weight_kg"] = pd.to_numeric(df["weight_kg"], errors="coerce").fillna(0.0)
    df["e1rm_kg"] = pd.to_numeric(df["e1rm_kg"], errors="coerce").fillna(0.0)
    return df.dropna(subset=["year"])


def _fmt_kg(val: float) -> str:
    if pd.isna(val) or val == 0:
        return "0"
    if float(val).is_integer():
        return str(int(val))
    return f"{val:.1f}"


def _build_rep_matrix(
    df_year: pd.DataFrame,
    year: int,
    exercises: list[str],
    max_reps: int = 15,
) -> pd.DataFrame:
    rep_cols = [str(r) for r in range(1, max_reps + 1)]
    mat = pd.DataFrame(0.0, index=exercises, columns=rep_cols)

    if not df_year.empty:
        sub = df_year[(df_year["reps"] >= 1) & (df_year["reps"] <= max_reps)]
        if not sub.empty:
            grouped = sub.groupby(["exercise", "reps"])["weight_kg"].max().unstack(fill_value=0.0)
            for ex in exercises:
                if ex in grouped.index:
                    for r in range(1, max_reps + 1):
                        if r in grouped.columns:
                            mat.loc[ex, str(r)] = float(grouped.loc[ex, r])

    mat.index.name = str(year)
    return mat


def _style_rep_matrix(df_mat: pd.DataFrame):
    def highlight_heaviest(row: pd.Series) -> list[str]:
        row_max = row.max()
        styles = []
        for v in row:
            if row_max > 0 and v == row_max:
                styles.append("background-color: #d9ead3; color: #1b5e20; font-weight: 600;")
            else:
                styles.append("")
        return styles

    return df_mat.style.apply(highlight_heaviest, axis=1).format(_fmt_kg)


def _format_best_achieved(df_sub: pd.DataFrame) -> str:
    """Summarize top weight set (and best e1RM set if different) as 'reps x weight'."""
    if df_sub.empty:
        return "0"
    # Best by heaviest weight, breaking ties by highest reps
    heaviest_row = df_sub.sort_values(["weight_kg", "reps"], ascending=[False, False]).iloc[0]
    w_str = _fmt_kg(heaviest_row["weight_kg"])
    top_weight_label = f"{int(heaviest_row['reps'])} x {w_str}"

    # Best by e1RM (if achieved at a different weight with more reps)
    best_e1rm_row = df_sub.sort_values(["e1rm_kg", "reps"], ascending=[False, False]).iloc[0]
    if best_e1rm_row["weight_kg"] != heaviest_row["weight_kg"] and best_e1rm_row["reps"] > heaviest_row["reps"]:
        e_w_str = _fmt_kg(best_e1rm_row["weight_kg"])
        return f"{int(best_e1rm_row['reps'])} x {e_w_str}  |  {top_weight_label}"
    return top_weight_label


def _load_goals_df(exercises: list[str], years: list[int]) -> pd.DataFrame:
    year_cols = [str(y) for y in sorted(years)]
    if GOALS_CSV.exists():
        saved = pd.read_csv(GOALS_CSV, dtype=str).fillna("")
        if "Exercise" in saved.columns:
            saved = saved.set_index("Exercise")
        else:
            saved = pd.DataFrame(index=exercises)
    else:
        saved = pd.DataFrame(index=exercises)

    out = pd.DataFrame("", index=exercises, columns=year_cols)
    for ex in exercises:
        if ex in saved.index:
            for yc in year_cols:
                if yc in saved.columns:
                    out.loc[ex, yc] = str(saved.loc[ex, yc])
    out.index.name = "Exercise"
    return out.reset_index()


if not DB_PATH.exists():
    st.error(f"Database not found at `{DB_PATH}`. Run `python -m src.pipeline` first.")
    st.stop()

df_all = load_strength_sets(str(DB_PATH))
if df_all.empty:
    st.info("No strength sets found in `silver_strength_sets`.")
    st.stop()

with st.sidebar:
    st.header("Rep-Max Controls")
    exclude_warmups = st.checkbox("Exclude warmup sets", value=True)
    max_reps = st.slider("Max reps column", min_value=10, max_value=20, value=15)
    sort_newest_first = st.checkbox("Newest year first", value=True)

df_work = df_all[df_all["is_warmup"] == 0].copy() if exclude_warmups else df_all.copy()

all_exercises = sorted(df_work["exercise"].dropna().unique().tolist())
default_selected = [ex for ex in DEFAULT_LIFTS if ex in all_exercises]
if not default_selected:
    default_selected = all_exercises[:6]

all_years = sorted(df_work["year"].dropna().astype(int).unique().tolist(), reverse=sort_newest_first)

selected_exercises = st.multiselect("Exercises", options=all_exercises, default=default_selected)
selected_years = st.multiselect("Years", options=all_years, default=all_years)

if not selected_exercises or not selected_years:
    st.warning("Select at least one exercise and one year.")
    st.stop()

df_filtered = df_work[df_work["exercise"].isin(selected_exercises)]

for yr in selected_years:
    df_yr = df_filtered[df_filtered["year"] == yr]
    mat = _build_rep_matrix(df_yr, yr, selected_exercises, max_reps=max_reps)
    st.subheader(f"{yr} — Heaviest Weight (kg) by Exact Reps")
    st.dataframe(_style_rep_matrix(mat), use_container_width=True)

st.divider()
st.subheader("Yearly Goals vs. Achieved")

col_goals, col_achieved = st.columns(2)
chrono_years = sorted(selected_years)

with col_goals:
    st.markdown("**Goals** _(editable — e.g. `5 x 100`, `8 x 90`)_")
    goals_df = _load_goals_df(selected_exercises, chrono_years)
    edited_goals = st.data_editor(goals_df, use_container_width=True, hide_index=True)
    if st.button("Save Goals to config/lift_goals.csv"):
        GOALS_CSV.parent.mkdir(parents=True, exist_ok=True)
        edited_goals.to_csv(GOALS_CSV, index=False)
        st.success(f"Saved goals to `{GOALS_CSV}`.")

with col_achieved:
    st.markdown("**Achieved** _(auto-computed: best e1RM set | heaviest weight set)_")
    achieved_rows = []
    for ex in selected_exercises:
        row_data = {"Exercise": ex}
        for yr in chrono_years:
            sub = df_filtered[(df_filtered["exercise"] == ex) & (df_filtered["year"] == yr)]
            row_data[str(yr)] = _format_best_achieved(sub)
        achieved_rows.append(row_data)
    st.dataframe(pd.DataFrame(achieved_rows), use_container_width=True, hide_index=True)
