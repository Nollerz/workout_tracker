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

st.set_page_config(page_title="Running Performance", layout="wide")
filters = render_global_sidebar()
if not filters:
    st.stop()

st.title("3. Running Performance")
ramp_warn = float(load_precedence_config()["matching_rules"].get("weekly_km_ramp_warning_pct", 15.0))

fitbit_sql = "" if filters["include_fitbit"] else "and primary_source != 'fitbit'"

runs = query_df(
    f"""
    select *
    from gold_running_sessions
    where activity_date between ? and ?
        {fitbit_sql}
    order by activity_date
    """,
    (filters["start_date"], filters["end_date"]),
)

if runs.empty:
    st.warning("No running sessions found for the selected filter window.")
    st.stop()

runs["date"] = pd.to_datetime(runs["activity_date"])
runs["year"] = runs["date"].dt.year
runs["week_start"] = runs["date"] - pd.to_timedelta(runs["date"].dt.dayofweek, unit="D")

def fmt_pace(val: float | None) -> str:
    if val is None or pd.isna(val) or val <= 0:
        return "-"
    mins = int(val)
    secs = int(round((val - mins) * 60))
    if secs == 60:
        mins += 1
        secs = 0
    return f"{mins}:{secs:02d} /km"

tot_km = float(runs["distance_km"].fillna(0).sum())
avg_pace = float(runs["avg_pace_min_per_km"].dropna().mean()) if runs["avg_pace_min_per_km"].notna().any() else None
avg_hr = float(runs["avg_hr_bpm"].dropna().mean()) if runs["avg_hr_bpm"].notna().any() else None
longest_km = float(runs["distance_km"].max())

c1, c2, c3, c4 = st.columns(4)
c1.metric("Total Distance", f"{tot_km:.1f} km")
c2.metric("Run Sessions", f"{len(runs)}")
c3.metric("Average Pace", fmt_pace(avg_pace))
c4.metric("Longest Run", f"{longest_km:.1f} km")

st.divider()

# Weekly distance & ramp rate
st.subheader("Weekly Volume (km) & Ramp-Rate Monitor")
wk = runs.groupby("week_start", as_index=False)["distance_km"].sum().sort_values("week_start")
wk["rolling_4w_km"] = wk["distance_km"].rolling(4, min_periods=1).mean().round(1)
wk["prev_4w_avg"] = wk["rolling_4w_km"].shift(1)
wk["ramp_pct"] = ((wk["distance_km"] - wk["prev_4w_avg"]) / wk["prev_4w_avg"] * 100.0).round(1)
wk["flag"] = wk["ramp_pct"].apply(lambda x: "High Ramp" if pd.notna(x) and x > ramp_warn else "Normal")

fig_wk = px.bar(
    wk,
    x="week_start",
    y="distance_km",
    color="flag",
    color_discrete_map={"Normal": "#16a34a", "High Ramp": "#dc2626"},
    labels={"week_start": "Week", "distance_km": "Distance (km)", "flag": "Ramp Status"},
)
fig_wk.add_trace(
    go.Scatter(
        x=wk["week_start"],
        y=wk["rolling_4w_km"],
        mode="lines",
        name="4-Week Rolling Avg (km)",
        line=dict(color="#111827", width=2.5),
    )
)
fig_wk.update_layout(height=360)
st.plotly_chart(fig_wk, use_container_width=True)

# Aerobic efficiency & HR Zones
col_ae, col_hr = st.columns([1.3, 1])

with col_ae:
    st.subheader("Aerobic Efficiency Trend (Metres per Heartbeat)")
    ae_df = runs.dropna(subset=["aerobic_efficiency_index"]).copy()
    if not ae_df.empty:
        fig_ae = px.scatter(
            ae_df,
            x="date",
            y="aerobic_efficiency_index",
            color="workout_intent",
            hover_data=["distance_km", "avg_pace_min_per_km", "avg_hr_bpm", "primary_source"],
            labels={
                "date": "Date",
                "aerobic_efficiency_index": "Efficiency Index (m/beat)",
                "workout_intent": "Session Intent",
            },
        )
        ae_df["rolling_ae"] = ae_df["aerobic_efficiency_index"].rolling(8, min_periods=2).mean()
        fig_ae.add_trace(
            go.Scatter(
                x=ae_df["date"],
                y=ae_df["rolling_ae"],
                mode="lines",
                name="8-Run Rolling Trend",
                line=dict(color="#111827", width=2),
            )
        )
        fig_ae.update_layout(height=360)
        st.plotly_chart(fig_ae, use_container_width=True)
    else:
        st.info("No runs with both pace and heart rate data in this range.")

with col_hr:
    st.subheader("HR Zone Distribution (80/20 Check)")
    z_cols = ["hr_zone_1_min", "hr_zone_2_min", "hr_zone_3_min", "hr_zone_4_min", "hr_zone_5_min"]
    z_totals = runs[z_cols].sum()
    if z_totals.sum() > 0:
        z_df = pd.DataFrame({
            "Zone": ["Z1 Recovery", "Z2 Aerobic", "Z3 Tempo", "Z4 Threshold", "Z5 VO2 Max"],
            "Minutes": z_totals.values,
        })
        z_df["Share (%)"] = (z_df["Minutes"] / z_df["Minutes"].sum() * 100.0).round(1)
        easy_pct = z_df.loc[z_df["Zone"].isin(["Z1 Recovery", "Z2 Aerobic"]), "Share (%)"].sum()
        st.metric("Easy (Z1 + Z2) Share", f"{easy_pct:.1f}%", delta=f"{easy_pct - 80.0:+.1f}% vs 80% target")
        fig_z = px.bar(
            z_df,
            x="Zone",
            y="Share (%)",
            text="Share (%)",
            color="Zone",
            color_discrete_sequence=["#94a3b8", "#16a34a", "#f59e0b", "#ea580c", "#dc2626"],
        )
        fig_z.update_layout(height=280, showlegend=False)
        st.plotly_chart(fig_z, use_container_width=True)
    else:
        st.info("HR zone minutes are not populated in the selected dataset.")

# Best efforts by standard distance bucket per year
st.divider()
st.subheader("Best Efforts by Distance Band & Year")
bands = [
    ("5 km (4.8-5.5 km)", 4.8, 5.5),
    ("10 km (9.7-10.5 km)", 9.7, 10.5),
    ("Half Marathon (20.8-21.6 km)", 20.8, 21.6),
]
be_rows = []
for yr, ygrp in runs.groupby("year"):
    row = {"Year": int(yr)}
    for label, lo, hi in bands:
        sub = ygrp[(ygrp["distance_km"] >= lo) & (ygrp["distance_km"] <= hi)].dropna(subset=["avg_pace_min_per_km"])
        if not sub.empty:
            best = sub.loc[sub["avg_pace_min_per_km"].idxmin()]
            row[label] = f"{fmt_pace(best['avg_pace_min_per_km'])} ({best['duration_min']:.1f} min)"
        else:
            row[label] = "-"
    be_rows.append(row)

st.dataframe(pd.DataFrame(be_rows).sort_values("Year", ascending=False), use_container_width=True, hide_index=True)
