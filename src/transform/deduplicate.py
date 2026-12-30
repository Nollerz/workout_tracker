import pandas as pd
from src.config import load_precedence_config
from src.transform.exercise_mapper import lookup_exercise


def calc_e1rm_kg(weight_kg: float | None, reps: int | None) -> float | None:
    if weight_kg is None or reps is None or weight_kg <= 0 or reps <= 0:
        return None
    if reps == 1:
        return round(weight_kg, 2)
    return round(weight_kg * (1.0 + reps / 30.0), 2)


def build_silver_layer(conn, exercise_mapping: dict) -> dict:
    cfg = load_precedence_config()
    strength_rank = cfg["strength_session_precedence"]
    run_rank = cfg["running_session_precedence"]
    daily_rank = cfg["daily_metrics_precedence"]
    dist_tol = float(cfg["matching_rules"].get("run_distance_tolerance_pct", 0.12))

    dedup_logs = []
    silver_activities = []
    silver_sets = []

    # ------------------------------------------------------------------
    # 1. STRENGTH SESSIONS (Lifting Apps + Wearable Enrichment)
    # ------------------------------------------------------------------
    sets_df = pd.read_sql_query("select * from bronze_strength_sets", conn)
    acts_df = pd.read_sql_query("select * from bronze_activities", conn)

    wearable_strength = acts_df[acts_df["modality"] == "strength"].copy()
    matched_wearable_strength_ids = set()

    if not sets_df.empty:
        for workout_date, day_sets in sets_df.groupby("workout_date"):
            sources_present = sorted(
                day_sets["source_app"].unique().tolist(),
                key=lambda s: strength_rank.get(s, 99),
            )
            primary_source = sources_present[0]
            for dropped in sources_present[1:]:
                dedup_logs.append((
                    workout_date,
                    "strength",
                    "dropped_duplicate",
                    primary_source,
                    dropped,
                    "strength_app_precedence_same_date",
                    f"Kept {primary_source} sets; suppressed {dropped} sets on {workout_date}",
                ))

            chosen_sets = day_sets[day_sets["source_app"] == primary_source].copy()
            activity_id = f"str_{workout_date}_{primary_source}"

            # Look for a wearable strength session on the same date to enrich HR/duration
            same_day_wear = wearable_strength[wearable_strength["activity_date"] == workout_date]
            enriched_by = None
            duration_min = None
            avg_hr = None
            max_hr = None
            calories = None
            start_ts = chosen_sets["workout_timestamp"].dropna().min() if not chosen_sets["workout_timestamp"].dropna().empty else None

            if not same_day_wear.empty:
                same_day_wear = same_day_wear.assign(
                    _rank=same_day_wear["source_app"].map(lambda s: strength_rank.get(s, 99))
                ).sort_values("_rank")
                best_wear = same_day_wear.iloc[0]
                enriched_by = best_wear["source_app"]
                duration_min = best_wear["duration_min"]
                avg_hr = best_wear["avg_hr_bpm"]
                max_hr = best_wear["max_hr_bpm"]
                calories = best_wear["calories_kcal"]
                if not start_ts and pd.notna(best_wear["start_timestamp"]):
                    start_ts = best_wear["start_timestamp"]

                for _, w_row in same_day_wear.iterrows():
                    matched_wearable_strength_ids.add(int(w_row["bronze_activity_id"]))
                    action = "merged_enrichment" if w_row["bronze_activity_id"] == best_wear["bronze_activity_id"] else "dropped_duplicate"
                    dedup_logs.append((
                        workout_date,
                        "strength",
                        action,
                        primary_source,
                        w_row["source_app"],
                        "same_date_wearable_enrichment",
                        f"Enriched {primary_source} session with {w_row['source_app']} telemetry (duration/HR)",
                    ))

            total_sets = len(chosen_sets)
            working_sets = int((chosen_sets["is_warmup"] == 0).sum())
            total_vol = 0.0

            for _, s_row in chosen_sets.iterrows():
                w_kg = float(s_row["weight_kg"]) if pd.notna(s_row["weight_kg"]) else 0.0
                reps = int(s_row["reps"]) if pd.notna(s_row["reps"]) else 0
                vol_kg = round(w_kg * reps, 2)
                is_warm = int(s_row["is_warmup"])
                if is_warm == 0:
                    total_vol += vol_kg
                e1rm = calc_e1rm_kg(w_kg, reps)
                mapped = lookup_exercise(exercise_mapping, primary_source, s_row["raw_exercise_name"])
                silver_sets.append((
                    activity_id,
                    workout_date,
                    s_row["workout_timestamp"],
                    primary_source,
                    s_row["raw_exercise_name"],
                    mapped["canonical_exercise_id"] if mapped else None,
                    mapped["canonical_exercise_name"] if mapped else None,
                    mapped["primary_muscle"] if mapped else None,
                    mapped["movement_pattern"] if mapped else None,
                    mapped["equipment"] if mapped else None,
                    1 if mapped else 0,
                    int(s_row["set_number"]) if pd.notna(s_row["set_number"]) else None,
                    reps,
                    w_kg,
                    vol_kg,
                    e1rm,
                    float(s_row["rpe"]) if pd.notna(s_row["rpe"]) else None,
                    is_warm,
                ))

            silver_activities.append((
                activity_id,
                workout_date,
                start_ts,
                "strength",
                primary_source,
                enriched_by,
                "lifting_log_enriched" if enriched_by else "lifting_log_only",
                "Strength Training",
                None,
                None,
                float(duration_min) if pd.notna(duration_min) else round(max(25.0, total_sets * 2.5), 1),
                None,
                None,
                float(avg_hr) if pd.notna(avg_hr) else None,
                float(max_hr) if pd.notna(max_hr) else None,
                float(calories) if pd.notna(calories) else None,
                None,
                None,
                None,
                None,
                None,
                None,
                total_sets,
                working_sets,
                round(total_vol, 1),
            ))

    # Keep unmatched wearable strength workouts as wearable_only (for Page 1 consistency)
    unmatched_wear_str = wearable_strength[~wearable_strength["bronze_activity_id"].isin(matched_wearable_strength_ids)]
    for workout_date, grp in unmatched_wear_str.groupby("activity_date"):
        grp = grp.assign(_rank=grp["source_app"].map(lambda s: strength_rank.get(s, 99))).sort_values("_rank")
        best = grp.iloc[0]
        for _, extra in grp.iloc[1:].iterrows():
            dedup_logs.append((
                workout_date,
                "strength",
                "dropped_duplicate",
                best["source_app"],
                extra["source_app"],
                "wearable_strength_precedence",
                f"Kept {best['source_app']} wearable strength session; dropped {extra['source_app']}",
            ))
        silver_activities.append((
            f"str_wear_{workout_date}_{best['source_app']}_{best['bronze_activity_id']}",
            workout_date,
            best["start_timestamp"],
            "strength",
            best["source_app"],
            None,
            "wearable_only",
            best["activity_name"],
            None,
            None,
            best["duration_min"],
            None,
            None,
            best["avg_hr_bpm"],
            best["max_hr_bpm"],
            best["calories_kcal"],
            None,
            best["hr_zone_1_min"],
            best["hr_zone_2_min"],
            best["hr_zone_3_min"],
            best["hr_zone_4_min"],
            best["hr_zone_5_min"],
            0,
            0,
            0.0,
        ))

    # ------------------------------------------------------------------
    # 2. RUNNING SESSIONS (Garmin > Fitbit > Runna, with Runna intent enrichment)
    # ------------------------------------------------------------------
    runs_df = acts_df[acts_df["modality"] == "run"].copy()
    if not runs_df.empty:
        for run_date, day_runs in runs_df.groupby("activity_date"):
            day_runs = day_runs.assign(
                _rank=day_runs["source_app"].map(lambda s: run_rank.get(s, 99))
            ).sort_values(["_rank", "bronze_activity_id"])

            kept_runs = []
            for _, row in day_runs.iterrows():
                matched_idx = None
                for i, kept in enumerate(kept_runs):
                    k_dist = kept["distance_km"]
                    r_dist = row["distance_km"]
                    same_dist = True
                    if pd.notna(k_dist) and pd.notna(r_dist) and k_dist > 0:
                        same_dist = abs(k_dist - r_dist) / max(k_dist, 0.1) <= dist_tol
                    if same_dist and row["source_app"] != kept["source_app"]:
                        matched_idx = i
                        break

                if matched_idx is None:
                    kept_runs.append(row.to_dict())
                else:
                    target = kept_runs[matched_idx]
                    if row["source_app"] == "runna":
                        target["enriched_by_source"] = "runna"
                        if pd.notna(row["workout_intent"]):
                            target["workout_intent"] = row["workout_intent"]
                        if pd.notna(row["plan_name"]):
                            target["plan_name"] = row["plan_name"]
                        dedup_logs.append((
                            run_date,
                            "run",
                            "merged_enrichment",
                            target["source_app"],
                            "runna",
                            "run_same_date_distance_tolerance",
                            f"Enriched {target['source_app']} run ({target['distance_km']} km) with Runna intent: {row['workout_intent']}",
                        ))
                    else:
                        dedup_logs.append((
                            run_date,
                            "run",
                            "dropped_duplicate",
                            target["source_app"],
                            row["source_app"],
                            "run_source_precedence",
                            f"Kept {target['source_app']} run ({target['distance_km']} km); suppressed {row['source_app']} ({row['distance_km']} km)",
                        ))

            for idx, r in enumerate(kept_runs):
                enriched = r.get("enriched_by_source")
                silver_activities.append((
                    f"run_{run_date}_{r['source_app']}_{idx}",
                    run_date,
                    r["start_timestamp"],
                    "run",
                    r["source_app"],
                    enriched,
                    "wearable_enriched" if enriched else "wearable_primary",
                    r["activity_name"],
                    r["workout_intent"],
                    r["plan_name"],
                    r["duration_min"],
                    r["distance_km"],
                    r["avg_pace_min_per_km"],
                    r["avg_hr_bpm"],
                    r["max_hr_bpm"],
                    r["calories_kcal"],
                    r["elevation_gain_m"],
                    r["hr_zone_1_min"],
                    r["hr_zone_2_min"],
                    r["hr_zone_3_min"],
                    r["hr_zone_4_min"],
                    r["hr_zone_5_min"],
                    0,
                    0,
                    0.0,
                ))

    # ------------------------------------------------------------------
    # 3. DAILY PASSIVE METRICS (Garmin > Fitbit with backfill coalesce)
    # ------------------------------------------------------------------
    daily_df = pd.read_sql_query("select * from bronze_daily_metrics", conn)
    silver_daily_rows = []
    if not daily_df.empty:
        daily_df = daily_df.assign(
            _rank=daily_df["source_app"].map(lambda s: daily_rank.get(s, 99))
        ).sort_values(["metric_date", "_rank"])

        records = []
        for m_date, grp in daily_df.groupby("metric_date"):
            primary_src = grp.iloc[0]["source_app"]
            steps = grp["steps"].dropna().iloc[0] if not grp["steps"].dropna().empty else None
            rhr = grp["resting_hr_bpm"].dropna().iloc[0] if not grp["resting_hr_bpm"].dropna().empty else None
            sleep = grp["sleep_hours"].dropna().iloc[0] if not grp["sleep_hours"].dropna().empty else None
            bw = grp["bodyweight_kg"].dropna().iloc[0] if not grp["bodyweight_kg"].dropna().empty else None
            records.append({
                "metric_date": m_date,
                "primary_source": primary_src,
                "steps": int(steps) if steps is not None else None,
                "resting_hr_bpm": float(rhr) if rhr is not None else None,
                "sleep_hours": float(sleep) if sleep is not None else None,
                "bodyweight_kg": float(bw) if bw is not None else None,
            })

        rdf = pd.DataFrame(records).sort_values("metric_date")
        rdf["bodyweight_7d_avg_kg"] = rdf["bodyweight_kg"].rolling(window=7, min_periods=1).mean().round(2)
        for _, r in rdf.iterrows():
            silver_daily_rows.append((
                r["metric_date"],
                r["primary_source"],
                int(r["steps"]) if pd.notna(r["steps"]) else None,
                float(r["resting_hr_bpm"]) if pd.notna(r["resting_hr_bpm"]) else None,
                float(r["sleep_hours"]) if pd.notna(r["sleep_hours"]) else None,
                float(r["bodyweight_kg"]) if pd.notna(r["bodyweight_kg"]) else None,
                float(r["bodyweight_7d_avg_kg"]) if pd.notna(r["bodyweight_7d_avg_kg"]) else None,
            ))

    # Write all silver tables
    if silver_activities:
        conn.executemany(
            """
            insert into silver_activities (
                activity_id
                , activity_date
                , start_timestamp
                , modality
                , primary_source
                , enriched_by_source
                , source_type
                , activity_name
                , workout_intent
                , plan_name
                , duration_min
                , distance_km
                , avg_pace_min_per_km
                , avg_hr_bpm
                , max_hr_bpm
                , calories_kcal
                , elevation_gain_m
                , hr_zone_1_min
                , hr_zone_2_min
                , hr_zone_3_min
                , hr_zone_4_min
                , hr_zone_5_min
                , set_count
                , working_set_count
                , total_volume_kg
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            silver_activities,
        )

    if silver_sets:
        conn.executemany(
            """
            insert into silver_strength_sets (
                activity_id
                , workout_date
                , workout_timestamp
                , source_app
                , raw_exercise_name
                , canonical_exercise_id
                , canonical_exercise_name
                , primary_muscle
                , movement_pattern
                , equipment
                , is_mapped
                , set_number
                , reps
                , weight_kg
                , volume_kg
                , e1rm_kg
                , rpe
                , is_warmup
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            silver_sets,
        )

    if silver_daily_rows:
        conn.executemany(
            """
            insert into silver_daily_metrics (
                metric_date
                , primary_source
                , steps
                , resting_hr_bpm
                , sleep_hours
                , bodyweight_kg
                , bodyweight_7d_avg_kg
            ) values (?, ?, ?, ?, ?, ?, ?)
            """,
            silver_daily_rows,
        )

    if dedup_logs:
        conn.executemany(
            """
            insert into silver_dedup_log (
                activity_date
                , modality
                , action
                , kept_source
                , dropped_or_merged_source
                , match_rule
                , details
            ) values (?, ?, ?, ?, ?, ?, ?)
            """,
            dedup_logs,
        )

    conn.commit()
    return {
        "silver_activities": len(silver_activities),
        "silver_strength_sets": len(silver_sets),
        "silver_daily_metrics": len(silver_daily_rows),
        "dedup_events": len(dedup_logs),
    }
