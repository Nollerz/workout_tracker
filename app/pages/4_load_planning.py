import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from app.utils.data_loader import query_df
from app.utils.sidebar import render_global_sidebar

st.set_page_config(page_title="Load & Future Planning", layout="wide")
filters = render_global_sidebar()
if not filters:
    st.stop()

st.title("4. Load & Future Planning")

fitbit_sql = "" if filters["include_fitbit"] else "and primary_source != 'fitbit'"

acts = query_df(
    f"""
    select
        activity_date
        , modality
        , coalesce(duration_min, 0.0) as duration_min
        , coalesce(distance_km, 0.0) as distance_km
        , avg_hr_bpm
        , working_set_count
    from silver_activities
    where activity_date between ? and ?
        {fitbit_sql}
    order by activity_date
    """,
    (filters["start_date"], filters["end_date"]),
)

daily = query_df(
    f"""
    select
        metric_date
        , primary_source
        , steps
        , resting_hr_bpm
        , sleep_hours
        , bodyweight_kg
        , bodyweight_7d_avg_kg
    from silver_daily_metrics
    where metric_date between ? and ?
        {fitbit_sql}
    order by metric_date
    """,
    (filters["start_date"], filters["end_date"]),
)

if acts.empty:
    st.warning("No activity data available for load calculation.")
    st.stop()

# Simple transparent session load score (duration * intensity factor)
def _session_load(row) -> float:
    dur = float(row["duration_min"] or 0.0)
    if row["modality"] == "run":
        hr_factor = (float(row["avg_hr_bpm"]) / 145.0) if pd.notna(row["avg_hr_bpm"]) else 1.0
        return round(dur * hr_factor, 1)
    sets = float(row["working_set_count"] or 0)
    return round(max(dur * 0.75, sets * 3.0), 1)

acts["load_score"] = acts.apply(_session_load, axis=1)
daily_load = acts.groupby("activity_date")["load_score"].sum().reset_index()
daily_load["date"] = pd.to_datetime(daily_load["activity_date"])

full_idx = pd.date_range(daily_load["date"].min(), daily_load["date"].max(), freq="D")
load_ts = pd.DataFrame({"date": full_idx}).merge(daily_load[["date", "load_score"]], on="date", how="left").fillna(0.0)
load_ts["acute_7d"] = load_ts["load_score"].ewm(span=7, adjust=False).mean().round(1)
load_ts["chronic_28d"] = load_ts["load_score"].ewm(span=28, adjust=False).mean().round(1)
load_ts["acwr"] = np.where(load_ts["chronic_28d"] > 1.0, (load_ts["acute_7d"] / load_ts["chronic_28d"]).round(2), np.nan)

latest_acwr = load_ts["acwr"].dropna().iloc[-1] if load_ts["acwr"].notna().any() else None
st.subheader("Combined Acute vs. Chronic Training Load")
c1, c2, c3 = st.columns(3)
c1.metric("Current 7d Acute Load", f"{load_ts['acute_7d'].iloc[-1]:.1f}")
c2.metric("Current 28d Chronic Load", f"{load_ts['chronic_28d'].iloc[-1]:.1f}")
c3.metric("Acute : Chronic Ratio", f"{latest_acwr:.2f}" if latest_acwr is not None else "-")

fig_load = go.Figure()
fig_load.add_trace(go.Scatter(x=load_ts["date"], y=load_ts["chronic_28d"], name="Chronic Load (28d EWMA)", line=dict(color="#2563eb", width=2.5)))
fig_load.add_trace(go.Scatter(x=load_ts["date"], y=load_ts["acute_7d"], name="Acute Load (7d EWMA)", line=dict(color="#ea580c", width=2)))
fig_load.update_layout(height=340, xaxis_title="Date", yaxis_title="Load Units")
st.plotly_chart(fig_load, use_container_width=True)

# Relative strength + Passive context
col_rs, col_pass = st.columns(2)

