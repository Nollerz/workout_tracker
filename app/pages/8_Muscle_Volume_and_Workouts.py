from __future__ import annotations

from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

try:
    from src.config import DB_PATH
except Exception:
    DB_PATH = Path("data/warehouse/workouts.db")

st.set_page_config(page_title="Muscle Volume & Workouts", layout="wide")
st.title("Muscle Volume & Workout Frequency")
st.caption("Monthly sets by muscle group & tier (Primary / Secondary / Accessory), plus monthly workout counts including Garmin cardio.")

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

MUSCLE_GROUPS = ["Shoulders", "Chest", "Back", "Biceps", "Triceps", "Abs", "Legs"]
TIERS = ["Primary", "Secondary", "Accessory"]

MUSCLE_BUCKET_MAP = {
    "shoulders": "Shoulders",
    "chest": "Chest",
    "back": "Back",
    "biceps": "Biceps",
    "triceps": "Triceps",
    "core": "Abs",
    "abs": "Abs",
    "quads": "Legs",
    "hamstrings": "Legs",
    "glutes": "Legs",
    "calves": "Legs",
    "adductors": "Legs",
    "legs": "Legs",
}

PRIMARY_CANONICAL_IDS = {
    "barbell_back_squat",
    "barbell_front_squat",
    "barbell_deadlift",
    "sumo_deadlift",
    "trap_bar_deadlift",
    "barbell_bench_press",
    "pause_barbell_bench_press",
    "barbell_overhead_press",
    "barbell_push_press",
    "barbell_bent_over_row",
    "pendlay_row",
    "pull_up",
    "pull_up_neutral_grip",
    "chin_up",
    "dips",
    "tricep_dips",
    "power_clean",
    "clean_and_push_press",
}


@st.cache_data(ttl=300)
def load_strength_data(db_path_str: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path_str)
    try:
        cols_info = conn.execute("pragma table_info(silver_strength_sets)").fetchall()
        col_names = {c[1] for c in cols_info}

        has_pattern = "movement_pattern" in col_names
        has_equip = "equipment" in col_names
        has_cid = "canonical_exercise_id" in col_names

        select_parts = [
            "workout_date",
            "coalesce(canonical_exercise_name, raw_exercise_name) as exercise",
            "coalesce(primary_muscle, 'unmapped') as primary_muscle",
            "is_warmup",
            "canonical_exercise_id" if has_cid else "lower(coalesce(canonical_exercise_name, raw_exercise_name)) as canonical_exercise_id",
            "movement_pattern" if has_pattern else "null as movement_pattern",
            "equipment" if has_equip else "null as equipment",
        ]
        query = f"select {', '.join(select_parts)} from silver_strength_sets where workout_date is not null"
        df = pd.read_sql_query(query, conn)
    finally:
        conn.close()

    if df.empty:
        return df

    dt = pd.to_datetime(df["workout_date"], errors="coerce")
    df["year"] = dt.dt.year
    df["month"] = dt.dt.month
    df["muscle_group"] = (
        df["primary_muscle"]
        .astype(str)
        .str.strip()
        .str.lower()
        .map(MUSCLE_BUCKET_MAP)
        .fillna("Other")
    )

    def _classify_tier(row: pd.Series) -> str:
        cid = str(row["canonical_exercise_id"] or "").strip().lower()
        pat = str(row["movement_pattern"] or "").strip().lower()
        ex_lower = str(row["exercise"] or "").strip().lower()

        if cid in PRIMARY_CANONICAL_IDS:
            return "Primary"
        if pat in ("isolation", "core"):
            return "Accessory"
        if pat in ("horizontal_push", "vertical_push", "horizontal_pull", "vertical_pull", "squat", "hinge", "lunge", "olympic"):
            return "Secondary"
        # Fallback heuristic if movement_pattern is null
        if any(k in ex_lower for k in ("curl", "raise", "fly", "pushdown", "extension", "crunch", "plank", "abduct", "adduct", "calf", "shrug", "face pull")):
            return "Accessory"
        return "Secondary"

    df["tier"] = df.apply(_classify_tier, axis=1)
    return df.dropna(subset=["year", "month"])


