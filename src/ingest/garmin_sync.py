from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable

from src.config import RAW_DIR, REPO_ROOT

GARMIN_RAW_DIR = RAW_DIR / "garmin"
ACTIVITIES_JSON = GARMIN_RAW_DIR / "garmin_activities_api.json"
DAILY_JSON = GARMIN_RAW_DIR / "garmin_daily_api.json"


def load_dotenv_file(env_path: Path | None = None) -> None:
    """Load KEY=VALUE pairs from repo .env without requiring python-dotenv."""
    path = env_path or (REPO_ROOT / ".env")
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and not os.environ.get(key):
            os.environ[key] = val


def _iter_date_chunks(start_d: date, end_d: date, chunk_days: int):
    cur = start_d
    while cur <= end_d:
        chunk_end = min(cur + timedelta(days=chunk_days - 1), end_d)
        yield cur.isoformat(), chunk_end.isoformat()
        cur = chunk_end + timedelta(days=1)


def _extract_status_code(exc: Exception) -> int | None:
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) is not None:
        return int(resp.status_code)
    status = getattr(exc, "status_code", None)
    return int(status) if status is not None else None


def _extract_retry_wait(exc: Exception, attempt: int) -> float:
    msg = str(exc)
    match = re.search(r'"retryInSeconds"\s*:\s*(\d+(?:\.\d+)?)', msg)
    if match:
        return float(match.group(1)) + 1.0
    resp = getattr(exc, "response", None)
    if resp is not None:
        headers = getattr(resp, "headers", None) or {}
        retry_after = headers.get("Retry-After") or headers.get("retry-after")
        if retry_after is not None:
            try:
                return float(retry_after) + 1.0
            except ValueError:
                pass
    return 1.5 * (2 ** attempt)


def _obtain_token_with_retry(
    authenticator: Any,
    api_key: str,
    max_retries: int = 5,
    force_refresh: bool = False,
) -> Any:
    for attempt in range(max_retries + 1):
        try:
            if force_refresh:
                return authenticator.obtain_token(api_key, force_refresh=True)
            return authenticator.obtain_token(api_key)
        except Exception as exc:
            status = _extract_status_code(exc)
            if status in (429, 500, 502, 503, 504) and attempt < max_retries:
                wait_s = _extract_retry_wait(exc, attempt)
                print(f"  Auth HTTP {status} -- retrying in {wait_s:.1f}s...")
                time.sleep(wait_s)
                continue
            raise


def _call_with_retry(
    fn: Callable[[], Any],
    authenticator: Any,
    client: Any,
    api_key: str,
    max_retries: int = 5,
) -> Any:
    refreshed = False
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            status = _extract_status_code(exc)
            if status == 401 and not refreshed:
                token = _obtain_token_with_retry(
                    authenticator, api_key, max_retries=max_retries, force_refresh=True
                )
                client.update_bearer_token(token.access_token)
                refreshed = True
                continue
            if status in (429, 500, 502, 503, 504) and attempt < max_retries:
                wait_s = _extract_retry_wait(exc, attempt)
                print(f"  HTTP {status} -- retrying in {wait_s:.1f}s...")
                time.sleep(wait_s)
                continue
            raise


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def _save_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def _extract_date_key(item: dict) -> str | None:
    for k in ("calendarDate", "date", "summaryDate", "statisticsStartDate"):
        val = item.get(k)
        if val:
            return str(val)[:10]
    dto = item.get("dailySleepDTO")
    if isinstance(dto, dict) and dto.get("calendarDate"):
        return str(dto["calendarDate"])[:10]
    return None


def _normalize_items(res: Any, dict_keys: tuple[str, ...] = ()) -> list[dict]:
    if isinstance(res, list):
        return [item for item in res if isinstance(item, dict)]
    if isinstance(res, dict):
        for k in dict_keys:
            val = res.get(k)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return []


