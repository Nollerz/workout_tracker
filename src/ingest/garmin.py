from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import pandas as pd
from src.ingest.base import (
    utc_now_iso,
    normalize_date,
    normalize_timestamp,
    to_float,
    to_int,
    parse_pace_to_min_per_km,
)


def _classify_modality(raw_type: Any) -> str:
    if isinstance(raw_type, dict):
        raw_type = raw_type.get("typeKey") or raw_type.get("parentTypeId") or ""
    s = str(raw_type).lower()
    if "run" in s or "treadmill" in s or "trail" in s:
        return "run"
    if "strength" in s or "weight" in s or "gym" in s:
        return "strength"
    if "cycl" in s or "bike" in s or "biking" in s or "spin" in s:
        return "cycling"
    return "other"


def _sec_to_min(val: Any) -> float | None:
    f = to_float(val)
    return round(f / 60.0, 2) if f is not None and f >= 0 else None


def _grams_to_kg(val: Any) -> float | None:
    f = to_float(val)
    if f is None or f <= 0:
        return None
    # Garmin weight endpoints return grams (e.g. 82400.0); guard against already-kg values
    return round(f / 1000.0, 2) if f > 300.0 else round(f, 2)


def _extract_activities_from_json(path: Path, now: str) -> list[tuple]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        items = payload.get("activities") or payload.get("activityList") or []
    elif isinstance(payload, list):
        items = payload
    else:
        return []

    rows = []
    for idx, rec in enumerate(items):
        if not isinstance(rec, dict):
            continue
        raw_ts = rec.get("startTimeLocal") or rec.get("startTimeGMT") or rec.get("beginTimestamp")
        a_date = normalize_date(raw_ts)
        a_ts = normalize_timestamp(raw_ts)
        if not a_date:
            continue

        act_type = rec.get("activityType") or rec.get("activityTypeDTO") or ""
        modality = _classify_modality(act_type)

        dist_m = to_float(rec.get("distance"))
        dist_km = round(dist_m / 1000.0, 3) if dist_m is not None and dist_m > 0 else None

        dur_s = to_float(rec.get("duration") or rec.get("elapsedDuration") or rec.get("movingDuration"))
        dur_min = round(dur_s / 60.0, 2) if dur_s is not None and dur_s > 0 else None

        pace = None
        if modality == "run" and dist_km and dist_km > 0 and dur_min and dur_min > 0:
            pace = round(dur_min / dist_km, 3)
        elif modality == "run" and to_float(rec.get("averageSpeed")):
            avg_mps = to_float(rec.get("averageSpeed"))
            if avg_mps and avg_mps > 0:
                pace = round((1000.0 / avg_mps) / 60.0, 3)

        title = rec.get("activityName")
        if not title:
            title = act_type.get("typeKey") if isinstance(act_type, dict) else str(act_type)

        rows.append((
            "garmin",
            path.name,
            str(rec.get("activityId") or f"garmin_{a_date}_{idx}"),
            a_date,
            a_ts,
            modality,
            str(title).strip(),
            None,
            None,
            dur_min,
            dist_km,
            pace,
            to_float(rec.get("averageHR")),
            to_float(rec.get("maxHR")),
            to_float(rec.get("calories")),
            to_float(rec.get("elevationGain")),
            _sec_to_min(rec.get("hrTimeInZone_1")),
            _sec_to_min(rec.get("hrTimeInZone_2")),
            _sec_to_min(rec.get("hrTimeInZone_3")),
            _sec_to_min(rec.get("hrTimeInZone_4")),
            _sec_to_min(rec.get("hrTimeInZone_5")),
            now,
        ))
    return rows


def _extract_activities_from_csv(path: Path, now: str) -> list[tuple]:
    df = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in df.columns}
    date_col = cols.get("date") or cols.get("start_timestamp") or cols.get("activity_date")
    type_col = cols.get("activity type") or cols.get("activity_type") or cols.get("modality")
    if not (date_col and type_col):
        return []

    title_col = cols.get("title") or cols.get("activity_name")
    id_col = cols.get("activity_id") or cols.get("id")
    dur_col = cols.get("duration_min") or cols.get("time_min") or cols.get("time")
    dist_col = cols.get("distance_km") or cols.get("distance")
    pace_col = cols.get("avg_pace_min_per_km") or cols.get("avg pace")
    avg_hr_col = cols.get("avg_hr_bpm") or cols.get("avg hr")
    max_hr_col = cols.get("max_hr_bpm") or cols.get("max hr")
    cal_col = cols.get("calories_kcal") or cols.get("calories")
    elev_col = cols.get("elevation_gain_m") or cols.get("total ascent")

    rows = []
    for idx, rec in df.iterrows():
        a_date = normalize_date(rec[date_col])
        a_ts = normalize_timestamp(rec[date_col])
        if not a_date:
            continue
        modality = _classify_modality(rec[type_col])
        dist_km = to_float(rec[dist_col]) if dist_col else None
        dur_min = (
            parse_pace_to_min_per_km(rec[dur_col])
            if dur_col and ":" in str(rec[dur_col])
            else (to_float(rec[dur_col]) if dur_col else None)
        )
        pace = parse_pace_to_min_per_km(rec[pace_col]) if pace_col else None
        if pace is None and dist_km and dist_km > 0 and dur_min and dur_min > 0 and modality == "run":
            pace = round(dur_min / dist_km, 3)

        rows.append((
            "garmin",
            path.name,
            str(rec[id_col]) if id_col and pd.notna(rec[id_col]) else f"garmin_{a_date}_{idx}",
            a_date,
            a_ts,
            modality,
            str(rec[title_col]).strip() if title_col and pd.notna(rec[title_col]) else str(rec[type_col]).strip(),
            None,
            None,
            dur_min,
            dist_km,
            pace,
            to_float(rec[avg_hr_col]) if avg_hr_col else None,
            to_float(rec[max_hr_col]) if max_hr_col else None,
            to_float(rec[cal_col]) if cal_col else None,
            to_float(rec[elev_col]) if elev_col else None,
            to_float(rec[cols["hr_zone_1_min"]]) if "hr_zone_1_min" in cols else None,
            to_float(rec[cols["hr_zone_2_min"]]) if "hr_zone_2_min" in cols else None,
            to_float(rec[cols["hr_zone_3_min"]]) if "hr_zone_3_min" in cols else None,
            to_float(rec[cols["hr_zone_4_min"]]) if "hr_zone_4_min" in cols else None,
            to_float(rec[cols["hr_zone_5_min"]]) if "hr_zone_5_min" in cols else None,
            now,
        ))
    return rows


