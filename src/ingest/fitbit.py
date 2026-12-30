from pathlib import Path
import pandas as pd
from src.ingest.base import (
    utc_now_iso,
    normalize_date,
    normalize_timestamp,
    to_float,
    to_int,
    parse_pace_to_min_per_km,
)


def _classify_modality(raw_type: str) -> str:
    s = str(raw_type).lower()
    if "run" in s:
        return "run"
    if "weight" in s or "strength" in s or "workout" in s:
        return "strength"
    if "bike" in s or "cycl" in s:
        return "cycling"
    return "other"


def ingest_fitbit_activities(csv_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()
    for path in csv_paths:
        df = pd.read_csv(path)
        cols = {c.lower().strip(): c for c in df.columns}
        date_col = cols.get("date") or cols.get("activity_date") or cols.get("start_timestamp")
        type_col = cols.get("activity_type") or cols.get("activity name") or cols.get("modality")
        if not (date_col and type_col):
            continue

        dur_col = cols.get("duration_min") or cols.get("minutes")
        dist_col = cols.get("distance_km") or cols.get("distance")
        pace_col = cols.get("avg_pace_min_per_km")
        avg_hr_col = cols.get("avg_hr_bpm") or cols.get("average heart rate")
        max_hr_col = cols.get("max_hr_bpm")
        cal_col = cols.get("calories_kcal") or cols.get("calories")

        for idx, rec in df.iterrows():
            a_date = normalize_date(rec[date_col])
            a_ts = normalize_timestamp(rec[date_col])
            if not a_date:
                continue
            modality = _classify_modality(rec[type_col])
            dist_km = to_float(rec[dist_col]) if dist_col else None
            dur_min = to_float(rec[dur_col]) if dur_col else None
            pace = parse_pace_to_min_per_km(rec[pace_col]) if pace_col else None
            if pace is None and dist_km and dist_km > 0 and dur_min and dur_min > 0 and modality == "run":
                pace = round(dur_min / dist_km, 3)

            rows.append((
                "fitbit",
                path.name,
                f"fitbit_{a_date}_{idx}",
                a_date,
                a_ts,
                modality,
                str(rec[type_col]).strip(),
                None,
                None,
                dur_min,
                dist_km,
                pace,
                to_float(rec[avg_hr_col]) if avg_hr_col else None,
                to_float(rec[max_hr_col]) if max_hr_col else None,
                to_float(rec[cal_col]) if cal_col else None,
                None,
                None,
                None,
                None,
                None,
                None,
                now,
            ))

    if rows:
        conn.executemany(
            """
            insert into bronze_activities (
                source_app
                , source_file
                , source_activity_id
                , activity_date
                , start_timestamp
                , modality
                , activity_name
                , workout_intent
                , plan_name
                , duration_min
                , distance_km
                , avg_pace_min_per_km
                , avg_hr_bpm
                , max_hr_bpm
                , calories_kcal
                , elevation_gain_m
                , hr_zone_1_min
                , hr_zone_2_min
                , hr_zone_3_min
                , hr_zone_4_min
                , hr_zone_5_min
                , ingested_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    return len(rows)


def ingest_fitbit_daily(csv_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()
    for path in csv_paths:
        df = pd.read_csv(path)
        cols = {c.lower().strip(): c for c in df.columns}
        date_col = cols.get("metric_date") or cols.get("date")
        if not date_col:
            continue
        for _, rec in df.iterrows():
            m_date = normalize_date(rec[date_col])
            if not m_date:
                continue
            rows.append((
                "fitbit",
                path.name,
                m_date,
                to_int(rec[cols["steps"]]) if "steps" in cols else None,
                to_float(rec[cols["resting_hr_bpm"]]) if "resting_hr_bpm" in cols else None,
                to_float(rec[cols["sleep_hours"]]) if "sleep_hours" in cols else None,
                to_float(rec[cols["bodyweight_kg"]]) if "bodyweight_kg" in cols else None,
                now,
            ))

    if rows:
        conn.executemany(
            """
            insert into bronze_daily_metrics (
                source_app
                , source_file
                , metric_date
                , steps
                , resting_hr_bpm
                , sleep_hours
                , bodyweight_kg
                , ingested_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    return len(rows)
