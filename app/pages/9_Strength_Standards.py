from __future__ import annotations

import math
from datetime import date
from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

try:
    from src.config import DB_PATH
except Exception:
    DB_PATH = Path("data/warehouse/workouts.db")

st.set_page_config(page_title="Strength Standards", layout="wide")
st.title("Strength Standards (Symmetric Strength)")
st.caption("Compare your best sets against Symmetric Strength standards by bodyweight (kg), age, sex, rep count, and date range.")

# 8 Symmetric Strength benchmark tiers (Score -> Wilks = Score * 4)
TIERS = [
    ("Untrained", 30.0, "#673ab7", "#ffffff"),
    ("Novice", 45.0, "#3f51b5", "#ffffff"),
    ("Intermediate", 60.0, "#00897b", "#ffffff"),
    ("Proficient", 75.0, "#43a047", "#ffffff"),
    ("Advanced", 87.5, "#fbc02d", "#111111"),
    ("Exceptional", 100.0, "#fb8c00", "#ffffff"),
    ("Elite", 112.5, "#e53935", "#ffffff"),
    ("World class", 125.0, "#880e4f", "#ffffff"),
]

# 14 Symmetric Strength lifts mapped to your canonical_exercise_id(s) in workouts.db
# Ratios are relative to Deadlift (male / female) per Symmetric Strength's published methodology.
LIFTS = [
    {"label": "Back Squat", "cids": ["barbell_back_squat"], "ratio_m": 0.870, "ratio_f": 0.840, "bw_lift": False},
    {"label": "Front Squat", "cids": ["barbell_front_squat"], "ratio_m": 0.696, "ratio_f": 0.672, "bw_lift": False},
    {"label": "Deadlift", "cids": ["barbell_deadlift"], "ratio_m": 1.000, "ratio_f": 1.000, "bw_lift": False},
    {"label": "Sumo Deadlift", "cids": ["sumo_deadlift"], "ratio_m": 1.000, "ratio_f": 1.000, "bw_lift": False},
    {"label": "Power Clean", "cids": ["power_clean"], "ratio_m": 0.560, "ratio_f": 0.540, "bw_lift": False},
    {"label": "Bench Press", "cids": ["barbell_bench_press", "pause_barbell_bench_press"], "ratio_m": 0.650, "ratio_f": 0.570, "bw_lift": False},
    {"label": "Incline Bench Press", "cids": ["incline_barbell_bench_press"], "ratio_m": 0.533, "ratio_f": 0.467, "bw_lift": False},
    {"label": "Dip", "cids": ["dips", "tricep_dips"], "ratio_m": 0.692, "ratio_f": 0.590, "bw_lift": True, "bw_offset": 0.52},
    {"label": "Overhead Press", "cids": ["barbell_overhead_press"], "ratio_m": 0.422, "ratio_f": 0.370, "bw_lift": False},
    {"label": "Push Press", "cids": ["barbell_push_press"], "ratio_m": 0.561, "ratio_f": 0.492, "bw_lift": False},
    {"label": "Snatch Press", "cids": ["snatch_press"], "ratio_m": 0.338, "ratio_f": 0.296, "bw_lift": False},
    {"label": "Chin-up", "cids": ["chin_up"], "ratio_m": 0.584, "ratio_f": 0.490, "bw_lift": True, "bw_offset": 0.50},
    {"label": "Pull-up", "cids": ["pull_up", "pull_up_neutral_grip"], "ratio_m": 0.561, "ratio_f": 0.470, "bw_lift": True, "bw_offset": 0.50},
    {"label": "Pendlay Row", "cids": ["pendlay_row", "barbell_bent_over_row"], "ratio_m": 0.561, "ratio_f": 0.492, "bw_lift": False},
]


def _wilks_coeff(bw_kg: float, sex: str) -> float:
    x = max(40.0, min(200.0, float(bw_kg)))
    if sex == "Male":
        a, b, c, d, e, f = -216.0475144, 16.2606339, -0.002388645, -0.00113732, 7.01863e-06, -1.291e-08
    else:
        a, b, c, d, e, f = 594.31747775582, -27.23842536447, 0.82112226871, -0.00930733913, 4.731582e-05, -9.054e-08
    return 500.0 / (a + b * x + c * (x ** 2) + d * (x ** 3) + e * (x ** 4) + f * (x ** 5))


def _wathan_factor(reps: int) -> float:
    if reps <= 1:
        return 1.0
    return (48.8 + 53.8 * math.exp(-0.075 * reps)) / 100.0