def _fetch_chunked_endpoint(
    label: str,
    fetch_fn: Callable[[str, str], Any],
    normalize_fn: Callable[[Any], list[dict]],
    target_map: dict[str, dict],
    start_d: date,
    end_d: date,
    chunk_days: int,
    fallback_chunk_days: int | None,
    authenticator: Any,
    client: Any,
    api_key: str,
    pause_s: float,
    skip_on_400: bool = False,
) -> int:
    chunks = list(_iter_date_chunks(start_d, end_d, chunk_days=chunk_days))
    print(f"Pulling Garmin {label} ({len(chunks)} chunks @ up to {chunk_days}d)...")
    stored_count = 0

    for idx, (c_start, c_end) in enumerate(chunks, start=1):
        try:
            res = _call_with_retry(
                lambda s=c_start, e=c_end: fetch_fn(s, e),
                authenticator,
                client,
                api_key,
            )
            items = normalize_fn(res)
        except Exception as exc:
            status = _extract_status_code(exc)
            span_days = (date.fromisoformat(c_end) - date.fromisoformat(c_start)).days + 1
            if status == 400 and fallback_chunk_days and span_days > fallback_chunk_days:
                print(
                    f"  {label} {c_start}..{c_end} returned HTTP 400; "
                    f"retrying with {fallback_chunk_days}d sub-chunks..."
                )
                sub_items: list[dict] = []
                for s_start, s_end in _iter_date_chunks(
                    date.fromisoformat(c_start),
                    date.fromisoformat(c_end),
                    chunk_days=fallback_chunk_days,
                ):
                    try:
                        sub_res = _call_with_retry(
                            lambda ss=s_start, se=s_end: fetch_fn(ss, se),
                            authenticator,
                            client,
                            api_key,
                        )
                        sub_items.extend(normalize_fn(sub_res))
                    except Exception as sub_exc:
                        if skip_on_400 and _extract_status_code(sub_exc) == 400:
                            print(f"  Skipping {label} {s_start}..{s_end} (HTTP 400)")
                            continue
                        raise
                    time.sleep(pause_s)
                items = sub_items
            elif skip_on_400 and status == 400:
                print(f"  Skipping {label} {c_start}..{c_end} (HTTP 400)")
                continue
            else:
                raise

        for item in items:
            d_key = _extract_date_key(item)
            if d_key:
                target_map[d_key] = item
                stored_count += 1

        if idx == len(chunks) or idx % 10 == 0:
            print(f"  {label}: chunk {idx}/{len(chunks)} done ({len(target_map)} dates stored)")
        time.sleep(pause_s)

    return stored_count


def _pull_activities(
    client: Any,
    authenticator: Any,
    api_key: str,
    start_d: date,
    end_d: date,
    page_size: int = 100,
    pause_s: float = 0.7,
) -> list[dict]:
    fetched: list[dict] = []
    offset = 0
    while True:
        batch = _call_with_retry(
            lambda off=offset: client.search_activities(
                start=off,
                limit=page_size,
                start_date=start_d.isoformat(),
                end_date=end_d.isoformat(),
            ),
            authenticator,
            client,
            api_key,
        )
        if not batch:
            break
        if isinstance(batch, dict):
            batch = batch.get("activities") or batch.get("activityList") or []
        fetched.extend(batch)
        print(f"  Activities fetched: {len(fetched)} (offset={offset})")
        if len(batch) < page_size:
            break
        offset += page_size
        time.sleep(pause_s)
    return fetched


def _build_daily_payload(
    daily_summaries: dict[str, dict],
    steps_map: dict[str, dict],
    sleep_map: dict[str, dict],
    weight_map: dict[str, dict],
) -> dict:
    return {
        "synced_at": date.today().isoformat(),
        "daily_summaries": dict(sorted(daily_summaries.items())),
        "steps": dict(sorted(steps_map.items())),
        "sleep": dict(sorted(sleep_map.items())),
        "weight": dict(sorted(weight_map.items())),
    }


