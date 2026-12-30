from datetime import date, timedelta
import streamlit as st
from app.utils.data_loader import database_exists, get_date_bounds
from src.pipeline import run_pipeline


def render_global_sidebar() -> dict | None:
    st.sidebar.title("Training Filters")

    if not database_exists():
        st.sidebar.warning("Warehouse database not found.")
        if st.sidebar.button("Build Sample Warehouse", type="primary"):
            run_pipeline(use_sample=True)
            st.cache_data.clear()
            st.rerun()
        return None

    min_d, max_d = get_date_bounds()

    preset = st.sidebar.selectbox(
        "Date Era / Window",
        options=["All-Time", "Last 12 Months", "YTD", "Last 90 Days", "Last 30 Days", "Custom"],
        index=0,
    )

    if preset == "Last 30 Days":
        start_d = max(min_d, max_d - timedelta(days=30))
        end_d = max_d
    elif preset == "Last 90 Days":
        start_d = max(min_d, max_d - timedelta(days=90))
        end_d = max_d
    elif preset == "YTD":
        start_d = max(min_d, date(max_d.year, 1, 1))
        end_d = max_d
    elif preset == "Last 12 Months":
        start_d = max(min_d, max_d - timedelta(days=365))
        end_d = max_d
    elif preset == "Custom":
        dr = st.sidebar.date_input(
            "Custom Range",
            value=(min_d, max_d),
            min_value=min_d,
            max_value=max_d,
        )
        if isinstance(dr, tuple) and len(dr) == 2:
            start_d, end_d = dr
        else:
            start_d, end_d = min_d, max_d
    else:
        start_d, end_d = min_d, max_d

    modality = st.sidebar.radio(
        "Modality",
        options=["Combined", "Strength", "Running"],
        index=0,
        horizontal=True,
    )

    st.sidebar.divider()
    st.sidebar.subheader("Calculation Toggles")
    exclude_warmups = st.sidebar.checkbox("Exclude warmup sets", value=True)
    include_fitbit = st.sidebar.checkbox("Include historical Fitbit data", value=True)

    st.sidebar.divider()
    if st.sidebar.button("Rebuild from Sample Data"):
        run_pipeline(use_sample=True)
        st.cache_data.clear()
        st.rerun()

    return {
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "modality": modality.lower(),
        "exclude_warmups": exclude_warmups,
        "include_fitbit": include_fitbit,
    }
