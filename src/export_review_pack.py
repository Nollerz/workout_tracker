from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sqlite3
import pandas as pd

from src.config import DB_PATH, REPO_ROOT


def _md_table(df: pd.DataFrame) -> str:
    """Render a DataFrame as a clean Markdown table without requiring tabulate."""
    if df.empty:
        return "_No records in selected window._"
    cols = [str(c) for c in df.columns]
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    lines = [header, sep]
    for _, row in df.iterrows():
        vals = []
        for v in row:
            if pd.isna(v) or v is None:
                vals.append("-")
            elif isinstance(v, float):
                vals.append(f"{v:.2f}".rstrip("0").rstrip("."))
            else:
                vals.append(str(v).replace("|", "/"))
        lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines)


def build_review_pack(
    start_date: str = "2025-01-01",
    end_date: str | None = None,
    db_path: Path = DB_PATH,
    out_dir: Path | None = None,
    include_warmups_in_csv: bool = False,
) -> Path:
    end_date = end_date or date.today().isoformat()
    out_dir = out_dir or (REPO_ROOT / "exports" / "review_pack")
    out_dir.mkdir(parents=True, exist_ok=True)

    if not db_path.exists():
        raise FileNotFoundError(
            f"Warehouse database not found at {db_path}. Run `python -m src.pipeline` first."
        )

    conn = sqlite3.connect(str(db_path))
    try:
        # 1. Strength sets (window)
        warmup_filter = "" if include_warmups_in_csv else "and s.is_warmup = 0"
        strength_df = pd.read_sql_query(
            f"""
            select
                s.workout_date
                , s.source_app
                , coalesce(s.canonical_exercise_name, s.raw_exercise_name) as exercise
                , coalesce(s.primary_muscle, 'unmapped') as primary_muscle
                , s.set_number
                , s.reps
                , s.weight_kg
                , s.rpe
                , case when s.rpe is not null then round(10.0 - s.rpe, 1) else null end as rir
                , s.e1rm_kg
                , s.is_warmup
            from silver_strength_sets as s
            where s.workout_date between ? and ?
                {warmup_filter}
            order by
                s.workout_date
                , exercise
                , s.set_number
            """,
            conn,
            params=(start_date, end_date),
        )

        # Working sets only for summary stats
        strength_working = strength_df[strength_df["is_warmup"] == 0].copy()

        # All-time peak strength reference (for older peak-strength blocks)
        all_time_peaks = pd.read_sql_query(
            """
            with ranked as (
                select
                    coalesce(s.canonical_exercise_name, s.raw_exercise_name) as exercise
                    , coalesce(s.primary_muscle, 'unmapped') as primary_muscle
                    , s.workout_date as peak_date
                    , s.weight_kg as peak_weight_kg
                    , s.reps as peak_reps
                    , s.e1rm_kg as all_time_best_e1rm_kg
                    , row_number() over (
                        partition by coalesce(s.canonical_exercise_name, s.raw_exercise_name)
                        order by s.e1rm_kg desc, s.weight_kg desc, s.workout_date desc
                    ) as rn
                from silver_strength_sets as s
                where s.is_warmup = 0
                    and s.e1rm_kg is not null
            )
            select
                exercise
                , primary_muscle
                , all_time_best_e1rm_kg
                , peak_weight_kg
                , peak_reps
                , peak_date
            from ranked
            where rn = 1
            order by all_time_best_e1rm_kg desc
            """,
            conn,
        )

        # 2. Cardio / running sessions (deduplicated runs from silver + non-run cardio from bronze)
        cardio_df = pd.read_sql_query(
            """
            select
                a.activity_date
                , a.modality
                , a.activity_name
                , a.workout_intent
                , round(a.duration_min, 1) as duration_min
                , round(a.distance_km, 2) as distance_km
                , round(a.avg_pace_min_per_km, 2) as avg_pace_min_per_km
                , round(a.avg_hr_bpm, 1) as avg_hr_bpm
                , round(a.max_hr_bpm, 1) as max_hr_bpm
                , round(a.calories_kcal, 0) as calories_kcal
                , a.primary_source
            from silver_activities as a
            where a.modality = 'run'
                and a.activity_date between ? and ?

            union all

            select
                b.activity_date
                , b.modality
                , b.activity_name
                , b.workout_intent
                , round(b.duration_min, 1) as duration_min
                , round(b.distance_km, 2) as distance_km
                , round(b.avg_pace_min_per_km, 2) as avg_pace_min_per_km
                , round(b.avg_hr_bpm, 1) as avg_hr_bpm
                , round(b.max_hr_bpm, 1) as max_hr_bpm
                , round(b.calories_kcal, 0) as calories_kcal
                , b.source_app as primary_source
            from bronze_activities as b
            where b.modality not in ('run', 'strength')
                and b.activity_date between ? and ?
            order by activity_date
            """,
            conn,
            params=(start_date, end_date, start_date, end_date),
        )

        # 3. Daily health & body stats
        health_df = pd.read_sql_query(
            """
            select
                d.metric_date
                , d.bodyweight_kg
                , d.bodyweight_7d_avg_kg
                , d.steps
                , d.resting_hr_bpm
                , d.sleep_hours
                , d.primary_source
            from silver_daily_metrics as d
            where d.metric_date between ? and ?
            order by d.metric_date
            """,
            conn,
            params=(start_date, end_date),
        )

        # 4. Overall monthly consistency (strength + cardio)
        activities_df = pd.read_sql_query(
            """
            select
                a.activity_date
                , a.modality
                , a.duration_min
                , a.distance_km
            from silver_activities as a
            where a.activity_date between ? and ?
            order by a.activity_date
            """,
            conn,
            params=(start_date, end_date),
        )
    finally:
        conn.close()

    # Save clean CSVs
    strength_csv = out_dir / "strength_sets.csv"
    cardio_csv = out_dir / "cardio_sessions.csv"
    health_csv = out_dir / "daily_health.csv"
    strength_df.to_csv(strength_csv, index=False)
    cardio_df.to_csv(cardio_csv, index=False)
    health_df.to_csv(health_csv, index=False)

    # Build concise Markdown brief for direct chat paste/upload
    md_sections: list[str] = [
        f"# Training & Health Review Export ({start_date} to {end_date})",
        "",
        "All measurements are in metric units (`kg`, `km`, `min/km`, `bpm`, `hours`).",
        "",
    ]

    # Section A: High-level training cadence
    md_sections.append("## 1. Monthly Activity & Consistency")
    if not activities_df.empty:
        activities_df["month"] = pd.to_datetime(activities_df["activity_date"]).dt.strftime("%Y-%m")
        monthly_act = (
            activities_df.groupby("month", as_index=False)
            .agg(
                strength_sessions=("modality", lambda s: int((s == "strength").sum())),
                run_sessions=("modality", lambda s: int((s == "run").sum())),
                run_km=("distance_km", lambda s: round(float(s.fillna(0).sum()), 1)),
                active_hours=("duration_min", lambda s: round(float(s.fillna(0).sum()) / 60.0, 1)),
            )
            .sort_values("month")
        )
        md_sections.append(_md_table(monthly_act))
    else:
        md_sections.append("_No activity records in selected window._")
    md_sections.append("")

    # Section B: Strength Progression & All-Time Peak Comparison
    md_sections.append("## 2. Strength Summary (Top 25 Exercises by Working Sets + All-Time Peaks)")
    if not strength_working.empty:
        ex_agg = (
            strength_working.groupby(["exercise", "primary_muscle"], as_index=False)
            .agg(
                working_sets=("reps", "count"),
                sessions=("workout_date", "nunique"),
                top_weight_kg=("weight_kg", "max"),
                best_e1rm_kg=("e1rm_kg", "max"),
                avg_reps=("reps", "mean"),
                avg_rpe=("rpe", "mean"),
                last_done=("workout_date", "max"),
            )
            .sort_values("working_sets", ascending=False)
            .head(25)
        )
        ex_agg["avg_reps"] = ex_agg["avg_reps"].round(1)
        ex_agg["avg_rpe"] = ex_agg["avg_rpe"].round(1)
        ex_agg["best_e1rm_kg"] = ex_agg["best_e1rm_kg"].round(1)
        ex_agg = ex_agg.merge(
            all_time_peaks[["exercise", "all_time_best_e1rm_kg", "peak_date"]],
            on="exercise",
            how="left",
        )
        ex_agg["all_time_best_e1rm_kg"] = ex_agg["all_time_best_e1rm_kg"].round(1)
        md_sections.append(_md_table(ex_agg))

        md_sections.append("")
        md_sections.append("### Average Weekly Working Sets by Muscle Group (Active Weeks)")
        strength_working["week"] = pd.to_datetime(strength_working["workout_date"]).dt.strftime("%G-W%V")
        active_weeks = max(strength_working["week"].nunique(), 1)
        muscle_vol = (
            strength_working.groupby("primary_muscle", as_index=False)
            .agg(total_working_sets=("reps", "count"))
            .sort_values("total_working_sets", ascending=False)
        )
        muscle_vol["avg_sets_per_active_week"] = (muscle_vol["total_working_sets"] / active_weeks).round(1)
        md_sections.append(_md_table(muscle_vol))
    else:
        md_sections.append("_No working strength sets in selected window._")
    md_sections.append("")

    # Section C: Cardio / Running Weekly Volume Trends (Last 26 Weeks)
    md_sections.append("## 3. Cardio & Running Summary (Recent Weekly Volume Trends)")
    if not cardio_df.empty:
        cardio_df["dt"] = pd.to_datetime(cardio_df["activity_date"])
        cardio_df["week_start"] = (cardio_df["dt"] - pd.to_timedelta(cardio_df["dt"].dt.dayofweek, unit="D")).dt.strftime("%Y-%m-%d")
        wk_cardio = (
            cardio_df.groupby("week_start", as_index=False)
            .agg(
                sessions=("activity_date", "count"),
                total_km=("distance_km", lambda s: round(float(s.fillna(0).sum()), 1)),
                total_min=("duration_min", lambda s: round(float(s.fillna(0).sum()), 1)),
                avg_hr_bpm=("avg_hr_bpm", lambda s: round(float(s.dropna().mean()), 1) if s.notna().any() else None),
            )
            .sort_values("week_start")
            .tail(26)
        )
        md_sections.append(_md_table(wk_cardio))
    else:
        md_sections.append("_No cardio sessions in selected window._")
    md_sections.append("")

    # Section D: Monthly Health & Body Stats
    md_sections.append("## 4. Monthly Health & Body Stats")
    if not health_df.empty:
        health_df["month"] = pd.to_datetime(health_df["metric_date"]).dt.strftime("%Y-%m")
        monthly_health = (
            health_df.groupby("month", as_index=False)
            .agg(
                avg_weight_kg=("bodyweight_kg", lambda s: round(float(s.dropna().mean()), 2) if s.notna().any() else None),
                avg_steps=("steps", lambda s: round(float(s.dropna().mean()), 0) if s.notna().any() else None),
                avg_rhr_bpm=("resting_hr_bpm", lambda s: round(float(s.dropna().mean()), 1) if s.notna().any() else None),
                avg_sleep_hrs=("sleep_hours", lambda s: round(float(s.dropna().mean()), 2) if s.notna().any() else None),
                weigh_ins=("bodyweight_kg", lambda s: int(s.notna().sum())),
            )
            .sort_values("month")
        )
        md_sections.append(_md_table(monthly_health))
    else:
        md_sections.append("_No daily health metrics in selected window._")
    md_sections.append("")

    summary_md = out_dir / "review_summary.md"
    summary_md.write_text("\n".join(md_sections), encoding="utf-8")

    print(f"Review pack written to: {out_dir}")
    print(f"  - {summary_md.name} (paste or upload this first for a full overview)")
    print(f"  - {strength_csv.name} ({len(strength_df)} rows)")
    print(f"  - {cardio_csv.name} ({len(cardio_df)} rows)")
    print(f"  - {health_csv.name} ({len(health_df)} rows)")
    return out_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export 2025-2026 strength, cardio, and health data from workouts.db for LLM training review."
    )
    parser.add_argument(
        "--start-date",
        default="2025-01-01",
        help="Start date (YYYY-MM-DD, default: 2025-01-01).",
    )
    parser.add_argument(
        "--end-date",
        default=None,
        help="End date (YYYY-MM-DD, default: today).",
    )
    parser.add_argument(
        "--include-warmups",
        action="store_true",
        help="Include warmup sets in strength_sets.csv (excluded by default to keep exports compact).",
    )
    args = parser.parse_args()
    build_review_pack(
        start_date=args.start_date,
        end_date=args.end_date,
        include_warmups_in_csv=args.include_warmups,
    )


if __name__ == "__main__":
    main()
