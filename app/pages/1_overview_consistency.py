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

st.set_page_config(page_title="Overview & Consistency", layout="wide")
filters = render_global_sidebar()
if not filters:
    st.stop()

st.title("1. Overview & Consistency")

where_clauses = ["a.activity_date between ? and ?"]
params = [filters["start_date"], filters["end_date"]]

if not filters["include_fitbit"]:
    where_clauses.append("a.primary_source != 'fitbit'")
if filters["modality"] == "strength":
    where_clauses.append("a.modality = 'strength'")
elif filters["modality"] == "running":
    where_clauses.append("a.modality = 'run'")

where_sql = " and ".join(where_clauses)

df = query_df(
    f"""
    select
        a.activity_id
        , a.activity_date
        , a.modality
        , a.primary_source
        , a.source_type
        , coalesce(a.duration_min, 0.0) as duration_min
        , coalesce(a.distance_km, 0.0) as distance_km
    from silver_activities as a
    where {where_sql}
    order by a.activity_date
    """,
    tuple(params),
)

if df.empty:
    st.warning("No activities match the selected filter range.")
    st.stop()

df["date"] = pd.to_datetime(df["activity_date"])
total_days = max((pd.to_datetime(filters["end_date"]) - pd.to_datetime(filters["start_date"])).days + 1, 1)
weeks = max(total_days / 7.0, 1.0)

active_days = df["activity_date"].nunique()
strength_count = int((df["modality"] == "strength").sum())
run_km = float(df.loc[df["modality"] == "run", "distance_km"].sum())
active_hours = float(df["duration_min"].sum() / 60.0)

# Weekly streak: consecutive ISO weeks with at least 2 active sessions
df["year_week"] = df["date"].dt.strftime("%G-W%V")
weekly_counts = df.groupby("year_week")["activity_id"].count()
all_weeks = pd.date_range(df["date"].min(), df["date"].max(), freq="W-MON").strftime("%G-W%V").unique()
streak = 0
for wk in reversed(all_weeks):
    if weekly_counts.get(wk, 0) >= 2:
        streak += 1
    else:
        break

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Active Days / Week", f"{active_days / weeks:.2f}")
c2.metric("Weekly Distance", f"{run_km / weeks:.1f} km")
c3.metric("Strength Sessions", f"{strength_count}")
c4.metric("Active Time", f"{active_hours:.1f} hrs")
c5.metric("Weekly Streak (>=2/wk)", f"{streak} wks")

st.divider()

# Annual calendar heatmap
st.subheader("Annual Activity Heatmap")
years = sorted(df["date"].dt.year.unique().tolist(), reverse=True)
selected_year = st.selectbox("Select Year", options=years, index=0)

yr_df = df[df["date"].dt.year == selected_year].copy()
daily_mod = (
    yr_df.groupby("activity_date")["modality"]
    .apply(lambda s: 3 if {"strength", "run"}.issubset(set(s)) else (1 if "strength" in set(s) else 2))
    .to_dict()
)

cal_dates = pd.date_range(f"{selected_year}-01-01", f"{selected_year}-12-31", freq="D")
cal_df = pd.DataFrame({"date": cal_dates})
cal_df["iso_date"] = cal_df["date"].dt.strftime("%Y-%m-%d")
cal_df["code"] = cal_df["iso_date"].map(lambda d: daily_mod.get(d, 0))
cal_df["dow"] = cal_df["date"].dt.dayofweek
cal_df["week_idx"] = ((cal_df["date"] - cal_dates[0]).dt.days + cal_dates[0].dayofweek) // 7

label_map = {0: "Rest", 1: "Strength", 2: "Run", 3: "Double Day"}
cal_df["label"] = cal_df["code"].map(label_map)

pivot_z = cal_df.pivot(index="dow", columns="week_idx", values="code").fillna(-1)
pivot_txt = cal_df.pivot(index="dow", columns="week_idx", values="iso_date").fillna("")
pivot_lbl = cal_df.pivot(index="dow", columns="week_idx", values="label").fillna("")

hover_text = [
    [f"{pivot_txt.iloc[r, c]}: {pivot_lbl.iloc[r, c]}" if pivot_txt.iloc[r, c] else "" for c in range(pivot_z.shape[1])]
    for r in range(pivot_z.shape[0])
]

colorscale = [
    [0.0, "#f0f2f6"],
    [0.25, "#e2e8f0"],
    [0.5, "#2563eb"],
    [0.75, "#16a34a"],
    [1.0, "#9333ea"],
]

fig_cal = go.Figure(
    data=go.Heatmap(
        z=pivot_z.values,
        text=hover_text,
        hoverinfo="text",
        colorscale=colorscale,
        zmin=-1,
        zmax=3,
        showscale=False,
        xgap=3,
        ygap=3,
    )
)
fig_cal.update_layout(
    height=210,
    margin=dict(l=40, r=10, t=10, b=10),
    yaxis=dict(
        tickmode="array",
        tickvals=[0, 1, 2, 3, 4, 5, 6],
        ticktext=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        autorange="reversed",
    ),
    xaxis=dict(showticklabels=False),
)
st.plotly_chart(fig_cal, use_container_width=True)
st.caption("Legend: Light Grey = Rest | Blue = Strength | Green = Run | Purple = Double Day")

# Monthly cadence + modality split
col_left, col_right = st.columns(2)

with col_left:
    st.subheader("Monthly Sessions & Rolling Trend")
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    monthly = df.groupby(["month", "modality"])["activity_id"].count().reset_index(name="sessions")
    monthly_tot = df.groupby("month")["activity_id"].count().reset_index(name="total_sessions").sort_values("month")
    monthly_tot["rolling_3m"] = monthly_tot["total_sessions"].rolling(3, min_periods=1).mean()

    fig_m = px.bar(
        monthly,
        x="month",
        y="sessions",
        color="modality",
        color_discrete_map={"strength": "#2563eb", "run": "#16a34a"},
        labels={"month": "Month", "sessions": "Sessions", "modality": "Modality"},
    )
    fig_m.add_trace(
        go.Scatter(
            x=monthly_tot["month"],
            y=monthly_tot["rolling_3m"],
            mode="lines",
            name="3-Month Rolling Avg",
            line=dict(color="#111827", width=2.5),
        )
    )
    fig_m.update_layout(height=360, barmode="stack")
    st.plotly_chart(fig_m, use_container_width=True)

with col_right:
    st.subheader("Weekly Active Time Split (Hours)")
    df["week_start"] = df["date"] - pd.to_timedelta(df["date"].dt.dayofweek, unit="D")
    wk_time = df.groupby(["week_start", "modality"])["duration_min"].sum().reset_index()
    wk_time["hours"] = wk_time["duration_min"] / 60.0
    fig_t = px.area(
        wk_time,
        x="week_start",
        y="hours",
        color="modality",
        color_discrete_map={"strength": "#2563eb", "run": "#16a34a"},
        labels={"week_start": "Week", "hours": "Hours", "modality": "Modality"},
    )
    fig_t.update_layout(height=360)
    st.plotly_chart(fig_t, use_container_width=True)
