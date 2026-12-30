import pandas as pd
from src.config import EXERCISE_MAPPING_PATH


def load_exercise_mapping(conn) -> dict[tuple[str, str], dict]:
    df = pd.read_csv(EXERCISE_MAPPING_PATH)
    rows = []
    mapping = {}
    for _, r in df.iterrows():
        key = (str(r["source_app"]).strip().lower(), str(r["raw_exercise_name"]).strip().lower())
        entry = {
            "canonical_exercise_id": str(r["canonical_exercise_id"]).strip(),
            "canonical_exercise_name": str(r["canonical_exercise_name"]).strip(),
            "primary_muscle": str(r["primary_muscle"]).strip().lower(),
            "movement_pattern": str(r["movement_pattern"]).strip().lower() if pd.notna(r["movement_pattern"]) else None,
            "equipment": str(r["equipment"]).strip().lower() if pd.notna(r["equipment"]) else None,
        }
        mapping[key] = entry
        rows.append((
            str(r["source_app"]).strip().lower(),
            str(r["raw_exercise_name"]).strip(),
            entry["canonical_exercise_id"],
            entry["canonical_exercise_name"],
            entry["primary_muscle"],
            entry["movement_pattern"],
            entry["equipment"],
        ))

    conn.executemany(
        """
        insert or replace into dim_exercise_mapping (
            source_app
            , raw_exercise_name
            , canonical_exercise_id
            , canonical_exercise_name
            , primary_muscle
            , movement_pattern
            , equipment
        ) values (?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return mapping


def lookup_exercise(mapping: dict, source_app: str, raw_name: str) -> dict | None:
    s_key = source_app.strip().lower()
    r_key = raw_name.strip().lower()
    if (s_key, r_key) in mapping:
        return mapping[(s_key, r_key)]
    if ("*", r_key) in mapping:
        return mapping[("*", r_key)]
    return None