def _age_factor(age: int) -> float:
    """Symmetric Strength adjusts standards for lifters under 23 or over 40."""
    if 23 <= age <= 40:
        return 1.0
    if age < 23:
        # Gradual ramp up to 23 (~2.5% per year below 23, capped)
        return max(0.70, 1.0 - (23 - age) * 0.025)
    # Masters adjustment above 40 (~0.8% per year from 40-60, steeper after)
    return max(0.50, 1.0 - (age - 40) * 0.0085)


def _standard_weight_kg(
    lift: dict,
    tier_score: float,
    bw_kg: float,
    age: int,
    sex: str,
    reps: int,
) -> float:
    wc = _wilks_coeff(bw_kg, sex)
    wf = _wathan_factor(reps)
    af = _age_factor(age)
    total_div = 2.52 if sex == "Male" else 2.41  # 1 + sq/dl + bp/dl

    # Total 1RM implied by Wilks = tier_score * 4, adjusted for age
    implied_total_1rm = ((tier_score * 4.0) / wc) * af
    implied_dl_1rm = implied_total_1rm / total_div
    ratio = lift["ratio_m"] if sex == "Male" else lift["ratio_f"]

    if not lift["bw_lift"]:
        val = implied_dl_1rm * ratio * wf
        return round(val)

    # Bodyweight lifts (Dip, Chin-up, Pull-up): Symmetric Strength reports added weight (can be negative = assisted)
    # Total effective load = BW + added; curve blends BW baseline with Wilks-scaled strength
    base_1rm = implied_dl_1rm * ratio
    bw_blend = bw_kg * lift.get("bw_offset", 0.50) * (1.0 - (tier_score / 125.0))
    total_target_rm = (base_1rm + bw_blend) * wf
    added_kg = total_target_rm - bw_kg
    return round(added_kg)


@st.cache_data(ttl=300)
def load_data(db_path_str: str) -> tuple[pd.DataFrame, float]:
    conn = sqlite3.connect(db_path_str)
    try:
        cols_info = conn.execute("pragma table_info(silver_strength_sets)").fetchall()
        has_cid = any(c[1] == "canonical_exercise_id" for c in cols_info)
        cid_expr = "canonical_exercise_id" if has_cid else "lower(coalesce(canonical_exercise_name, raw_exercise_name))"
        df = pd.read_sql_query(
            f"""
            select
                workout_date
                , {cid_expr} as canonical_exercise_id
                , coalesce(canonical_exercise_name, raw_exercise_name) as exercise
                , reps
                , weight_kg
                , is_warmup
            from silver_strength_sets
            where workout_date is not null
            """,
            conn,
        )
        bw_row = conn.execute(
            """
            select coalesce(bodyweight_7d_avg_kg, bodyweight_kg)
            from silver_daily_metrics
            where bodyweight_kg is not null or bodyweight_7d_avg_kg is not null
            order by metric_date desc
            limit 1
            """
        ).fetchone()
    finally:
        conn.close()

    latest_bw = float(bw_row[0]) if (bw_row and bw_row[0] is not None) else 85.0
    if not df.empty:
        df["workout_date"] = pd.to_datetime(df["workout_date"], errors="coerce").dt.date
        df["reps"] = pd.to_numeric(df["reps"], errors="coerce").fillna(0).astype(int)
        df["weight_kg"] = pd.to_numeric(df["weight_kg"], errors="coerce")
        df = df.dropna(subset=["workout_date"])
    return df, round(latest_bw, 1)


def _fmt_kg(val: float | None) -> str:
    if val is None or pd.isna(val):
        return "—"
    if float(val).is_integer():
        return f"{int(val)}"
    return f"{val:.1f}"


if not DB_PATH.exists():
    st.error(f"Database not found at `{DB_PATH}`. Run `python -m src.pipeline` first.")
    st.stop()

df_all, default_bw = load_data(str(DB_PATH))

# Sidebar inputs
with st.sidebar:
    st.header("Lifter Profile & Filters")
    bw_kg = st.number_input("Bodyweight (kg)", min_value=40.0, max_value=200.0, value=default_bw, step=0.5)
    age = st.number_input("Age", min_value=14, max_value=90, value=37, step=1)
    sex = st.selectbox("Sex", options=["Male", "Female"], index=0)
    target_reps = st.slider("Rep Max Target", min_value=1, max_value=15, value=5)
    rep_match_mode = st.radio(
        "Rep matching",
        options=["At least N reps (>= N)", "Exact N reps (= N)"],
        index=0,
        help="'>= N' credits a heavier set done for more reps (e.g., 6 reps counts toward your 5RM).",
    )
    exclude_warmups = st.checkbox("Exclude warmup sets", value=True)

    if not df_all.empty:
        min_d = df_all["workout_date"].min()
        max_d = df_all["workout_date"].max()
    else:
        min_d = date(2022, 1, 1)
        max_d = date.today()

    date_range = st.date_input(
        "Date Range",
        value=(min_d, max_d),
        min_value=min_d,
        max_value=max_d,
    )