@st.cache_data(ttl=300)
def load_cardio_data(db_path_str: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path_str)
    try:
        df = pd.read_sql_query(
            """
            select
                activity_date
                , modality
            from silver_activities
            where activity_date is not null
                and modality != 'strength'
            """,
            conn,
        )
    finally:
        conn.close()

    if df.empty:
        return df
    dt = pd.to_datetime(df["activity_date"], errors="coerce")
    df["year"] = dt.dt.year
    df["month"] = dt.dt.month
    return df.dropna(subset=["year", "month"])


def _build_sets_table(df_year: pd.DataFrame, year: int) -> pd.DataFrame:
    yy = str(year)[-2:]
    month_cols = [f"{m} {yy}" for m in MONTH_LABELS]

    rows = []
    grouped = (
        df_year.groupby(["muscle_group", "tier", "month"])
        .size()
        .unstack(fill_value=0)
        if not df_year.empty
        else pd.DataFrame()
    )

    for mg in MUSCLE_GROUPS:
        for tier in TIERS:
            row_vals = {"Muscle": mg, "Tier": tier, "Max": 0}
            month_counts = []
            for m_idx in range(1, 13):
                val = 0
                if not grouped.empty and (mg, tier) in grouped.index and m_idx in grouped.columns:
                    val = int(grouped.loc[(mg, tier), m_idx])
                row_vals[month_cols[m_idx - 1]] = val
                month_counts.append(val)
            row_vals["Max"] = max(month_counts) if month_counts else 0
            rows.append(row_vals)

    return pd.DataFrame(rows)


def _style_sets_table(df_sets: pd.DataFrame, year: int):
    yy = str(year)[-2:]
    month_cols = [f"{m} {yy}" for m in MONTH_LABELS]

    tier_colors = {
        "Primary": "color: #38761d; font-weight: 600;",
        "Secondary": "color: #b45f06; font-weight: 600;",
        "Accessory": "color: #3d85c6; font-weight: 500;",
    }

    def style_tier(col: pd.Series):
        return [tier_colors.get(v, "") for v in col]

    styler = (
        df_sets.style
        .bar(subset=month_cols, axis=1, color="#d9d9d9")
        .apply(style_tier, subset=["Tier"])
        .set_properties(subset=["Muscle"], **{"font-weight": "bold", "color": "#1c4587"})
        .set_properties(subset=["Max"], **{"font-weight": "bold"})
    )
    return styler


def _build_workouts_table(
    df_strength_yr: pd.DataFrame,
    df_cardio_yr: pd.DataFrame,
    year: int,
) -> pd.DataFrame:
    yy = str(year)[-2:]
    month_cols = [f"{m} {yy}" for m in MONTH_LABELS]

    categories = [
        ("01. Shoulders", "Shoulders"),
        ("02. Chest", "Chest"),
        ("03. Back", "Back"),
        ("04. Biceps", "Biceps"),
        ("05. Triceps", "Triceps"),
        ("06. Abs", "Abs"),
        ("07. Legs", "Legs"),
    ]

    rows = []
    # Count distinct workout dates per muscle group per month
    for label, mg in categories:
        sub = df_strength_yr[df_strength_yr["muscle_group"] == mg]
        counts = []
        row_data = {"Category": label, "Total": 0}
        for m_idx in range(1, 13):
            c = int(sub[sub["month"] == m_idx]["workout_date"].nunique()) if not sub.empty else 0
            row_data[month_cols[m_idx - 1]] = c
            counts.append(c)
        row_data["Total"] = sum(counts)
        rows.append(row_data)

    # 97. Full Body (strength days hitting >= 3 distinct muscle groups)
    fb_row = {"Category": "97. Full Body (3+ muscles)", "Total": 0}
    if not df_strength_yr.empty:
        day_muscles = df_strength_yr.groupby(["month", "workout_date"])["muscle_group"].nunique().reset_index()
        fb_days = day_muscles[day_muscles["muscle_group"] >= 3]
    else:
        fb_days = pd.DataFrame(columns=["month", "workout_date"])
    fb_counts = []
    for m_idx in range(1, 13):
        c = int(fb_days[fb_days["month"] == m_idx]["workout_date"].nunique()) if not fb_days.empty else 0
        fb_row[month_cols[m_idx - 1]] = c
        fb_counts.append(c)
    fb_row["Total"] = sum(fb_counts)
    rows.append(fb_row)

    # 99. Cardio (Garmin / Fitbit runs & cycling from silver_activities)
    cardio_row = {"Category": "99. Cardio (Garmin/Run)", "Total": 0}
    c_counts = []
    for m_idx in range(1, 13):
        c = int(len(df_cardio_yr[df_cardio_yr["month"] == m_idx])) if not df_cardio_yr.empty else 0
        cardio_row[month_cols[m_idx - 1]] = c
        c_counts.append(c)
    cardio_row["Total"] = sum(c_counts)
    rows.append(cardio_row)

    # Total distinct active days (strength + cardio sessions)
    total_row = {"Category": "Total Sessions", "Total": 0}
    t_counts = []
    for m_idx in range(1, 13):
        s_days = int(df_strength_yr[df_strength_yr["month"] == m_idx]["workout_date"].nunique()) if not df_strength_yr.empty else 0
        c_sess = int(len(df_cardio_yr[df_cardio_yr["month"] == m_idx])) if not df_cardio_yr.empty else 0
        tot = s_days + c_sess
        total_row[month_cols[m_idx - 1]] = tot
        t_counts.append(tot)
    total_row["Total"] = sum(t_counts)
    rows.append(total_row)

    return pd.DataFrame(rows)


