from pathlib import Path
import pandas as pd
from src.ingest.base import utc_now_iso, normalize_date, normalize_timestamp, to_float, to_int

LBS_TO_KG = 0.45359237


def ingest_liftosaur(csv_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()
    for path in csv_paths:
        df = pd.read_csv(path)
        cols = {c.lower().strip(): c for c in df.columns}
        ts_col = cols.get("timestamp") or cols.get("date")
        ex_col = cols.get("exercise") or cols.get("exercise_name")
        weight_col = cols.get("weight_kg") or cols.get("weight")
        unit_col = cols.get("unit") or cols.get("weight_unit")
        reps_col = cols.get("reps") or cols.get("completed_reps")
        rpe_col = cols.get("rpe") or cols.get("completed_rpe")
        warmup_col = cols.get("is_warmup") or cols.get("warmup")
        set_col = cols.get("set_number") or cols.get("set")
        notes_col = cols.get("notes")

        if not (ts_col and ex_col and weight_col and reps_col):
            continue

        for idx, rec in df.iterrows():
            w_date = normalize_date(rec[ts_col])
            w_ts = normalize_timestamp(rec[ts_col])
            if not w_date:
                continue
            weight = to_float(rec[weight_col])
            if weight is not None and unit_col and pd.notna(rec[unit_col]):
                if "lb" in str(rec[unit_col]).lower():
                    weight = round(weight * LBS_TO_KG, 2)
            warmup_raw = rec[warmup_col] if warmup_col and pd.notna(rec[warmup_col]) else False
            is_warmup = 1 if str(warmup_raw).strip().lower() in ("1", "true", "yes", "warmup") else 0
            rows.append((
                "liftosaur",
                path.name,
                w_date,
                w_ts,
                str(rec[ex_col]).strip(),
                to_int(rec[set_col]) if set_col else idx + 1,
                to_int(rec[reps_col]),
                weight,
                to_float(rec[rpe_col]) if rpe_col else None,
                is_warmup,
                str(rec[notes_col]).strip() if notes_col and pd.notna(rec[notes_col]) else None,
                now,
            ))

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