def ingest_garmin_activities(file_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()
    for path in file_paths:
        if path.suffix.lower() == ".json":
            rows.extend(_extract_activities_from_json(path, now))
        elif path.suffix.lower() == ".csv":
            rows.extend(_extract_activities_from_csv(path, now))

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


def _parse_rhr(summary_item: dict | None) -> float | None:
    if not isinstance(summary_item, dict):
        return None
    for k in ("restingHeartRate", "restingHeartRateInBeatsPerMinute"):
        if summary_item.get(k) is not None:
            return to_float(summary_item.get(k))
    hr_block = summary_item.get("heartRate")
    if isinstance(hr_block, dict):
        for k in ("restingValue", "restingHeartRate", "resting"):
            if hr_block.get(k) is not None:
                return to_float(hr_block.get(k))
    return None


def _parse_steps(summary_item: dict | None, step_item: dict | None) -> int | None:
    if isinstance(summary_item, dict):
        movement = summary_item.get("movement")
        if isinstance(movement, dict):
            steps_obj = movement.get("steps")
            if isinstance(steps_obj, dict) and steps_obj.get("value") is not None:
                return to_int(steps_obj.get("value"))
            if isinstance(steps_obj, (int, float)):
                return to_int(steps_obj)
    for item in (summary_item, step_item):
        if not isinstance(item, dict):
            continue
        for k in ("totalSteps", "steps"):
            val = item.get(k)
            if isinstance(val, dict) and val.get("value") is not None:
                return to_int(val.get("value"))
            if val is not None and not isinstance(val, dict):
                return to_int(val)
    return None


def _parse_sleep_hours(sleep_item: dict | None) -> float | None:
    if not isinstance(sleep_item, dict):
        return None
    candidates = [sleep_item]
    if isinstance(sleep_item.get("dailySleepDTO"), dict):
        candidates.append(sleep_item["dailySleepDTO"])
    for c in candidates:
        for k in ("sleepTimeSeconds", "durationInSeconds", "totalSleepSeconds"):
            secs = to_float(c.get(k))
            if secs is not None and secs > 0:
                return round(secs / 3600.0, 2)
    return None


def _parse_weight_kg(weight_item: dict | None) -> float | None:
    if not isinstance(weight_item, dict):
        return None
    if weight_item.get("weight") is not None:
        return _grams_to_kg(weight_item.get("weight"))
    latest = weight_item.get("latestWeight")
    if isinstance(latest, dict) and latest.get("weight") is not None:
        return _grams_to_kg(latest.get("weight"))
    all_metrics = weight_item.get("allWeightMetrics")
    if isinstance(all_metrics, list) and all_metrics:
        for entry in reversed(all_metrics):
            if isinstance(entry, dict) and entry.get("weight") is not None:
                return _grams_to_kg(entry.get("weight"))
    return None


def _extract_daily_from_json(path: Path, now: str) -> list[tuple]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return []

    summaries = payload.get("daily_summaries") or {}
    steps = payload.get("steps") or {}
    sleep = payload.get("sleep") or {}
    weight = payload.get("weight") or {}

    all_dates = sorted(set(summaries) | set(steps) | set(sleep) | set(weight))
    rows = []
    for d_key in all_dates:
        m_date = normalize_date(d_key)
        if not m_date:
            continue
        rows.append((
            "garmin",
            path.name,
            m_date,
            _parse_steps(summaries.get(d_key), steps.get(d_key)),
            _parse_rhr(summaries.get(d_key)),
            _parse_sleep_hours(sleep.get(d_key)),
            _parse_weight_kg(weight.get(d_key)),
            now,
        ))
    return rows


def _extract_daily_from_csv(path: Path, now: str) -> list[tuple]:
    df = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in df.columns}
    date_col = cols.get("metric_date") or cols.get("date")
    if not date_col:
        return []
    rows = []
    for _, rec in df.iterrows():
        m_date = normalize_date(rec[date_col])
        if not m_date:
            continue
        rows.append((
            "garmin",
            path.name,
            m_date,
            to_int(rec[cols["steps"]]) if "steps" in cols else None,
            to_float(rec[cols["resting_hr_bpm"]]) if "resting_hr_bpm" in cols else None,
            to_float(rec[cols["sleep_hours"]]) if "sleep_hours" in cols else None,
            to_float(rec[cols["bodyweight_kg"]]) if "bodyweight_kg" in cols else None,
            now,
        ))
    return rows


def ingest_garmin_daily(file_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()
    for path in file_paths:
        if path.suffix.lower() == ".json":
            rows.extend(_extract_daily_from_json(path, now))
        elif path.suffix.lower() == ".csv":
            rows.extend(_extract_daily_from_csv(path, now))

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