def _style_workouts_table(df_wo: pd.DataFrame, year: int):
    yy = str(year)[-2:]
    month_cols = [f"{m} {yy}" for m in MONTH_LABELS]

    def bold_total_row(row: pd.Series):
        if row["Category"] == "Total Sessions":
            return ["font-weight: bold; background-color: #f3f3f3;"] * len(row)
        return [""] * len(row)

    return (
        df_wo.style
        .bar(subset=month_cols, axis=1, color="#d9d9d9")
        .apply(bold_total_row, axis=1)
        .set_properties(subset=["Category"], **{"color": "#1c4587", "font-weight": "500"})
        .set_properties(subset=["Total"], **{"font-weight": "bold"})
    )


if not DB_PATH.exists():
    st.error(f"Database not found at `{DB_PATH}`. Run `python -m src.pipeline` first.")
    st.stop()

df_strength = load_strength_data(str(DB_PATH))
df_cardio = load_cardio_data(str(DB_PATH))

if df_strength.empty and df_cardio.empty:
    st.info("No workout data found in the warehouse.")
    st.stop()

with st.sidebar:
    st.header("Volume & Frequency Controls")
    exclude_warmups = st.checkbox("Exclude warmup sets", value=True)

df_s_work = df_strength[df_strength["is_warmup"] == 0].copy() if (exclude_warmups and not df_strength.empty) else df_strength.copy()

years_set = set()
if not df_s_work.empty:
    years_set.update(df_s_work["year"].dropna().astype(int).unique().tolist())
if not df_cardio.empty:
    years_set.update(df_cardio["year"].dropna().astype(int).unique().tolist())

all_years = sorted(years_set, reverse=True)
selected_year = st.selectbox("Select Year", options=all_years, index=0)

df_s_yr = df_s_work[df_s_work["year"] == selected_year] if not df_s_work.empty else pd.DataFrame()
df_c_yr = df_cardio[df_cardio["year"] == selected_year] if not df_cardio.empty else pd.DataFrame()

st.subheader(f"Sets by Muscle Group & Tier ({selected_year})")
sets_df = _build_sets_table(df_s_yr, selected_year)
st.dataframe(
    _style_sets_table(sets_df, selected_year),
    use_container_width=True,
    hide_index=True,
    height=775,
)

st.divider()

st.subheader(f"Total Workouts by Category ({selected_year})")
wo_df = _build_workouts_table(df_s_yr, df_c_yr, selected_year)
st.dataframe(
    _style_workouts_table(wo_df, selected_year),
    use_container_width=True,
    hide_index=True,
    height=390,
)

with st.expander("View Exercise -> Tier Classification (for this year)"):
    if not df_s_yr.empty:
        tier_ref = (
            df_s_yr.groupby(["muscle_group", "tier", "exercise"], as_index=False)
            .size()
            .rename(columns={"size": "sets"})
            .sort_values(["muscle_group", "tier", "sets"], ascending=[True, True, False])
        )
        st.dataframe(tier_ref, use_container_width=True, hide_index=True)
    else:
        st.write("No strength sets logged in this year.")
