from pathlib import Path
import sqlite3
import pandas as pd
from src.ingest.base import utc_now_iso, normalize_date, to_float, to_int

LBS_TO_KG = 0.45359237
SQLITE_EXTENSIONS = {".fitnotes", ".db", ".sqlite", ".sqlite3"}

FITNOTES_SQLITE_QUERY = """
with set_comments as (
    select
        owner_id
        , group_concat(comment, ' | ') as comment
    from Comment
    where owner_type_id = 1
    group by owner_id
)

select
    a._id as fitnotes_set_id
    , a.date as workout_date
    , b.name as raw_exercise_name
    , c.name as raw_category_name
    , row_number() over (
        partition by a.date, a.exercise_id
        order by a._id
    ) as set_number
    , a.metric_weight as weight_kg
    , a.reps
    , d.comment as notes
from training_log as a
left join exercise as b
    on a.exercise_id = b._id
left join Category as c
    on b.category_id = c._id
left join set_comments as d
    on a._id = d.owner_id
where coalesce(a.is_complete, 1) = 1
    and coalesce(a.reps, 0) > 0
order by
    a.date
    , a._id
"""


def _extract_from_sqlite(path: Path, now: str) -> list[tuple]:
    src_conn = sqlite3.connect(str(path))
    try:
        df = pd.read_sql_query(FITNOTES_SQLITE_QUERY, src_conn)
    finally:
        src_conn.close()

    rows = []
    for _, rec in df.iterrows():
        w_date = normalize_date(rec["workout_date"])
        if not w_date or pd.isna(rec["raw_exercise_name"]):
            continue
        rows.append((
            "fitnotes",
            path.name,
            w_date,
            None,
            str(rec["raw_exercise_name"]).strip(),
            to_int(rec["set_number"]),
            to_int(rec["reps"]),
            to_float(rec["weight_kg"]),
            None,
            0,
            str(rec["notes"]).strip() if pd.notna(rec["notes"]) else None,
            now,
        ))
    return rows


def _extract_from_csv(path: Path, now: str) -> list[tuple]:
    df = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in df.columns}
    date_col = cols.get("date")
    ex_col = cols.get("exercise")
    weight_col = cols.get("weight (kgs)") or cols.get("weight") or cols.get("weight (lbs)")
    reps_col = cols.get("reps")
    unit_col = cols.get("weight unit")
    comment_col = cols.get("comment")

    if not (date_col and ex_col and weight_col and reps_col):
        return []

    is_lbs_header = "lbs" in weight_col.lower()
    rows = []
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
    return rows


def ingest_fitnotes(file_paths: list[Path], conn) -> int:
    rows = []
    now = utc_now_iso()

    for path in file_paths:
        if path.suffix.lower() in SQLITE_EXTENSIONS:
            rows.extend(_extract_from_sqlite(path, now))
        elif path.suffix.lower() == ".csv":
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