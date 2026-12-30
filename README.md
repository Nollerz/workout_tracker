# Workout Analytics Warehouse & Streamlit Dashboard

A local-first Python, SQLite, and Streamlit repository that consolidates multi-year strength workouts, running sessions, and passive daily biometrics across multiple fitness apps into a single deduplicated Medallion warehouse (all measurements standardized to metric: `kg`, `km`, `min/km`).

---

## Routine Update Workflow (Day-to-Day)

Once initial setup and backfill are complete, updating the dashboard takes under a minute:

```powershell
# 1. Activate the virtual environment (from the repo root)
.\.venv\Scripts\Activate.ps1

# 2. (Only if you logged new FitNotes workouts)
#    Replace the single backup file inside data/raw/fitnotes/ with your latest .fitnotes/.db export.
#    Important: keep ONLY ONE backup file in that folder so sets are not double-ingested.

# 3. Pull the last 30 days from Garmin Connect Personal API (~5 requests; safely merges by activityId/date)
python -m src.ingest.garmin_sync --days 30

# 4. Rebuild the SQLite warehouse (Bronze -> Silver -> Gold)
python -m src.pipeline

# 5. Launch the 5-page Streamlit dashboard
streamlit run app/main.py
```

After launching, open **Page 5 (Data Health & Audit)** to check:
* **Unmapped Exercise Queue:** If any new exercise names appear, add them to `config/exercise_mapping.csv` and re-run `python -m src.pipeline`.
* **Deduplication & Enrichment Log:** Confirm overlapping sessions (e.g., Garmin strength HR enriching lifting logs) merged cleanly.

---

## Source Status

| Source | Status | Raw Folder | Format & Notes |
| :--- | :--- | :--- | :--- |
| **FitNotes** | Active | `data/raw/fitnotes/` | Direct SQLite backup (`.fitnotes`, `.db`, `.sqlite`) queried directly for `metric_weight` (`kg`), ordered sets, and aggregated set comments (`owner_type_id = 1`). CSV fallback retained for `--sample`. |
| **Garmin** | Active | `data/raw/garmin/` | Official Garmin Connect Personal API via `src/ingest/garmin_sync.py`. Writes `garmin_activities_api.json` (runs, strength telemetry, HR zones) and `garmin_daily_api.json` (daily summaries: steps & resting HR, sleep, weight in `kg`). |
| **Liftosaur** | Starter Ready | `data/raw/liftosaur/` | Sample CSV parser wired; ready to tune to real export headers. |
| **MacroFactor Workouts** | Starter Ready | `data/raw/macrofactor/` | Sample CSV parser wired; ready to tune to real export headers. |
| **Runna** | Starter Ready | `data/raw/runna/` | Sample CSV parser wired (enriches Garmin runs with workout intent & plan name without double-counting `km`). |
| **Fitbit** | Starter Ready | `data/raw/fitbit/` | Sample CSV parser wired for historical pre-Garmin backfill. |

---

## First-Time Setup & Environment

### 1. Python Environment

