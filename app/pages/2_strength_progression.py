import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from app.utils.data_loader import query_df
from app.utils.sidebar import render_global_sidebar
from src.config import load_precedence_config

st.set_page_config(page_title="Strength Progression", layout="wide")
filters = render_global_sidebar()
if not filters:
    st.stop()

st.title("2. Strength Progression")
cfg = load_precedence_config()["matching_rules"]
target_min = cfg.get("default_weekly_set_target_min", 10)
target_max = cfg.get("default_weekly_set_target_max", 20)

warmup_sql = "and s.is_warmup = 0" if filters["exclude_warmups"] else ""

sets_df = query_df(
    f"""
    select
        s.workout_date
        , s.source_app
        , coalesce(s.canonical_exercise_id, lower(replace(s.raw_exercise_name, ' ', '_'))) as exercise_id
        , coalesce(s.canonical_exercise_name, s.raw_exercise_name) as exercise_name
        , coalesce(s.primary_muscle, 'unmapped') as primary_muscle
        , s.reps
        , s.weight_kg
        , s.volume_kg
        , s.e1rm_kg
        , s.rpe
        , s.is_warmup
    from silver_strength_sets as s
    where s.workout_date between ? and ?
        {warmup_sql}
    order by s.workout_date
    """,
    (filters["start_date"], filters["end_date"]),
)

if sets_df.empty:
    st.warning("No strength set logs available in the selected window.")
    st.stop()

sets_df["date"] = pd.to_datetime(sets_df["workout_date"])

# Exercise progression selector
ex_options = (
    sets_df.groupby("exercise_name")["workout_date"]
    .count()
    .sort_values(ascending=False)
    .index.tolist()
)
selected_ex = st.selectbox("Select Canonical Exercise", options=ex_options, index=0)
ex_df = sets_df[sets_df["exercise_name"] == selected_ex].copy()

daily_ex = (
    ex_df.groupby(["workout_date", "source_app"], as_index=False)
    .agg(
        best_e1rm_kg=("e1rm_kg", "max"),
        top_weight_kg=("weight_kg", "max"),
        working_sets=("reps", "count"),
        session_volume_kg=("volume_kg", "sum"),
    )
    .sort_values("workout_date")
)

all_time_pr = daily_ex["best_e1rm_kg"].max()
latest_e1rm = daily_ex.iloc[-1]["best_e1rm_kg"]
m1, m2, m3, m4 = st.columns(4)
m1.metric("All-Time Best e1RM", f"{all_time_pr:.1f} kg")
m2.metric("Latest Session e1RM", f"{latest_e1rm:.1f} kg")
m3.metric("Top Weight Logged", f"{daily_ex['top_weight_kg'].max():.1f} kg")
m4.metric("Sessions Logged", f"{len(daily_ex)}")

fig_e1rm = px.scatter(
    daily_ex,
    x="workout_date",
    y="best_e1rm_kg",
    color="source_app",
    title=f"{selected_ex} -- Estimated 1RM Progression (kg)",
    labels={"workout_date": "Date", "best_e1rm_kg": "Best e1RM (kg)", "source_app": "Source App"},
)
fig_e1rm.add_trace(
    go.Scatter(
        x=daily_ex["workout_date"],
        y=daily_ex["best_e1rm_kg"],
        mode="lines",
        name="Trend",
        line=dict(color="#94a3b8", width=1.5),
        showlegend=False,
    )
)
fig_e1rm.add_hline(
    y=all_time_pr,
    line_dash="dash",
    line_color="#dc2626",
    annotation_text=f"All-Time PR: {all_time_pr:.1f} kg",
)
fig_e1rm.update_layout(height=380)
st.plotly_chart(fig_e1rm, use_container_width=True)

# Rep-max table & Weekly muscle volume
col_rm, col_vol = st.columns([1, 1.5])

with col_rm:
    st.subheader("Rep-Max Table (kg)")
    rep_buckets = [1, 3, 5, 8, 10, 12]
    rm_rows = []
    for r in rep_buckets:
        sub = ex_df[ex_df["reps"] >= r]
        if not sub.empty:
            best_row = sub.loc[sub["weight_kg"].idxmax()]
            rm_rows.append({
                "Rep Target": f"{r}RM",
                "Best Weight (kg)": round(float(best_row["weight_kg"]), 1),
                "Actual Reps": int(best_row["reps"]),
                "Date": best_row["workout_date"],
                "Source": best_row["source_app"],
            })
        else:
            rm_rows.append({
                "Rep Target": f"{r}RM",
                "Best Weight (kg)": None,
                "Actual Reps": None,
                "Date": "-",
                "Source": "-",
            })
    st.dataframe(pd.DataFrame(rm_rows), use_container_width=True, hide_index=True)

with col_vol:
    st.subheader("Weekly Working Sets by Muscle Group")
    sets_df["week_start"] = sets_df["date"] - pd.to_timedelta(sets_df["date"].dt.dayofweek, unit="D")
    muscles = sorted(sets_df["primary_muscle"].unique().tolist())
    sel_muscle = st.selectbox("Muscle Group", options=muscles, index=0)
    m_vol = (
        sets_df[sets_df["primary_muscle"] == sel_muscle]
        .groupby("week_start")["reps"]
        .count()
        .reset_index(name="weekly_sets")
    )
    fig_vol = px.bar(
        m_vol,
        x="week_start",
        y="weekly_sets",
        labels={"week_start": "Week", "weekly_sets": "Working Sets"},
    )
    fig_vol.add_hrect(
        y0=target_min,
        y1=target_max,
        fillcolor="#16a34a",
        opacity=0.12,
        line_width=0,
        annotation_text=f"Target Band ({target_min}-{target_max} sets)",
    )
    fig_vol.update_layout(height=320)
    st.plotly_chart(fig_vol, use_container_width=True)

# Stagnation radar (last 8 weeks vs prior 8 weeks)
st.divider()
st.subheader("Stagnation Radar (Recent 8 Weeks vs Prior 8 Weeks)")
max_date = sets_df["date"].max()
recent_cut = max_date - pd.Timedelta(days=56)
prior_cut = max_date - pd.Timedelta(days=112)

radar_rows = []
for ex_name, grp in sets_df.groupby("exercise_name"):
    rec = grp[grp["date"] > recent_cut]
    pri = grp[(grp["date"] > prior_cut) & (grp["date"] <= recent_cut)]
    if len(rec) >= 2 and len(pri) >= 2:
        rec_best = float(rec["e1rm_kg"].max())
        pri_best = float(pri["e1rm_kg"].max())
        delta_kg = round(rec_best - pri_best, 2)
        delta_pct = round((delta_kg / pri_best) * 100.0, 1) if pri_best > 0 else 0.0
        status = "Progressing" if delta_pct >= 1.5 else ("Flat / Stagnant" if delta_pct > -1.5 else "Regressing")
        radar_rows.append({
            "Exercise": ex_name,
            "Prior 8w e1RM (kg)": round(pri_best, 1),
            "Recent 8w e1RM (kg)": round(rec_best, 1),
            "Delta (kg)": delta_kg,
            "Delta (%)": delta_pct,
            "Status": status,
        })

if radar_rows:
    st.dataframe(
        pd.DataFrame(radar_rows).sort_values("Delta (%)"),
        use_container_width=True,
        hide_index=True,
    )
else:
    st.info("Need at least 16 weeks of history with repeated lifts to populate the stagnation radar.")