def _pull_daily_endpoints(
    client: Any,
    authenticator: Any,
    api_key: str,
    start_d: date,
    end_d: date,
    existing: dict,
    pause_s: float = 0.7,
    include_steps_fallback: bool = False,
    summaries_only: bool = False,
) -> dict:
    daily_summaries = dict(existing.get("daily_summaries", {}))
    steps_map = dict(existing.get("steps", {}))
    sleep_map = dict(existing.get("sleep", {}))
    weight_map = dict(existing.get("weight", {}))

    def _checkpoint() -> dict:
        payload = _build_daily_payload(daily_summaries, steps_map, sleep_map, weight_map)
        _save_json_atomic(DAILY_JSON, payload)
        return payload

    try:
        # 1. Daily summaries (steps + resting HR) -- 364d chunks, auto-fallback to 90d on HTTP 400
        _fetch_chunked_endpoint(
            label="daily summaries",
            fetch_fn=client.get_daily_summaries,
            normalize_fn=lambda r: _normalize_items(r, ("data", "dailySummaries", "summaries")),
            target_map=daily_summaries,
            start_d=start_d,
            end_d=end_d,
            chunk_days=364,
            fallback_chunk_days=90,
            authenticator=authenticator,
            client=client,
            api_key=api_key,
            pause_s=pause_s,
            skip_on_400=False,
        )
        _checkpoint()

        if summaries_only:
            return _checkpoint()

        # 2. Optional daily steps fallback -- only needed if daily_summaries lacks totalSteps
        if include_steps_fallback:
            _fetch_chunked_endpoint(
                label="daily steps fallback",
                fetch_fn=client.get_daily_steps,
                normalize_fn=lambda r: _normalize_items(r),
                target_map=steps_map,
                start_d=start_d,
                end_d=end_d,
                chunk_days=28,
                fallback_chunk_days=None,
                authenticator=authenticator,
                client=client,
                api_key=api_key,
                pause_s=pause_s,
                skip_on_400=True,
            )
            _checkpoint()

        # 3. Daily sleep summaries -- 28d chunks (safely inside 31d API cap)
        _fetch_chunked_endpoint(
            label="sleep summaries",
            fetch_fn=client.get_daily_sleep_summaries,
            normalize_fn=lambda r: _normalize_items(r, ("data", "dailySleepSummaries")),
            target_map=sleep_map,
            start_d=start_d,
            end_d=end_d,
            chunk_days=28,
            fallback_chunk_days=14,
            authenticator=authenticator,
            client=client,
            api_key=api_key,
            pause_s=pause_s,
            skip_on_400=True,
        )
        _checkpoint()

        # 4. Weight measurements -- 364d chunks, auto-fallback to 90d on HTTP 400
        _fetch_chunked_endpoint(
            label="weight measurements",
            fetch_fn=client.get_weight_measurements,
            normalize_fn=lambda r: _normalize_items(r, ("data", "dailyWeightSummaries", "dateWeightList")),
            target_map=weight_map,
            start_d=start_d,
            end_d=end_d,
            chunk_days=364,
            fallback_chunk_days=90,
            authenticator=authenticator,
            client=client,
            api_key=api_key,
            pause_s=pause_s,
            skip_on_400=True,
        )
    finally:
        # Always persist whatever chunks finished so progress is not lost on error/interrupt
        payload = _checkpoint()

    return payload


