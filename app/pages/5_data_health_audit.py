import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import plotly.express as px
import streamlit as st
from app.utils.data_loader import query_df
from app.utils.sidebar import render_global_sidebar

st.set_page_config(page_title="Data Health & Audit", layout="wide")
filters = render_global_sidebar()
if not filters:
    st.stop()

st.title("5. Data Health & Audit")
st.caption("Inspect source coverage, deduplication matches, and unmapped exercise names.")

cov = query_df("select * from gold_source_coverage order by source_app, grain")
dedup = query_df("select * from silver_dedup_log order by activity_date desc")
unmapped = query_df("select * from gold_unmapped_exercises")
src_types = query_df(
    """
    select
        modality
        , primary_source
        , enriched_by_source
        , source_type
        , count(*) as sessions
    from silver_activities
    group by
        modality
        , primary_source
        , enriched_by_source
        , source_type
    order by modality, sessions desc
    """
)

c1, c2, c3 = st.columns(3)
c1.metric("Sources Ingested", f"{cov['source_app'].nunique() if not cov.empty else 0}")
c2.metric("Deduplication / Merge Events", f"{len(dedup)}")
c3.metric("Unmapped Exercises", f"{len(unmapped)}")

st.divider()

# Source Coverage Swimlane
st.subheader("Source Coverage Swimlane")
if not cov.empty:
    cov["label"] = cov["source_app"] + " (" + cov["grain"] + ")"
    fig_cov = px.timeline(
        cov,
        x_start="first_date",
        x_end="last_date",
        y="label",
        color="source_app",
        hover_data=["row_count"],
        labels={"label": "Source & Grain"},
    )
    fig_cov.update_yaxes(autorange="reversed")
    fig_cov.update_layout(height=340)
    st.plotly_chart(fig_cov, use_container_width=True)
    st.dataframe(cov[["source_app", "grain", "first_date", "last_date", "row_count"]], use_container_width=True, hide_index=True)

st.divider()

col_left, col_right = st.columns(2)
with col_left:
    st.subheader("Silver Session Lineage")
    st.dataframe(src_types, use_container_width=True, hide_index=True)

with col_right:
    st.subheader("Unmapped Exercise Queue")
    if unmapped.empty:
        st.success("All strength exercises are mapped to canonical IDs.")
    else:
        st.warning("Add these raw names to config/exercise_mapping.csv and re-run the pipeline.")
        st.dataframe(unmapped, use_container_width=True, hide_index=True)

st.divider()
st.subheader("Deduplication & Enrichment Audit Log")
if dedup.empty:
    st.info("No overlapping multi-source sessions detected.")
else:
    action_filter = st.multiselect(
        "Filter by Action",
        options=sorted(dedup["action"].unique().tolist()),
        default=sorted(dedup["action"].unique().tolist()),
    )
    st.dataframe(
        dedup[dedup["action"].isin(action_filter)],
        use_container_width=True,
        hide_index=True,
    )
