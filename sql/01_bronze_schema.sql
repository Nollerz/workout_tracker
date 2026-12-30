-- bronze layer: raw ingested records with minimal normalization

create table if not exists bronze_strength_sets (
    bronze_set_id integer primary key autoincrement
    , source_app text not null
    , source_file text not null
    , workout_date text not null
    , workout_timestamp text
    , raw_exercise_name text not null
    , set_number integer
    , reps integer
    , weight_kg real
    , rpe real
    , is_warmup integer not null default 0
    , notes text
    , ingested_at text not null
);

create table if not exists bronze_activities (
    bronze_activity_id integer primary key autoincrement
    , source_app text not null
    , source_file text not null
    , source_activity_id text
    , activity_date text not null
    , start_timestamp text
    , modality text not null
    , activity_name text
    , workout_intent text
    , plan_name text
    , duration_min real
    , distance_km real
    , avg_pace_min_per_km real
    , avg_hr_bpm real
    , max_hr_bpm real
    , calories_kcal real
    , elevation_gain_m real
    , hr_zone_1_min real
    , hr_zone_2_min real
    , hr_zone_3_min real
    , hr_zone_4_min real
    , hr_zone_5_min real
    , ingested_at text not null
);

create table if not exists bronze_daily_metrics (
    bronze_daily_id integer primary key autoincrement
    , source_app text not null
    , source_file text not null
    , metric_date text not null
    , steps integer
    , resting_hr_bpm real
    , sleep_hours real
    , bodyweight_kg real
    , ingested_at text not null
);

create table if not exists dim_exercise_mapping (
    source_app text not null
    , raw_exercise_name text not null
    , canonical_exercise_id text not null
    , canonical_exercise_name text not null
    , primary_muscle text not null
    , movement_pattern text
    , equipment text
    , primary key (source_app, raw_exercise_name)
);

-- silver layer tables populated by python deduplication engine

create table if not exists silver_activities (
    activity_id text primary key
    , activity_date text not null
    , start_timestamp text
    , modality text not null
    , primary_source text not null
    , enriched_by_source text
    , source_type text not null
    , activity_name text
    , workout_intent text
    , plan_name text
    , duration_min real
    , distance_km real
    , avg_pace_min_per_km real
    , avg_hr_bpm real
    , max_hr_bpm real
    , calories_kcal real
    , elevation_gain_m real
    , hr_zone_1_min real
    , hr_zone_2_min real
    , hr_zone_3_min real
    , hr_zone_4_min real
    , hr_zone_5_min real
    , set_count integer default 0
    , working_set_count integer default 0
    , total_volume_kg real default 0.0
);

create table if not exists silver_strength_sets (
    set_id integer primary key autoincrement
    , activity_id text not null
    , workout_date text not null
    , workout_timestamp text
    , source_app text not null
    , raw_exercise_name text not null
    , canonical_exercise_id text
    , canonical_exercise_name text
    , primary_muscle text
    , movement_pattern text
    , equipment text
    , is_mapped integer not null default 0
    , set_number integer
    , reps integer
    , weight_kg real
    , volume_kg real
    , e1rm_kg real
    , rpe real
    , is_warmup integer not null default 0
    , foreign key (activity_id) references silver_activities (activity_id)
);

create table if not exists silver_daily_metrics (
    metric_date text primary key
    , primary_source text not null
    , steps integer
    , resting_hr_bpm real
    , sleep_hours real
    , bodyweight_kg real
    , bodyweight_7d_avg_kg real
);

create table if not exists silver_dedup_log (
    log_id integer primary key autoincrement
    , activity_date text not null
    , modality text not null
    , action text not null
    , kept_source text not null
    , dropped_or_merged_source text not null
    , match_rule text not null
    , details text
);
