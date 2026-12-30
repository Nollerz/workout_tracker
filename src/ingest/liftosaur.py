from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any
import pandas as pd
from src.ingest.base import utc_now_iso, normalize_date, normalize_timestamp, to_float, to_int

LBS_TO_KG = 0.45359237


def _epoch_to_ts(val: Any) -> str | None:
    """Convert Unix epoch (ms or s) or ISO date/timestamp string to YYYY-MM-DD HH:MM:SS."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        if num <= 0:
            return None
        # Epoch milliseconds are ~1e12+; epoch seconds are ~1e9
        secs = num / 1000.0 if num > 1e11 else num
        return datetime.fromtimestamp(secs, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    s = str(val).strip()
    if not s:
        return None
    if s.isdigit():
        num = float(s)
        secs = num / 1000.0 if num > 1e11 else num
        return datetime.fromtimestamp(secs, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return normalize_timestamp(s)


def _camel_to_title(text: str) -> str:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    spaced = spaced.replace("_", " ").replace("-", " ")
    spaced = re.sub(r"\s+", " ", spaced).strip()
    return spaced.title()


def _extract_custom_exercise_names(root: dict) -> dict[str, str]:
    """Pull custom exercise ID -> display name mappings from Liftosaur settings if present."""
    names: dict[str, str] = {}
    settings = root.get("settings")
    if not isinstance(settings, dict):
        return names
    custom = settings.get("customExercises") or settings.get("exercises")
    if isinstance(custom, dict):
        for ex_id, info in custom.items():
            if isinstance(info, dict) and info.get("name"):
                names[str(ex_id)] = str(info["name"]).strip()
            elif isinstance(info, str) and info.strip():
                names[str(ex_id)] = info.strip()
    elif isinstance(custom, list):
        for info in custom:
            if isinstance(info, dict) and info.get("id") and info.get("name"):
                names[str(info["id"])] = str(info["name"]).strip()
    return names


def _format_exercise_name(entry: dict, custom_names: dict[str, str]) -> str:
    ex_obj = entry.get("exercise") if isinstance(entry.get("exercise"), dict) else {}
    ex_id = str(ex_obj.get("id") or "").strip()
    equipment = str(ex_obj.get("equipment") or "").strip()

    if ex_id and ex_id in custom_names:
        base_name = custom_names[ex_id]
    elif entry.get("exerciseName"):
        base_name = str(entry["exerciseName"]).strip()
    elif ex_obj.get("name"):
        base_name = str(ex_obj["name"]).strip()
    elif ex_id:
        base_name = _camel_to_title(ex_id)
    elif entry.get("programExerciseId"):
        base_name = _camel_to_title(str(entry["programExerciseId"]))
    else:
        base_name = "Unknown Exercise"

    if equipment and equipment.lower() not in ("none", "other", "unknown"):
        eq_title = _camel_to_title(equipment)
        if eq_title.lower() not in base_name.lower():
            return f"{base_name} ({eq_title})"
    return base_name


def _extract_note_text(obj: dict) -> str | None:
    """Safely extract note/comment text from a Liftosaur workout, entry, or set dict."""
    parts: list[str] = []
    for key in ("note", "notes", "comment", "comments"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    parts.append(item.strip())
                elif isinstance(item, dict):
                    txt = item.get("text") or item.get("note") or item.get("comment")
                    if isinstance(txt, str) and txt.strip():
                        parts.append(txt.strip())
        elif isinstance(val, dict):
            txt = val.get("text") or val.get("note") or val.get("comment")
            if isinstance(txt, str) and txt.strip():
                parts.append(txt.strip())
    if not parts:
        return None
    # Preserve order while deduplicating
    return " | ".join(dict.fromkeys(parts))


def _combine_notes(*notes: tuple[str, str | None]) -> str | None:
    chunks: list[str] = []
    for prefix, text in notes:
        if text:
            chunks.append(f"{prefix}: {text}" if prefix else text)
    return " | ".join(chunks) if chunks else None


def _parse_weight_kg(set_obj: dict) -> float | None:
    w_obj = set_obj.get("completedWeight")
    if not isinstance(w_obj, dict) or w_obj.get("value") is None:
        w_obj = set_obj.get("weight")
    if isinstance(w_obj, dict):
        val = to_float(w_obj.get("value"))
        unit = str(w_obj.get("unit") or "kg").strip().lower()
    else:
        val = to_float(w_obj)
        unit = str(set_obj.get("unit") or "kg").strip().lower()

    if val is None:
        return None
    if "lb" in unit:
        return round(val * LBS_TO_KG, 2)
    return round(val, 2)


def _workout_fallback_timestamp(workout: dict) -> str | None:
    intervals = workout.get("intervals")
    if isinstance(intervals, list) and intervals:
        first_iv = intervals[0]
        if isinstance(first_iv, list) and first_iv:
            ts = _epoch_to_ts(first_iv[0])
            if ts:
                return ts
        elif isinstance(first_iv, dict) and first_iv.get("start"):
            ts = _epoch_to_ts(first_iv.get("start"))
            if ts:
                return ts
    for k in ("date", "timestamp", "startTime", "endTime"):
        ts = _epoch_to_ts(workout.get(k))
        if ts:
            return ts
    # Last resort: scan sets inside entries for any timestamp
    for entry in workout.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        for s_key in ("warmupSets", "sets"):
            for s in entry.get(s_key) or []:
                if isinstance(s, dict):
                    ts = _epoch_to_ts(s.get("timestamp"))
                    if ts:
                        return ts
    return None


def _extract_from_json(path: Path, now: str) -> list[tuple]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    root = raw.get("state", raw) if isinstance(raw, dict) else {}
    if not isinstance(root, dict):
        return []

    history = root.get("history") or []
    if not isinstance(history, list):
        return []

    custom_names = _extract_custom_exercise_names(root)
    rows: list[tuple] = []

    for workout in history:
        if not isinstance(workout, dict):
            continue
        fallback_ts = _workout_fallback_timestamp(workout)
        if not fallback_ts:
            continue
        workout_date = fallback_ts[:10]
        workout_note = _extract_note_text(workout)

        for entry in workout.get("entries") or []:
            if not isinstance(entry, dict):
                continue
            ex_name = _format_exercise_name(entry, custom_names)
            entry_note = _extract_note_text(entry)

            set_streams: list[tuple[list[Any], bool]] = [
                (entry.get("warmupSets") or [], True),
                (entry.get("sets") or [], False),
            ]
            set_counter = 0

            for set_list, stream_is_warmup in set_streams:
                if not isinstance(set_list, list):
                    continue
                for s in set_list:
                    if not isinstance(s, dict):
                        continue
                    if s.get("isCompleted") is False:
                        continue

                    reps = to_int(s.get("completedReps"))
                    if reps is None and s.get("isCompleted") is True:
                        reps = to_int(s.get("reps"))
                    if reps is None or reps <= 0:
                        continue

                    set_counter += 1
                    weight_kg = _parse_weight_kg(s)
                    rpe = to_float(s.get("completedRpe"))
                    if rpe is None:
                        rpe = to_float(s.get("rpe"))

                    is_warmup = 1 if (
                        stream_is_warmup
                        or bool(s.get("isWarmup"))
                        or bool(s.get("warmup"))
                        or str(s.get("vtype") or "").strip().lower() == "warmup"
                    ) else 0

                    set_ts = _epoch_to_ts(s.get("timestamp")) or fallback_ts
                    set_note = _extract_note_text(s)
                    combined_note = _combine_notes(
                        ("Workout", workout_note),
                        ("Exercise", entry_note),
                        ("Set", set_note),
                    )

                    rows.append((
                        "liftosaur",
                        path.name,
                        workout_date,
                        set_ts,
                        ex_name,
                        set_counter,
                        reps,
                        weight_kg,
                        rpe,
                        is_warmup,
                        combined_note,
                        now,
                    ))
    return rows


def _extract_from_csv(path: Path, now: str) -> list[tuple]:
    df = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in df.columns}
    ts_col = cols.get("workout datetime") or cols.get("timestamp") or cols.get("date")
    ex_col = cols.get("exercise") or cols.get("exercise_name")
    weight_col = (
        cols.get("completed weight value")
        or cols.get("weight_kg")
        or cols.get("weight")
    )
    unit_col = (
        cols.get("completed weight unit")
        or cols.get("unit")
        or cols.get("weight_unit")
    )
    reps_col = (
        cols.get("completed reps")
        or cols.get("completed_reps")
        or cols.get("reps")
    )
    rpe_col = (
        cols.get("completed rpe")
        or cols.get("completed_rpe")
        or cols.get("rpe")
    )
    warmup_col = (
        cols.get("is warmup set?")
        or cols.get("is_warmup")
        or cols.get("warmup")
    )
    set_col = cols.get("set_number") or cols.get("set")
    notes_col = cols.get("notes") or cols.get("note")

    if not (ts_col and ex_col and weight_col and reps_col):
        return []

    rows: list[tuple] = []
    for idx, rec in df.iterrows():
        w_date = normalize_date(rec[ts_col])
        w_ts = normalize_timestamp(rec[ts_col])
        if not w_date:
            continue
        reps = to_int(rec[reps_col])
        if reps is None or reps <= 0:
            continue
        weight = to_float(rec[weight_col])
        if weight is not None and unit_col and pd.notna(rec[unit_col]):
            if "lb" in str(rec[unit_col]).lower():
                weight = round(weight * LBS_TO_KG, 2)
        warmup_raw = rec[warmup_col] if warmup_col and pd.notna(rec[warmup_col]) else False
        is_warmup = 1 if str(warmup_raw).strip().lower() in ("1", "true", "yes", "warmup") else 0
        rows.append((
            "liftosaur",
            path.name,
            w_date,
            w_ts,
            str(rec[ex_col]).strip(),
            to_int(rec[set_col]) if set_col else idx + 1,
            reps,
            weight,
            to_float(rec[rpe_col]) if rpe_col else None,
            is_warmup,
            str(rec[notes_col]).strip() if notes_col and pd.notna(rec[notes_col]) else None,
            now,
        ))
    return rows


def ingest_liftosaur(file_paths: list[Path], conn) -> int:
    rows: list[tuple] = []
    now = utc_now_iso()

    for path in file_paths:
        if path.suffix.lower() == ".json":
            rows.extend(_extract_from_json(path, now))
        elif path.suffix.lower() == ".csv":
            rows.extend(_extract_from_csv(path, now))

    if rows:
        conn.executemany(
            """
            insert into bronze_strength_sets (
                source_app
                , source_file
                , workout_date
                , workout_timestamp
                , raw_exercise_name
                , set_number
                , reps
                , weight_kg
                , rpe
                , is_warmup
                , notes
                , ingested_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    return len(rows)