Requires **Python 3.12+** (for Garmin's official Personal API client).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install garmin-connect-personal-api-python
```

### 2. Garmin Connect Personal API Key

1. Sign in to **Garmin Connect Web** -> **Settings** -> **Personal API Key** -> **Create Key** (choose a validity period, e.g., 365 days; Garmin displays the key once).
2. Store it in a git-ignored `.env` file at the repo root (UTF-8 without BOM):
   ```powershell
   Set-Content -Path .env -Value "GARMIN_PERSONAL_API_KEY=PASTE_YOUR_KEY_HERE" -Encoding utf8NoBOM
   ```
3. Verify `.env` is ignored by Git (`git status` should not list it).

*(When your API key eventually expires, generate a new key in Garmin Connect Web and overwrite `.env` with the same command.)*

---

## Garmin Sync Reference

`src/ingest/garmin_sync.py` saves raw JSON files under `data/raw/garmin/`, checkpoints progress after each endpoint, handles `401` token refreshes, and honors Garmin's `retryInSeconds` rate-limit headers (`limit: 100` requests/window).

```powershell
# Regular incremental update (last 30 days, ~5 API requests)
python -m src.ingest.garmin_sync --days 30

# Full historical backfill (activities + daily summaries, sleep, weight)
python -m src.ingest.garmin_sync --start-date 2021-08-01

# Targeted pulls (all preserve previously synced data in the JSON files)
python -m src.ingest.garmin_sync --start-date 2021-08-01 --activities-only
python -m src.ingest.garmin_sync --start-date 2021-08-01 --skip-activities
python -m src.ingest.garmin_sync --start-date 2021-08-01 --summaries-only

# Optional: pull legacy daily steps fallback (not needed when daily summaries already include movement.steps.value)
python -m src.ingest.garmin_sync --start-date 2021-08-01 --skip-activities --include-steps-fallback
```

### Quick Local Sanity Checks (Zero API Calls)

```powershell
# Inspect synced Garmin activity counts, date span, and types
python -c "import json, collections; a=json.load(open('data/raw/garmin/garmin_activities_api.json', encoding='utf-8')); dates=sorted(x.get('startTimeLocal','')[:10] for x in a if x.get('startTimeLocal')); print('Total:', len(a), '| Span:', dates[0], 'to', dates[-1]); print('By year:', dict(sorted(collections.Counter(d[:4] for d in dates).items()))); print('By type:', dict(collections.Counter((x.get('activityType') or {}).get('typeKey') for x in a).most_common(10)))"

# Inspect synced Garmin daily biometric coverage
python -c "import json; d=json.load(open('data/raw/garmin/garmin_daily_api.json', encoding='utf-8')); s=d['daily_summaries']; print('summaries:', len(s), '| with steps:', sum(1 for v in s.values() if ((v.get('movement') or {}).get('steps') or {}).get('value') is not None), '| with rhr:', sum(1 for v in s.values() if (v.get('heartRate') or {}).get('restingValue') is not None), '| sleep:', len(d['sleep']), '| weight:', len(d['weight']))"
```

---

## Testing with Sample Data

To spin up the dashboard using bundled 2022–2026 synthetic exports without touching `data/raw/`:

```powershell
python -m src.pipeline --sample
streamlit run app/main.py
```

---

## Deduplication & Architecture Summary

* **Medallion SQLite Warehouse (`data/warehouse/workouts.db`):**
  * **Bronze (`sql/01_bronze_schema.sql`):** Immutable parsed source records per grain (`bronze_strength_sets`, `bronze_activities`, `bronze_daily_metrics`).
  * **Silver (`src/transform/deduplicate.py`):** Deduplicated activities, canonicalized strength sets with Epley `e1rm_kg`, and daily metrics with 7-day rolling bodyweight (`bodyweight_7d_avg_kg`).
  * **Gold (`sql/03_gold_views.sql`):** Read-only views powering the five Streamlit pages.
* **Precedence Rules (`config/source_precedence.yaml`):**
  * **Strength:** `macrofactor` > `liftosaur` > `fitnotes` (primary sets); same-day `garmin` / `fitbit` strength recordings enrich the session with duration, HR, and calories rather than creating duplicates.
  * **Running:** `garmin` > `fitbit` > `runna` (distance/pace/HR from wearable; Runna enriches workout intent/plan name).
  * **Daily Biometrics:** `garmin` > `fitbit` (coalesced by date).

See `docs/architecture.md` and `docs/deduplication_rules.md` for full specifications.

---

## Repository Layout

```text
workout_tracker/
├── .env                         # Local secrets (GARMIN_PERSONAL_API_KEY, git-ignored)
├── README.md
├── requirements.txt
├── app/
│   ├── main.py                  # Streamlit entry point
│   ├── utils/                   # Cached SQLite query loader & global sidebar filters
│   └── pages/                   # 5 report pages (Overview, Strength, Running, Load, Audit)
├── config/
│   ├── source_precedence.yaml   # Deduplication priority & thresholds
│   └── exercise_mapping.csv     # Raw app exercise names -> canonical IDs & primary muscles
├── data/
│   ├── raw/                     # Personal exports & synced Garmin JSONs (git-ignored)
│   ├── sample/                  # Bundled 2022–2026 sample exports
│   └── warehouse/               # Generated SQLite database workouts.db (git-ignored)
├── docs/                        # Architecture & deduplication specs
├── sql/                         # Bronze/Silver DDL & Gold analytical views
└── src/
    ├── config.py                # Paths & precedence loader
    ├── db.py                    # SQLite connection & view helpers
    ├── pipeline.py              # Reproducible build runner
    ├── ingest/
    │   ├── fitnotes.py          # Direct FitNotes SQLite backup (+ CSV fallback)
    │   ├── garmin_sync.py       # Garmin Connect Personal API pull script
    │   ├── garmin.py            # Garmin JSON (+ CSV fallback) Bronze loader
    │   ├── liftosaur.py         # Liftosaur parser
    │   ├── macrofactor.py       # MacroFactor Workouts parser
    │   ├── runna.py             # Runna parser
    │   └── fitbit.py            # Fitbit parser
    └── transform/
        ├── exercise_mapper.py   # Canonical exercise lookup
        └── deduplicate.py       # Cross-app merge & enrichment engine
```
