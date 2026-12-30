# Cross-App Deduplication & Enrichment Rules

All precedence ranks are configurable in `config/source_precedence.yaml`.

## Strength Sessions

1. **Lifting App Precedence:** `macrofactor` (1) > `liftosaur` (2) > `fitnotes` (3).
   - If multiple lifting apps contain sets on the same `workout_date`, the higher-priority app is kept and lower-priority sets are logged as `dropped_duplicate`.
2. **Wearable Enrichment:** `garmin` (4) > `fitbit` (5).
   - If a wearable logs a strength activity on the same date as a lifting app session, its duration, average HR, max HR, and calories enrich the lifting session (`source_type = 'lifting_log_enriched'`), and the wearable row is recorded as `merged_enrichment` rather than creating a second session.
3. **Wearable-Only Sessions:**
   - If a wearable logs a strength session on a date with no lifting app records, it is retained with `source_type = 'wearable_only'` so Page 1 consistency stays accurate while Page 2 set/volume analytics remain clean.

## Running Sessions

1. **Source Precedence:** `garmin` (1) > `fitbit` (2) > `runna` (3).
2. **Matching Rule:** Runs occurring on the same `activity_date` within the configured distance tolerance (default `12%`) across different sources are matched.
3. **Runna Enrichment:** When a Runna export matches a Garmin run, Garmin remains the physiological source of truth (distance, pace, HR, zones), while Runna enriches the row with `workout_intent` and `plan_name`.

## Daily Passive Metrics

1. **Source Precedence:** `garmin` (1) > `fitbit` (2).
2. Missing daily columns from the primary source are coalesced from lower-priority sources on the same `metric_date`.
