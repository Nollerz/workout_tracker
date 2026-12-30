# Medallion Warehouse Architecture

The repository follows a three-layer local SQLite design so raw exports remain immutable and every dashboard metric is reproducible from version-controlled SQL and config.

## Layer Definitions

1. **Bronze (`bronze_*` tables):**
   - Stores raw parsed records per grain (`bronze_strength_sets`, `bronze_activities`, `bronze_daily_metrics`) with `source_app`, `source_file`, and `ingested_at` lineage.
   - Performs unit standardization only (converting any imperial weights to `kg` and formatting dates as ISO `YYYY-MM-DD`).

2. **Silver (`silver_*` tables):**
   - Applies source precedence from `config/source_precedence.yaml`.
   - Deduplicates cross-app overlaps and enriches lifting logs with wearable HR/duration and Garmin runs with Runna workout intent.
   - Maps raw exercise names to canonical IDs and muscle groups via `config/exercise_mapping.csv`.
   - Calculates Epley estimated 1RM (`e1rm_kg`), working volume (`volume_kg`), and 7-day rolling bodyweight (`bodyweight_7d_avg_kg`).
   - Writes every merge or suppression decision into `silver_dedup_log`.

3. **Gold (`gold_*` SQL views):**
   - Read-only analytical views (`sql/03_gold_views.sql`) tailored to the five Streamlit pages:
     - `gold_daily_activity_summary`
     - `gold_strength_exercise_progression`
     - `gold_running_sessions`
     - `gold_source_coverage`
     - `gold_unmapped_exercises`