with col_rs:
    st.subheader("Relative Strength (e1RM / 7d Bodyweight)")
    warmup_sql = "and s.is_warmup = 0" if filters["exclude_warmups"] else ""
    rs_df = query_df(
        f"""
        select
            s.workout_date
            , coalesce(s.canonical_exercise_name, s.raw_exercise_name) as exercise_name
            , max(s.e1rm_kg) as best_e1rm_kg
            , d.bodyweight_7d_avg_kg
        from silver_strength_sets as s
        inner join silver_daily_metrics as d
            on s.workout_date = d.metric_date
        where s.workout_date between ? and ?
            and d.bodyweight_7d_avg_kg is not null
            {warmup_sql}
        group by
            s.workout_date
            , coalesce(s.canonical_exercise_name, s.raw_exercise_name)
            , d.bodyweight_7d_avg_kg
        order by s.workout_date
        """,
        (filters["start_date"], filters["end_date"]),
    )
    if not rs_df.empty:
        rs_df["rel_strength"] = (rs_df["best_e1rm_kg"] / rs_df["bodyweight_7d_avg_kg"]).round(2)
        ex_list = rs_df.groupby("exercise_name")["workout_date"].count().sort_values(ascending=False).index.tolist()
        sel_rs = st.selectbox("Key Lift", options=ex_list, index=0)
        sub_rs = rs_df[rs_df["exercise_name"] == sel_rs]
        fig_rs = px.line(
            sub_rs,
            x="workout_date",
            y="rel_strength",
            markers=True,
            labels={"workout_date": "Date", "rel_strength": "e1RM / Bodyweight (kg/kg)"},
        )
        fig_rs.update_layout(height=320)
        st.plotly_chart(fig_rs, use_container_width=True)
    else:
        st.info("Requires overlapping strength logs and daily bodyweight readings (kg).")

with col_pass:
    st.subheader("Passive Recovery Context")
    if not daily.empty:
        metric_choice = st.selectbox(
            "Passive Metric",
            options=["bodyweight_7d_avg_kg", "resting_hr_bpm", "sleep_hours", "steps"],
            format_func=lambda x: {
                "bodyweight_7d_avg_kg": "Bodyweight 7d Avg (kg)",
                "resting_hr_bpm": "Resting Heart Rate (bpm)",
                "sleep_hours": "Sleep Duration (hours)",
                "steps": "Daily Steps",
            }[x],
        )
        p_df = daily.dropna(subset=[metric_choice]).copy()
        fig_p = px.line(
            p_df,
            x="metric_date",
            y=metric_choice,
            color="primary_source",
            labels={"metric_date": "Date", metric_choice: metric_choice, "primary_source": "Source"},
        )
        fig_p.update_layout(height=320)
        st.plotly_chart(fig_p, use_container_width=True)
    else:
        st.info("No passive daily metrics found in this range.")

# Goal burndown tracker
st.divider()
st.subheader("Annual Goal Burndown Planner")
g1, g2, g3 = st.columns(3)
target_year = g1.number_input("Target Year", min_value=2020, max_value=2030, value=int(pd.to_datetime(filters["end_date"]).year))
annual_km_goal = g2.number_input("Annual Running Target (km)", min_value=100, max_value=5000, value=1000, step=50)
annual_str_goal = g3.number_input("Annual Strength Sessions Target", min_value=20, max_value=365, value=150, step=5)

yr_acts = acts[pd.to_datetime(acts["activity_date"]).dt.year == target_year]
ytd_km = float(yr_acts.loc[yr_acts["modality"] == "run", "distance_km"].sum())
ytd_str = int((yr_acts["modality"] == "strength").sum())

b1, b2 = st.columns(2)
with b1:
    st.metric(
        f"{target_year} Running Progress",
        f"{ytd_km:.1f} / {annual_km_goal} km",
        delta=f"{ytd_km / annual_km_goal * 100:.1f}% complete",
    )
    st.progress(min(ytd_km / max(annual_km_goal, 1), 1.0))
with b2:
    st.metric(
        f"{target_year} Strength Progress",
        f"{ytd_str} / {annual_str_goal} sessions",
        delta=f"{ytd_str / annual_str_goal * 100:.1f}% complete",
    )
    st.progress(min(ytd_str / max(annual_str_goal, 1), 1.0))
