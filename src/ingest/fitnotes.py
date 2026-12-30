from pathlib import Path
import pandas as pd
from src.ingest.base import utc_now_iso, normalize_date, to_float, to_int

LBS_TO_KG = 0.45359237


def ingest_fitnotes(csv_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()
    for path in csv_paths:
        df = pd.read_csv(path)
        cols = {c.lower().strip(): c for c in df.columns}
        date_col = cols.get("date")
        ex_col = cols.get("exercise")
        weight_col = cols.get("weight (kgs)") or cols.get("weight") or cols.get("weight (lbs)")
        reps_col = cols.get("reps")
        unit_col = cols.get("weight unit")
        comment_col = cols.get("comment")

        if not (date_col and ex_col and weight_col and reps_col):
            continue

        is_lbs_header = "lbs" in weight_col.lower()
        for idx, rec in df.iterrows():
            w_date = normalize_date(rec[date_col])
            if not w_date:
                continue
            weight = to_float(rec[weight_col])
            if weight is not None:
                unit_val = str(rec[unit_col]).lower() if unit_col and pd.notna(rec[unit_col]) else ""
                if is_lbs_header or "lb" in unit_val:
                    weight = round(weight * LBS_TO_KG, 2)
            rows.append((
                "fitnotes",
                path.name,
                w_date,
                None,
                str(rec[ex_col]).strip(),
                idx + 1,
                to_int(rec[reps_col]),
                weight,
                None,
                0,
                str(rec[comment_col]).strip() if comment_col and pd.notna(rec[comment_col]) else None,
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