def sync_garmin(
    start_date: str | None = None,
    end_date: str | None = None,
    days: int | None = None,
    activities_only: bool = False,
    skip_activities: bool = False,
    summaries_only: bool = False,
    include_steps_fallback: bool = False,
    key_file: str | None = None,
    pause_s: float = 0.7,
) -> dict:
    load_dotenv_file()

    if activities_only and (skip_activities or summaries_only):
        raise ValueError("Cannot combine --activities-only with --skip-activities or --summaries-only.")
    if summaries_only:
        skip_activities = True

    try:
        from garmin_personal_api import (
            GarminPersonalApiClient,
            PersonalApiAuthenticator,
            resolve_api_key,
        )
    except ImportError as exc:
        raise RuntimeError(
            "garmin-connect-personal-api-python is not installed. "
            "Install it in Python 3.12+ with: pip install garmin-connect-personal-api-python"
        ) from exc

    end_d = date.fromisoformat(end_date) if end_date else date.today()
    if start_date:
        start_d = date.fromisoformat(start_date)
    elif days is not None:
        start_d = end_d - timedelta(days=days)
    else:
        start_d = date(2020, 1, 1)

    api_key = resolve_api_key(key_file=key_file) if key_file else resolve_api_key()

    existing_acts = _load_json(ACTIVITIES_JSON, [])
    activities_total = len(existing_acts)
    activities_fetched = 0
    daily_days = 0

    with PersonalApiAuthenticator() as authenticator:
        token = _obtain_token_with_retry(authenticator, api_key)
        with GarminPersonalApiClient(token.access_token) as client:
            if not skip_activities:
                print(f"Syncing Garmin activities from {start_d} to {end_d}...")
                new_acts = _pull_activities(
                    client, authenticator, api_key, start_d, end_d, pause_s=pause_s
                )
                activities_fetched = len(new_acts)

                merged_by_id: dict[str, dict] = {}
                for a in existing_acts:
                    aid = str(a.get("activityId") or a.get("id") or "")
                    if aid:
                        merged_by_id[aid] = a
                for a in new_acts:
                    aid = str(a.get("activityId") or a.get("id") or "")
                    if aid:
                        merged_by_id[aid] = a

                merged_acts = sorted(
                    merged_by_id.values(),
                    key=lambda x: str(x.get("startTimeLocal") or x.get("startTimeGMT") or ""),
                )
                _save_json_atomic(ACTIVITIES_JSON, merged_acts)
                activities_total = len(merged_acts)
                print(f"Saved {activities_total} total activities to {ACTIVITIES_JSON}")
            else:
                print(f"Skipping activities sync (keeping {activities_total} existing records).")

            if not activities_only:
                existing_daily = _load_json(DAILY_JSON, {})
                daily_payload = _pull_daily_endpoints(
                    client,
                    authenticator,
                    api_key,
                    start_d,
                    end_d,
                    existing_daily,
                    pause_s=pause_s,
                    include_steps_fallback=include_steps_fallback,
                    summaries_only=summaries_only,
                )
                all_dates = (
                    set(daily_payload["daily_summaries"])
                    | set(daily_payload["steps"])
                    | set(daily_payload["sleep"])
                    | set(daily_payload["weight"])
                )
                daily_days = len(all_dates)
                print(
                    f"Saved {daily_days} total daily biometric dates to {DAILY_JSON} "
                    f"(summaries={len(daily_payload['daily_summaries'])}, "
                    f"steps_fallback={len(daily_payload['steps'])}, "
                    f"sleep={len(daily_payload['sleep'])}, "
                    f"weight={len(daily_payload['weight'])})"
                )

    return {
        "activities_total": activities_total,
        "activities_fetched": activities_fetched,
        "daily_dates_total": daily_days,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sync Garmin Connect Personal API data into data/raw/garmin/ as raw JSON."
    )
    parser.add_argument(
        "--start-date",
        help="Start date (YYYY-MM-DD). Defaults to 2020-01-01 for initial backfill unless --days is set.",
    )
    parser.add_argument(
        "--end-date",
        help="End date (YYYY-MM-DD). Defaults to today.",
    )
    parser.add_argument(
        "--days",
        type=int,
        help="Pull only the last N days for fast incremental syncs (e.g. --days 30).",
    )
    parser.add_argument(
        "--activities-only",
        action="store_true",
        help="Sync activities only and skip daily summaries, sleep, and weight.",
    )
    parser.add_argument(
        "--skip-activities",
        action="store_true",
        help="Skip activities sync and pull daily biometric endpoints only.",
    )
    parser.add_argument(
        "--summaries-only",
        action="store_true",
        help="Pull only daily summaries (steps + resting HR) and preserve existing activities, sleep, and weight.",
    )
    parser.add_argument(
        "--include-steps-fallback",
        action="store_true",
        help="Also pull the redundant daily steps endpoint (28d chunks, off by default).",
    )
    parser.add_argument(
        "--key-file",
        help="Optional explicit path to a Garmin Personal API key file.",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=0.7,
        help="Pause in seconds between API calls (default: 0.7 to stay under 100 req/min).",
    )
    args = parser.parse_args()
    sync_garmin(
        start_date=args.start_date,
        end_date=args.end_date,
        days=args.days,
        activities_only=args.activities_only,
        skip_activities=args.skip_activities,
        summaries_only=args.summaries_only,
        include_steps_fallback=args.include_steps_fallback,
        key_file=args.key_file,
        pause_s=args.pause,
    )


if __name__ == "__main__":
    main()
