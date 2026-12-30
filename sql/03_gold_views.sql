-- gold layer views powering the 5 streamlit dashboard pages

drop view if exists gold_daily_activity_summary;
create view gold_daily_activity_summary as
select
    a.activity_date
    , count(distinct a.activity_id) as total_sessions
    , sum(case when a.modality = 'strength' then 1 else 0 end) as strength_sessions
    , sum(case when a.modality = 'run' then 1 else 0 end) as run_sessions
    , round(coalesce(sum(a.duration_min), 0.0), 1) as active_minutes
    , round(coalesce(sum(case when a.modality = 'run' then a.distance_km else 0.0 end), 0.0), 2) as run_distance_km
    , case
        when sum(case when a.modality = 'strength' then 1 else 0 end) > 0
            and sum(case when a.modality = 'run' then 1 else 0 end) > 0
            then 'double_day'
        when sum(case when a.modality = 'strength' then 1 else 0 end) > 0
            then 'strength'
        when sum(case when a.modality = 'run' then 1 else 0 end) > 0
            then 'run'
        else 'other'
    end as day_modality
from silver_activities as a
group by a.activity_date;

drop view if exists gold_strength_exercise_progression;
create view gold_strength_exercise_progression as
select
    s.workout_date
    , s.source_app
    , coalesce(s.canonical_exercise_id, lower(replace(s.raw_exercise_name, ' ', '_'))) as exercise_id
    , coalesce(s.canonical_exercise_name, s.raw_exercise_name) as exercise_name
    , coalesce(s.primary_muscle, 'unmapped') as primary_muscle
    , s.is_mapped
    , count(*) as total_sets
    , sum(case when s.is_warmup = 0 then 1 else 0 end) as working_sets
    , max(case when s.is_warmup = 0 then s.weight_kg end) as top_weight_kg
    , round(max(case when s.is_warmup = 0 then s.e1rm_kg end), 2) as best_e1rm_kg
    , round(sum(case when s.is_warmup = 0 then s.volume_kg else 0.0 end), 1) as working_volume_kg
from silver_strength_sets as s
group by
    s.workout_date
    , s.source_app
    , coalesce(s.canonical_exercise_id, lower(replace(s.raw_exercise_name, ' ', '_')))
    , coalesce(s.canonical_exercise_name, s.raw_exercise_name)
    , coalesce(s.primary_muscle, 'unmapped')
    , s.is_mapped;

drop view if exists gold_running_sessions;
create view gold_running_sessions as
select
    a.activity_id
    , a.activity_date
    , a.start_timestamp
    , a.primary_source
    , a.enriched_by_source
    , coalesce(a.workout_intent, 'unclassified') as workout_intent
    , a.plan_name
    , a.duration_min
    , a.distance_km
    , a.avg_pace_min_per_km
    , a.avg_hr_bpm
    , a.max_hr_bpm
    , a.elevation_gain_m
    , a.hr_zone_1_min
    , a.hr_zone_2_min
    , a.hr_zone_3_min
    , a.hr_zone_4_min
    , a.hr_zone_5_min
    , case
        when a.avg_pace_min_per_km > 0 and a.avg_hr_bpm > 0
            then round((1000.0 / a.avg_pace_min_per_km) / a.avg_hr_bpm, 3)
        else null
    end as aerobic_efficiency_index
from silver_activities as a
where a.modality = 'run';

drop view if exists gold_source_coverage;
create view gold_source_coverage as
select
    source_app
    , 'strength_sets' as grain
    , min(workout_date) as first_date
    , max(workout_date) as last_date
    , count(*) as row_count
from bronze_strength_sets
group by source_app

union all

select
    source_app
    , 'activities' as grain
    , min(activity_date) as first_date
    , max(activity_date) as last_date
    , count(*) as row_count
from bronze_activities
group by source_app

union all

select
    source_app
    , 'daily_metrics' as grain
    , min(metric_date) as first_date
    , max(metric_date) as last_date
    , count(*) as row_count
from bronze_daily_metrics
group by source_app;

drop view if exists gold_unmapped_exercises;
create view gold_unmapped_exercises as
select
    s.source_app
    , s.raw_exercise_name
    , count(*) as set_count
    , min(s.workout_date) as first_seen
    , max(s.workout_date) as last_seen
from silver_strength_sets as s
where s.is_mapped = 0
group by
    s.source_app
    , s.raw_exercise_name
order by set_count desc;
