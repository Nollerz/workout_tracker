# Workout Analytics Warehouse & Streamlit Dashboard

A local-first Python, SQLite, and Streamlit repository that consolidates multi-year strength workouts, running sessions, and passive daily biometrics across multiple fitness apps into a single deduplicated Medallion warehouse.

## Supported Sources

| Domain | Sources | Notes |
| :--- | :--- | :--- |
| **Strength (Set Grain)** | MacroFactor Workouts, Liftosaur, FitNotes | Standardized to kilograms (`weight_kg`), e1RM (`e1rm_kg`), and canonical exercises via `config/exercise_mapping.csv`. |
| **Running (Activity Grain)** | Garmin, Fitbit, Runna | Standardized to kilometres (`distance_km`) and pace (`min/km`). Runna enriches Garmin sessions with workout intent without double-counting distance. |
| **Passive Context (Daily Grain)** | Garmin, Fitbit | Daily steps, resting heart rate, sleep duration, and scale bodyweight (`kg`) with 7-day rolling averages. |

## Quickstart (Using Bundled Multi-Year Sample Data)

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 1. Build the SQLite warehouse from sample multi-year exports
python -m src.pipeline --sample

# 2. Launch the 5-page Streamlit dashboard
streamlit run app/main.py
```

## Using Your Own Exports

1. Drop your CSV exports into the matching folders under `data/raw/`:
   - `data/raw/fitnotes/`
   - `data/raw/liftosaur/`
   - `data/raw/macrofactor/`
   - `data/raw/garmin/` (name files containing `activit` for activities and `daily` for daily summaries)
   - `data/raw/fitbit/` (same `activit` / `daily` naming convention)
   - `data/raw/runna/`
2. Run `python -m src.pipeline` to rebuild `data/warehouse/workouts.db`.
3. Open **Page 5 (Data Health & Audit)** in Streamlit to verify deduplication matches and map any unmapped exercise names in `config/exercise_mapping.csv`.

## Repository Layout

```text
workout-dashboard/
├── app/                         # Streamlit UI (5 pages + global sidebar filters)
├── config/                      # Source precedence rules (YAML) & exercise mapping (CSV)
├── data/
│   ├── raw/                     # Drop personal exports here (git-ignored)
│   ├── sample/                  # Bundled 2022-2026 sample exports for immediate testing
│   └── warehouse/               # Generated SQLite database (git-ignored)
├── docs/                        # Architecture & deduplication specifications
├── sql/                         # Bronze/Silver table DDL and Gold consumption views
└── src/
    ├── ingest/                  # Per-app CSV parsers
    ├── transform/               # Canonical exercise mapper & deduplication engine
    └── pipeline.py              # Reproducible CLI build runner
```
