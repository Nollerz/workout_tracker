from datetime import datetime, timezone
import pandas as pd


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_date(val) -> str | None:
    if pd.isna(val) or val is None or str(val).strip() == "":
        return None
    ts = pd.to_datetime(val, errors="coerce")
    if pd.isna(ts):
        return None
    return ts.strftime("%Y-%m-%d")


def normalize_timestamp(val) -> str | None:
    if pd.isna(val) or val is None or str(val).strip() == "":
        return None
    ts = pd.to_datetime(val, errors="coerce")
    if pd.isna(ts):
        return None
    return ts.strftime("%Y-%m-%d %H:%M:%S")


def to_float(val) -> float | None:
    if pd.isna(val) or val is None or str(val).strip() == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def to_int(val) -> int | None:
    f = to_float(val)
    return int(round(f)) if f is not None else None


def parse_pace_to_min_per_km(val) -> float | None:
    if pd.isna(val) or val is None or str(val).strip() == "":
        return None
    s = str(val).strip()
    if ":" in s:
        parts = s.split(":")
        try:
            if len(parts) == 2:
                return round(int(parts[0]) + int(parts[1]) / 60.0, 3)
            if len(parts) == 3:
                return round(int(parts[0]) * 60 + int(parts[1]) + int(parts[2]) / 60.0, 3)
        except ValueError:
            return None
    return to_float(s)
