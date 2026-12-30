import argparse
from pathlib import Path
from src.config import RAW_DIR, SAMPLE_DIR, DB_PATH
from src.db import get_connection, init_schema, reset_warehouse_tables, refresh_gold_views
from src.ingest.fitnotes import ingest_fitnotes
from src.ingest.liftosaur import ingest_liftosaur
from src.ingest.macrofactor import ingest_macrofactor
from src.ingest.garmin import ingest_garmin_activities, ingest_garmin_daily
from src.ingest.fitbit import ingest_fitbit_activities, ingest_fitbit_daily
from src.ingest.runna import ingest_runna
from src.transform.exercise_mapper import load_exercise_mapping
from src.transform.deduplicate import build_silver_layer


def _collect_csvs(folder: Path, pattern: str = "*.csv") -> list[Path]:
    if not folder.exists():
        return []
    return sorted(folder.glob(pattern))

def _collect_files(folder: Path, patterns: tuple[str, ...]) -> list[Path]:
    if not folder.exists():
        return []
    matched = {p for pat in patterns for p in folder.glob(pat)}
    return sorted(matched)

def run_pipeline(use_sample: bool = False, db_path: Path = DB_PATH) -> dict:
    conn = get_connection(db_path)
    init_schema(conn)
    reset_warehouse_tables(conn)

    counts = {}
    if use_sample:
        counts["fitnotes"] = ingest_fitnotes(_collect_csvs(SAMPLE_DIR, "fitnotes*.csv"), conn)
        counts["liftosaur"] = ingest_liftosaur(_collect_csvs(SAMPLE_DIR, "liftosaur*.csv"), conn)
        counts["macrofactor"] = ingest_macrofactor(_collect_csvs(SAMPLE_DIR, "macrofactor*.csv"), conn)
        counts["garmin_activities"] = ingest_garmin_activities(_collect_csvs(SAMPLE_DIR, "garmin_activities*.csv"), conn)
        counts["garmin_daily"] = ingest_garmin_daily(_collect_csvs(SAMPLE_DIR, "garmin_daily*.csv"), conn)
        counts["fitbit_activities"] = ingest_fitbit_activities(_collect_csvs(SAMPLE_DIR, "fitbit_activities*.csv"), conn)
        counts["fitbit_daily"] = ingest_fitbit_daily(_collect_csvs(SAMPLE_DIR, "fitbit_daily*.csv"), conn)
        counts["runna"] = ingest_runna(_collect_csvs(SAMPLE_DIR, "runna*.csv"), conn)
    else:
        counts["fitnotes"] = ingest_fitnotes(
            _collect_files(RAW_DIR / "fitnotes", ("*.fitnotes", "*.db", "*.sqlite", "*.sqlite3", "*.csv")),
            conn,
        )
        counts["liftosaur"] = ingest_liftosaur(
            _collect_files(RAW_DIR / "liftosaur", ("*.json", "*.csv")),
            conn,
        )
        counts["macrofactor"] = ingest_macrofactor(
            _collect_files(RAW_DIR / "macrofactor", ("*.xlsx", "*.xls", "*.csv")),
            conn,
        )
        counts["garmin_activities"] = ingest_garmin_activities(_collect_csvs(RAW_DIR / "garmin", "*activit*.csv"), conn)
        counts["garmin_daily"] = ingest_garmin_daily(_collect_csvs(RAW_DIR / "garmin", "*daily*.csv"), conn)
        counts["garmin_activities"] = ingest_garmin_activities(
            _collect_files(RAW_DIR / "garmin", ("*activit*.json", "*activit*.csv")),
            conn,
        )
        counts["garmin_daily"] = ingest_garmin_daily(
            _collect_files(RAW_DIR / "garmin", ("*daily*.json", "*daily*.csv")),
            conn,
        )
        counts["runna"] = ingest_runna(_collect_csvs(RAW_DIR / "runna"), conn)

    exercise_mapping = load_exercise_mapping(conn)
    silver_stats = build_silver_layer(conn, exercise_mapping)
    refresh_gold_views(conn)
    conn.close()

    return {"bronze": counts, "silver": silver_stats, "db_path": str(db_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the workout analytics SQLite warehouse.")
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Ingest bundled multi-year sample datasets from data/sample/ instead of data/raw/.",
    )
    args = parser.parse_args()
    result = run_pipeline(use_sample=args.sample)
    print("Warehouse build complete:")
    print(f"  Database: {result['db_path']}")
    print(f"  Bronze rows ingested: {result['bronze']}")
    print(f"  Silver rows built:    {result['silver']}")


if __name__ == "__main__":
    main()
