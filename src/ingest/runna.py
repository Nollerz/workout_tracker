from pathlib import Path
import pandas as pd
from src.ingest.base import (
    utc_now_iso,
    normalize_date,
    normalize_timestamp,
    to_float,
    parse_pace_to_min_per_km,
)


def ingest_runna(csv_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()
    for path in csv_paths:
        df = pd.read_csv(path)
        cols = {c.lower().strip(): c for c in df.columns}
        date_col = cols.get("date") or cols.get("activity_date") or cols.get("start_timestamp")
        if not date_col:
            continue

        title_col = cols.get("workout_name") or cols.get("activity_name") or cols.get("title")
        intent_col = cols.get("workout_intent") or cols.get("session_type") or cols.get("type")
        plan_col = cols.get("plan_name") or cols.get("plan")
        dur_col = cols.get("duration_min")
        dist_col = cols.get("distance_km")
        pace_col = cols.get("avg_pace_min_per_km")

        for idx, rec in df.iterrows():
            a_date = normalize_date(rec[date_col])
            a_ts = normalize_timestamp(rec[date_col])
            if not a_date:
                continue
            dist_km = to_float(rec[dist_col]) if dist_col else None
            dur_min = to_float(rec[dur_col]) if dur_col else None
            pace = parse_pace_to_min_per_km(rec[pace_col]) if pace_col else None
            if pace is None and dist_km and dist_km > 0 and dur_min and dur_min > 0:
                pace = round(dur_min / dist_km, 3)

            rows.append((
                "runna",
                path.name,
                f"runna_{a_date}_{idx}",
                a_date,
                a_ts,
                "run",
                str(rec[title_col]).strip() if title_col and pd.notna(rec[title_col]) else "Runna Run",
                str(rec[intent_col]).strip().lower() if intent_col and pd.notna(rec[intent_col]) else "easy",
                str(rec[plan_col]).strip() if plan_col and pd.notna(rec[plan_col]) else None,
                dur_min,
                dist_km,
                pace,
                None,
                None,
                None,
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