if isinstance(date_range, tuple) and len(date_range) == 2:
    start_d, end_d = date_range
else:
    start_d, end_d = min_d, max_d

df_f = df_all.copy()
if not df_f.empty:
    df_f = df_f[(df_f["workout_date"] >= start_d) & (df_f["workout_date"] <= end_d)]
    if exclude_warmups:
        df_f = df_f[df_f["is_warmup"] == 0]
    if rep_match_mode.startswith("Exact"):
        df_f = df_f[df_f["reps"] == target_reps]
    else:
        df_f = df_f[df_f["reps"] >= target_reps]

# Compute standards matrix + user's best lift per column
lift_labels = [l["label"] for l in LIFTS]
standards_data: dict[str, list[float]] = {}
user_best: dict[str, float | None] = {}
current_level_str: dict[str, str] = {}
next_level_str: dict[str, str] = {}
achieved_tier_idx: dict[str, int] = {}

for lift in LIFTS:
    lbl = lift["label"]
    col_vals = [
        _standard_weight_kg(lift, score, bw_kg, age, sex, target_reps)
        for _, score, _, _ in TIERS
    ]
    standards_data[lbl] = col_vals

    # Pull user's best weight for this lift in the filtered window
    best_w = None
    if not df_f.empty:
        sub = df_f[df_f["canonical_exercise_id"].isin(lift["cids"])]
        if not sub.empty and sub["weight_kg"].notna().any():
            best_w = float(sub["weight_kg"].max())
    user_best[lbl] = best_w

    if best_w is None:
        achieved_tier_idx[lbl] = -1
        current_level_str[lbl] = "—"
        next_level_str[lbl] = f"{TIERS[0][0]}, {int(col_vals[0])}kg"
    else:
        idx = -1
        for i, threshold in enumerate(col_vals):
            if best_w >= threshold:
                idx = i
        achieved_tier_idx[lbl] = idx
        if idx == -1:
            current_level_str[lbl] = "Subpar"
            next_level_str[lbl] = f"{TIERS[0][0]}, {int(col_vals[0])}kg"
        elif idx == len(TIERS) - 1:
            current_level_str[lbl] = f"{TIERS[idx][0]}, {int(col_vals[idx])}kg"
            next_level_str[lbl] = "Max tier reached"
        else:
            current_level_str[lbl] = f"{TIERS[idx][0]}, {int(col_vals[idx])}kg"
            next_level_str[lbl] = f"{TIERS[idx + 1][0]}, {int(col_vals[idx + 1])}kg"

# 1. Top Summary Table
summary_df = pd.DataFrame(
    [
        {lbl: _fmt_kg(user_best[lbl]) for lbl in lift_labels},
        current_level_str,
        next_level_str,
    ],
    index=[f"{target_reps} rep max (kg)", "Current level", "Next level"],
)
summary_df.index.name = "Exercise"

st.subheader(f"Your {target_reps}-Rep Max Summary ({start_d} to {end_d})")
st.dataframe(summary_df, use_container_width=True)

# 2. Bottom Standards Matrix with Tier Highlighting
tier_names = [t[0] for t in TIERS]
matrix_df = pd.DataFrame(standards_data, index=tier_names)
matrix_df.index.name = "Level"


def _style_standards(df_mat: pd.DataFrame):
    styles = pd.DataFrame("", index=df_mat.index, columns=df_mat.columns)
    for col in df_mat.columns:
        max_idx = achieved_tier_idx[col]
        for r_idx, (t_name, _, bg_hex, fg_hex) in enumerate(TIERS):
            if r_idx <= max_idx:
                styles.loc[t_name, col] = (
                    f"background-color: {bg_hex}; color: {fg_hex}; font-weight: 600;"
                )
    return styles


st.subheader(f"Symmetric Strength {target_reps}RM Standards — {bw_kg:.1f} kg, Age {age}, {sex}")
st.dataframe(
    matrix_df.style.apply(_style_standards, axis=None).format("{:.0f}"),
    use_container_width=True,
    height=320,
)

st.caption(
    "Note: For bodyweight lifts (Dip, Chin-up, Pull-up), values represent added weight in kg "
    "(0 = bodyweight, negative = assisted). Standards are computed using Symmetric Strength's "
    "Wilks + Wathan formula model."
)
