import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st
from app.utils.data_loader import database_exists
from src.pipeline import run_pipeline

st.set_page_config(
    page_title="Training Analytics Warehouse",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("Training Analytics Warehouse")
st.caption("Unified multi-year strength, running, and passive health reporting.")

if not database_exists():
    st.info(
        "No SQLite warehouse found at data/warehouse/workouts.db. "
        "Run `python -m src.pipeline --sample` from the terminal or click below to generate the sample database."
    )
    if st.button("Initialize Sample Warehouse", type="primary"):
        result = run_pipeline(use_sample=True)
        st.success(f"Sample warehouse created with {result['silver']['silver_activities']} deduplicated sessions.")
        st.rerun()
else:
    st.markdown(
        """
        Use the navigation menu on the left to move across the five report views:

        1. **Overview & Consistency** -- Active days, streaks, annual heatmap, and multi-year monthly cadence.
        2. **Strength Progression** -- Canonical e1RM curves (kg), rep-max tables, weekly muscle volume, and stagnation alerts.
        3. **Running Performance** -- Weekly distance (km), ramp-rate flags, aerobic efficiency, best efforts, and HR zone split.
        4. **Load & Future Planning** -- Combined acute/chronic load, relative strength (kg/kg), passive context overlay, and goal burndown.
        5. **Data Health & Audit** -- Source coverage timeline, deduplication match log, and unmapped exercise queue.
        """
    )
