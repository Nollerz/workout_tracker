from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
import pandas as pd
from src.ingest.base import utc_now_iso, normalize_date, normalize_timestamp, to_float, to_int

LBS_TO_KG = 0.45359237
EXCEL_EXTENSIONS = {".xlsx", ".xls"}


def _parse_date_and_ts(val: Any) -> tuple[str | None, str | None]:
    """Parse Excel native dates or ISO/UK date strings without flipping DD/MM/YYYY."""
    if val is None or (isinstance(val, float) and pd.isna(val)) or pd.isna(val):
        return None, None

    if isinstance(val, (pd.Timestamp, datetime)):
        d_str = val.strftime("%Y-%m-%d")
        has_time = (val.hour, val.minute, val.second) != (0, 0, 0)
        ts_str = val.strftime("%Y-%m-%d %H:%M:%S") if has_time else None
        return d_str, ts_str

    if isinstance(val, date):
        return val.strftime("%Y-%m-%d"), None

    s = str(val).strip()
    if not s:
        return None, None

    # ISO strings (YYYY-MM-DD...) parse unambiguously with dayfirst=False;
    # slash-delimited dates like 08/03/2026 default to UK DD/MM/YYYY.
    is_iso = len(s) >= 10 and s[:4].isdigit() and s[4] in ("-", "/")
    ts = pd.to_datetime(s, errors="coerce", dayfirst=not is_iso)
    if pd.isna(ts):
        return normalize_date(s), normalize_timestamp(s)

    d_str = ts.strftime("%Y-%m-%d")
    has_time = (ts.hour, ts.minute, ts.second) != (0, 0, 0)
    ts_str = ts.strftime("%Y-%m-%d %H:%M:%S") if has_time else None
    return d_str, ts_str


def _is_lbs_col(col_name: str | None) -> bool:
    return bool(col_name and "lb" in col_name.lower())


def _extract_from_dataframe(df: pd.DataFrame, source_file: str, now: str) -> list[tuple]:
    cols = {str(c).lower().strip(): c for c in df.columns}

    date_col = cols.get("date") or cols.get("workout_date") or cols.get("workout date") or cols.get("timestamp")
    ex_col = cols.get("exercise") or cols.get("exercise_name") or cols.get("exercise name")
    weight_col = (
        cols.get("weight (kg)")
        or cols.get("weight_kg")
        or cols.get("weight (lbs)")
        or cols.get("weight (lb)")
        or cols.get("weight")
    )
    base_weight_col = (
        cols.get("exercise base weight (kg)")
        or cols.get("exercise base weight (lbs)")
        or cols.get("exercise base weight (lb)")
        or cols.get("exercise base weight")
    )
    unit_col = cols.get("unit") or cols.get("weight_unit") or cols.get("weight unit")
    reps_col = cols.get("reps") or cols.get("completed reps") or cols.get("completed_reps")
    rir_col = cols.get("rir")
    rpe_col = cols.get("rpe")
    set_type_col = cols.get("set type") or cols.get("set_type") or cols.get("is_warmup") or cols.get("warmup")
    set_col = cols.get("set_number") or cols.get("set number") or cols.get("set")
    workout_col = cols.get("workout") or cols.get("workout name") or cols.get("workout_name")
    notes_col = cols.get("notes") or cols.get("note") or cols.get("comment") or cols.get("exercise notes")

    if not (date_col and ex_col and weight_col and reps_col):
        return []

    weight_header_lbs = _is_lbs_col(weight_col)
    base_header_lbs = _is_lbs_col(base_weight_col)

    rows: list[tuple] = []
    set_counters: dict[tuple[str, str, str], int] = {}

    for _, rec in df.iterrows():
        w_date, w_ts = _parse_date_and_ts(rec[date_col])
        if not w_date or pd.isna(rec[ex_col]):
            continue

        ex_name = str(rec[ex_col]).strip()
        if not ex_name:
            continue

        reps = to_int(rec[reps_col])
        if reps is None or reps <= 0:
            continue

        unit_str = str(rec[unit_col]).strip().lower() if unit_col and pd.notna(rec[unit_col]) else ""
        is_row_lbs = "lb" in unit_str

        weight_val = to_float(rec[weight_col])
        if weight_val is not None and (weight_header_lbs or is_row_lbs):
            weight_val = weight_val * LBS_TO_KG

        base_val = to_float(rec[base_weight_col]) if base_weight_col else None
        if base_val is not None and (base_header_lbs or is_row_lbs):
            base_val = base_val * LBS_TO_KG

        if weight_val is not None and base_val is not None:
            total_weight_kg = round(weight_val + base_val, 2)
        elif weight_val is not None:
            total_weight_kg = round(weight_val, 2)
        elif base_val is not None:
            total_weight_kg = round(base_val, 2)
        else:
            total_weight_kg = None

        rpe_val = None
        if rpe_col and pd.notna(rec[rpe_col]):
            rpe_val = to_float(rec[rpe_col])
        elif rir_col and pd.notna(rec[rir_col]):
            raw_rir = to_float(rec[rir_col])
            if raw_rir is not None:
                rpe_val = round(max(0.0, min(10.0, 10.0 - raw_rir)), 1)

        is_warmup = 0
        if set_type_col and pd.notna(rec[set_type_col]):
            st_str = str(rec[set_type_col]).strip().lower()
            if "warm" in st_str or st_str in ("1", "true", "yes"):
                is_warmup = 1

        workout_name = str(rec[workout_col]).strip() if workout_col and pd.notna(rec[workout_col]) else ""
        counter_key = (w_date, workout_name, ex_name)
        set_counters[counter_key] = set_counters.get(counter_key, 0) + 1
        set_number = to_int(rec[set_col]) if set_col and pd.notna(rec[set_col]) else set_counters[counter_key]

        notes_val = str(rec[notes_col]).strip() if notes_col and pd.notna(rec[notes_col]) else None
        if notes_val == "":
            notes_val = None

        rows.append((
            "macrofactor",
            source_file,
            w_date,
            w_ts,
            ex_name,
            set_number,
            reps,
            total_weight_kg,
            rpe_val,
            is_warmup,
            notes_val,
            now,
        ))

    return rows


def _extract_from_excel(path: Path, now: str) -> list[tuple]:
    try:
        xls = pd.ExcelFile(path)
    except ImportError as exc:
        raise RuntimeError(
            "openpyxl is required to read MacroFactor .xlsx exports. "
            "Install it with: pip install openpyxl"
        ) from exc

    rows: list[tuple] = []
    for sheet_name in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=sheet_name)
        if df.empty:
            continue
        sheet_rows = _extract_from_dataframe(df, path.name, now)
        if sheet_rows:
            rows.extend(sheet_rows)
    return rows


def _extract_from_csv(path: Path, now: str) -> list[tuple]:
    df = pd.read_csv(path)
    return _extract_from_dataframe(df, path.name, now)


def ingest_macrofactor(file_paths: list[Path], conn) -> int:
    rows: list[tuple] = []
    now = utc_now_iso()

    for path in file_paths:
        suffix = path.suffix.lower()
        if suffix in EXCEL_EXTENSIONS:
            rows.extend(_extract_from_excel(path, now))
        elif suffix == ".csv":
            rows.extend(_extract_from_csv(path, now))

    if rows:
        conn.executemany(
            """
            insert into bronze_strength_sets (
                source_app
                , source_file
                , workout_date
                , workout_timestamp
                , raw_exercise_name
                , set_number
                , reps
                , weight_kg
                , rpe
                , is_warmup
                , notes
                , ingested_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    return len(rows)
