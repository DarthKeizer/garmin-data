#!/usr/bin/env python3
"""Private, local-first Garmin dashboard and authenticated archive upload."""

from __future__ import annotations

import json
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from garmin_archive_import import import_archive

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / "static" / "dashboard.html"
DB_PATH = Path(os.environ.get("GARMIN_DB_PATH", "data/garmin.sqlite3"))
DATA_DIR = Path(os.environ.get("GARMIN_DATA_DIR", str(DB_PATH.parent)))
MAX_UPLOAD = 300_000_000

app = FastAPI(title="Garmin Data", docs_url=None, redoc_url=None)
LOGIN_PAGE = ROOT / "static" / "login.html"
SESSION_COOKIE = "garmin_session"
SESSION_SECONDS = 14 * 24 * 60 * 60
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_import_lock = threading.Lock()


def session_signature(expires: str) -> str:
    user = os.environ.get("GARMIN_DASHBOARD_USER", "")
    password = os.environ.get("GARMIN_DASHBOARD_PASSWORD", "")
    key = hashlib.sha256((user + "\0" + password).encode()).digest()
    return hmac.new(key, expires.encode(), hashlib.sha256).hexdigest()


def require_auth(request: Request) -> str:
    expected_user = os.environ.get("GARMIN_DASHBOARD_USER", "").strip()
    expected_password = os.environ.get("GARMIN_DASHBOARD_PASSWORD", "")
    if not expected_user or not expected_password:
        raise HTTPException(status_code=503, detail="Dashboard login is not configured on the server.")
    value = request.cookies.get(SESSION_COOKIE, "").split(".", 1)
    valid = False
    if len(value) == 2:
        expires, signature = value
        valid = expires.isdigit() and int(expires) > int(datetime.now(timezone.utc).timestamp()) and secrets.compare_digest(
            signature, session_signature(expires)
        )
    if not valid:
        raise HTTPException(status_code=401, detail="Log opnieuw in om je dashboard te bekijken.")
    return expected_user


def db_connect() -> sqlite3.Connection | None:
    if not DB_PATH.exists():
        return None
    connection = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def as_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def range_day(value: Any) -> str | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-":
        return text[:10]
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def row_json(row: sqlite3.Row) -> dict[str, Any]:
    try:
        value = json.loads(row["data_json"])
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def range_start(days: str, latest_date: str | None) -> str | None:
    if days == "all" or not latest_date:
        return None
    count = int(days)
    try:
        return (date.fromisoformat(latest_date) - timedelta(days=count - 1)).isoformat()
    except ValueError:
        return None


def activity_label(item: dict[str, Any]) -> str:
    for key in ("activityType", "sportType"):
        value = item.get(key)
        if isinstance(value, dict):
            for name in ("typeKey", "sportTypeKey", "typeName", "name", "typeId"):
                if value.get(name) not in (None, ""):
                    return str(value[name]).replace("_", " ").title()
        elif value not in (None, ""):
            return str(value).replace("_", " ").title()
    return "Activiteit"


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def build_health_intelligence(daily: list[dict[str, Any]]) -> dict[str, Any]:
    """Describe recent personal trends without diagnosing or inventing a health score."""
    if not daily:
        return {"window_days": 14, "findings": [], "message": "Nog geen dagelijkse metingen beschikbaar."}
    try:
        latest = date.fromisoformat(daily[-1]["date"])
    except (KeyError, ValueError):
        return {"window_days": 14, "findings": [], "message": "Er zijn nog niet genoeg datumgegevens."}

    current_start = latest - timedelta(days=13)
    previous_start = latest - timedelta(days=27)
    current_days = [row for row in daily if current_start <= date.fromisoformat(row["date"]) <= latest]
    previous_days = [row for row in daily if previous_start <= date.fromisoformat(row["date"]) < current_start]
    metrics = [
        ("sleep_hours", "Slaapduur", "uur", 0.35, "absolute"),
        ("sleep_score", "Slaapscore", "punten", 5.0, "absolute"),
        ("hrv_weekly", "HRV weekgemiddelde", "ms", 5.0, "percent"),
        ("resting_hr", "Rusthartslag", "bpm", 2.0, "absolute"),
        ("steps", "Stappen", "stappen", 10.0, "percent"),
        ("readiness", "Herstelgereedheid", "punten", 5.0, "absolute"),
        ("body_battery", "Body Battery", "punten", 10.0, "absolute"),
        ("vo2_max", "VO₂ max", "punten", 1.0, "absolute"),
    ]
    findings: list[dict[str, Any]] = []
    for field, label, unit, threshold, mode in metrics:
        current_values = [value for row in current_days if (value := as_number(row.get(field))) is not None]
        previous_values = [value for row in previous_days if (value := as_number(row.get(field))) is not None]
        if len(current_values) < 5 or len(previous_values) < 5:
            continue
        current_mean = mean(current_values)
        previous_mean = mean(previous_values)
        if current_mean is None or previous_mean is None:
            continue
        delta = current_mean - previous_mean
        percent = (delta / abs(previous_mean) * 100) if previous_mean else None
        magnitude = abs(percent) if mode == "percent" and percent is not None else abs(delta)
        if magnitude < threshold:
            continue
        findings.append({
            "field": field,
            "label": label,
            "unit": unit,
            "current": current_mean,
            "previous": previous_mean,
            "delta": delta,
            "change_percent": percent,
            "current_samples": len(current_values),
            "previous_samples": len(previous_values),
            "direction": "toegenomen" if delta > 0 else "afgenomen",
            "magnitude": magnitude / threshold,
        })
    findings.sort(key=lambda item: item["magnitude"], reverse=True)
    return {
        "window_days": 14,
        "from": previous_start.isoformat(),
        "to": latest.isoformat(),
        "current_from": current_start.isoformat(),
        "current_to": latest.isoformat(),
        "findings": findings,
        "message": None if findings else "Geen duidelijke verandering gevonden in de meetvelden met genoeg gegevens.",
        "note": "Persoonlijke trendvergelijking, geen diagnose. Een stijging is niet automatisch beter of slechter. Per periode zijn minimaal vijf meetdagen nodig.",
    }


def build_long_term_intelligence(daily: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare 90-day and year-over-year personal trends when coverage is sufficient."""
    if not daily:
        return {"periods": [], "message": "Nog geen dagelijkse metingen beschikbaar."}
    try:
        dated = [(date.fromisoformat(row["date"]), row) for row in daily if row.get("date")]
    except (KeyError, ValueError):
        return {"periods": [], "message": "Er zijn nog niet genoeg datumgegevens."}
    if not dated:
        return {"periods": [], "message": "Er zijn nog niet genoeg datumgegevens."}

    dated.sort(key=lambda pair: pair[0])
    latest = dated[-1][0]
    earliest = dated[0][0]
    metrics = [
        ("sleep_hours", "Slaapduur", "uur", 0.35, "absolute"),
        ("sleep_score", "Slaapscore", "punten", 5.0, "absolute"),
        ("hrv_weekly", "HRV weekgemiddelde", "ms", 5.0, "percent"),
        ("resting_hr", "Rusthartslag", "bpm", 2.0, "absolute"),
        ("steps", "Stappen", "stappen", 10.0, "percent"),
        ("readiness", "Herstelgereedheid", "punten", 5.0, "absolute"),
        ("body_battery", "Body Battery", "punten", 10.0, "absolute"),
        ("vo2_max", "VO₂ max", "punten", 1.0, "absolute"),
    ]
    periods: list[dict[str, Any]] = []
    for window_days, min_samples, label in ((90, 20, "90 dagen"), (365, 90, "1 jaar")):
        current_start = latest - timedelta(days=window_days - 1)
        previous_start = latest - timedelta(days=2 * window_days - 1)
        if earliest > previous_start:
            needed_days = window_days * 2
            periods.append({
                "window_days": window_days,
                "label": label,
                "available": False,
                "message": (
                    f"Voor {label.lower()} tegenover de periode ervoor is minimaal "
                    f"{needed_days} dagen historie nodig."
                ),
            })
            continue

        current_days = [row for day_date, row in dated if current_start <= day_date <= latest]
        previous_days = [row for day_date, row in dated if previous_start <= day_date < current_start]
        findings: list[dict[str, Any]] = []
        for field, metric_label, unit, threshold, mode in metrics:
            current_values = [value for row in current_days if (value := as_number(row.get(field))) is not None]
            previous_values = [value for row in previous_days if (value := as_number(row.get(field))) is not None]
            if len(current_values) < min_samples or len(previous_values) < min_samples:
                continue
            current_mean = mean(current_values)
            previous_mean = mean(previous_values)
            if current_mean is None or previous_mean is None:
                continue
            delta = current_mean - previous_mean
            percent = (delta / abs(previous_mean) * 100) if previous_mean else None
            magnitude = abs(percent) if mode == "percent" and percent is not None else abs(delta)
            if magnitude < threshold:
                continue
            findings.append({
                "field": field,
                "label": metric_label,
                "unit": unit,
                "current": current_mean,
                "previous": previous_mean,
                "delta": delta,
                "change_percent": percent,
                "current_samples": len(current_values),
                "previous_samples": len(previous_values),
                "direction": "toegenomen" if delta > 0 else "afgenomen",
                "magnitude": magnitude / threshold,
            })
        findings.sort(key=lambda item: item["magnitude"], reverse=True)
        periods.append({
            "window_days": window_days,
            "label": label,
            "available": True,
            "current_from": current_start.isoformat(),
            "current_to": latest.isoformat(),
            "previous_from": previous_start.isoformat(),
            "previous_to": (current_start - timedelta(days=1)).isoformat(),
            "findings": findings,
            "message": None if findings else "Geen duidelijke verandering gevonden met genoeg meetdagen.",
            "minimum_samples": min_samples,
        })
    return {
        "periods": periods,
        "note": "Langetermijnvergelijking van persoonlijke gegevens, geen diagnose. Voor jaar-op-jaar zijn twee jaar aan historie nodig. Nieuwe ZIP-exports kunnen de beschikbare historie aanvullen.",
    }



def build_activity_guidance(
    daily: list[dict[str, Any]],
    activity_daily: list[dict[str, Any]],
) -> dict[str, Any]:
    """Summarize weekly intensity and activity duration without conflating them."""
    dates: list[date] = []
    for row in daily:
        try:
            dates.append(date.fromisoformat(row["date"]))
        except (KeyError, TypeError, ValueError):
            continue
    for row in activity_daily:
        try:
            dates.append(date.fromisoformat(row["date"]))
        except (KeyError, TypeError, ValueError):
            continue
    if not dates:
        return {
            "weeks": [], "current_week": None,
            "guideline_moderate_minutes": 150, "guideline_vigorous_minutes": 75,
            "message": "Nog geen weekgegevens beschikbaar.",
        }

    latest = max(dates)
    groups: dict[str, dict[str, Any]] = {}

    def week_for(day_date: date) -> dict[str, Any]:
        week_start = (day_date - timedelta(days=day_date.weekday())).isoformat()
        return groups.setdefault(week_start, {
            "week_start": week_start, "moderate_minutes": 0.0, "vigorous_minutes": 0.0,
            "equivalent_moderate_minutes": 0.0, "intensity_days": 0,
            "activity_count": 0, "training_minutes": 0.0, "running_km": 0.0,
            "activity_days": 0,
        })

    for row in daily:
        try:
            day_date = date.fromisoformat(row["date"])
        except (KeyError, TypeError, ValueError):
            continue
        moderate = as_number(row.get("moderate_minutes"))
        vigorous = as_number(row.get("vigorous_minutes"))
        if moderate is None and vigorous is None:
            continue
        week = week_for(day_date)
        moderate_value = moderate or 0.0
        vigorous_value = vigorous or 0.0
        week["moderate_minutes"] += moderate_value
        week["vigorous_minutes"] += vigorous_value
        week["equivalent_moderate_minutes"] += moderate_value + 2 * vigorous_value
        week["intensity_days"] += 1

    for row in activity_daily:
        try:
            day_date = date.fromisoformat(row["date"])
        except (KeyError, TypeError, ValueError):
            continue
        week = week_for(day_date)
        week["activity_count"] += int(as_number(row.get("activity_count")) or 0)
        week["training_minutes"] += (as_number(row.get("training_seconds")) or 0) / 60
        week["running_km"] += (as_number(row.get("running_m")) or 0) / 1000
        week["activity_days"] += 1

    weeks = [groups[key] for key in sorted(groups)]
    current_week_start = (latest - timedelta(days=latest.weekday())).isoformat()
    current_week = next((week for week in weeks if week["week_start"] == current_week_start), None)
    if current_week is not None:
        current_week["through_date"] = latest.isoformat()
        current_week["elapsed_days"] = latest.weekday() + 1
    has_intensity = bool(current_week and current_week["intensity_days"])
    return {
        "weeks": weeks[-52:],
        "current_week": current_week,
        "intensity_available": has_intensity,
        "guideline_moderate_minutes": 150,
        "guideline_vigorous_minutes": 75,
        "message": None if current_week else "Voor deze week zijn nog geen activiteiten of minuten aangeleverd.",
        "note": (
            "Volwassenenrichtlijn als referentie; matige minuten + 2× intensieve minuten. "
            "Horlogedata is een schatting en geen medische beoordeling."
            if has_intensity else
            "Garmin heeft deze week geen intensiteitsminuten aangeleverd; activiteitstijd wordt apart getoond."
        ),
    }


def dashboard_data(days: str = "30") -> dict[str, Any]:
    if days not in {"30", "90", "365", "all"}:
        raise HTTPException(status_code=400, detail="Choose 30, 90, 365 or all days.")
    connection = db_connect()
    if connection is None:
        return {"available": False, "days": days, "message": "Importeer eerst je Garmin-export ZIP."}
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "garmin_records" in tables:
            date_bounds = connection.execute(
                "SELECT MIN(record_date), MAX(record_date), MAX(imported_at) FROM garmin_records WHERE record_date IS NOT NULL"
            ).fetchone()
            first_date, last_date, last_import = date_bounds
        else:
            first_date = last_date = last_import = None
        api_rows: list[tuple[str, dict[str, Any]]] = []
        if "api_snapshots" in tables:
            for snapshot in connection.execute("SELECT dataset, data_json FROM api_snapshots"):
                try:
                    payload = json.loads(snapshot["data_json"])
                except (json.JSONDecodeError, TypeError):
                    continue
                if isinstance(payload, dict):
                    has_date = any(range_day(payload.get(key)) for key in ("calendarDate", "startTimeLocal", "startTimeGmt", "date", "summaryDate"))
                    rows = [payload] if has_date else next(
                        (value for value in payload.values() if isinstance(value, list) and value and isinstance(value[0], dict)),
                        [payload],
                    )
                elif isinstance(payload, list):
                    rows = payload
                else:
                    rows = []
                for item in rows:
                    if not isinstance(item, dict):
                        continue
                    date_value = next((iso for key in ("calendarDate", "startTimeLocal", "startTimeGmt", "date", "summaryDate")
                                       if (iso := range_day(item.get(key)))), None)
                    if date_value:
                        api_rows.append((snapshot["dataset"], {**item, "_dashboard_date": date_value}))
        api_dates = [item.get("_dashboard_date") for _, item in api_rows if item.get("_dashboard_date")]
        if api_dates:
            first_date = min([d for d in (first_date, *api_dates) if d])
            last_date = max([d for d in (last_date, *api_dates) if d])
        start = range_start(days, last_date)
        query = "SELECT dataset, record_date, data_json FROM garmin_records" if "garmin_records" in tables else None
        args: tuple[Any, ...] = ()
        if start and query:
            query += " WHERE record_date >= ?"
            args = (start,)
        if query:
            query += " ORDER BY record_date"
        records: dict[str, list[tuple[str | None, dict[str, Any]]]] = {}
        if query:
            for row in connection.execute(query, args):
                records.setdefault(row["dataset"], []).append((row["record_date"], row_json(row)))
        fit_types: list[dict[str, Any]] = []
        if "fit_samples" in tables:
            fit_types = [
                {"type": row[0], "count": row[1]}
                for row in connection.execute(
                    "SELECT message_type, COUNT(*) FROM fit_samples GROUP BY message_type ORDER BY COUNT(*) DESC"
                )
            ]
    finally:
        connection.close()

    api_dataset_names = {
        "daily_summaries": "daily_summary", "sleep_summaries": "sleep", "activities": "activities",
        "vo2_max": "vo2_max", "hrv_summaries": "readiness", "steps": "daily_summary",
        "stress": "daily_summary", "body_battery": "daily_summary",
    }
    api_seen: set[tuple[str, str, str]] = set()
    for api_name, item in api_rows:
        target_dataset = api_dataset_names.get(api_name)
        record_date = item.get("_dashboard_date")
        if not target_dataset or not record_date or (start and record_date < start):
            continue
        item = {key: value for key, value in item.items() if key != "_dashboard_date"}
        if api_name == "steps" and item.get("totalSteps") is None:
            item["totalSteps"] = item.get("steps") or item.get("stepCount")
        elif api_name == "stress" and item.get("allDayStress") is None:
            item["allDayStress"] = item.get("overallStressLevel") or item.get("averageStressLevel")
        if api_name == "daily_summaries" and isinstance(item.get("bodyBattery"), dict):
            item["bodyBattery"] = as_number(item["bodyBattery"].get("latestValue"))
        if api_name in {"body_battery", "daily_summaries"} and item.get("bodyBattery") is None:
            samples = item.get("bodyBatteryValuesArray")
            latest_level = None
            if isinstance(samples, list):
                latest_level = next(
                    (value for sample in reversed(samples)
                     if isinstance(sample, (list, tuple)) and len(sample) > 1
                     if (value := as_number(sample[1])) is not None),
                    None,
                )
            item["bodyBattery"] = latest_level
            if item["bodyBattery"] is None:
                item["bodyBattery"] = as_number(item.get("bodyBatteryMostRecentValue"))
        elif api_name == "hrv_summaries" and item.get("hrvWeeklyAverage") is None:
            item["hrvWeeklyAverage"] = item.get("weeklyAverage") or item.get("lastNightAvg")
        unique_id = str(item.get("activityId") or item.get("calendarDate") or item.get("date") or json.dumps(item, sort_keys=True, default=str))
        identity = (target_dataset, record_date, unique_id)
        if identity in api_seen:
            continue
        api_seen.add(identity)
        records.setdefault(target_dataset, []).append((record_date, item))

    daily: dict[str, dict[str, Any]] = {}

    def day(date_text: str | None) -> dict[str, Any] | None:
        if not date_text:
            return None
        return daily.setdefault(date_text, {"date": date_text})

    for record_date, item in records.get("daily_summary", []):
        target = day(record_date or item.get("calendarDate"))
        if target is None:
            continue
        fields = {
            "steps": "totalSteps", "distance_m": "totalDistanceMeters", "active_calories": "activeKilocalories",
            "resting_hr": "restingHeartRate", "stress": "allDayStress", "body_battery": "bodyBattery",
            "respiration": "respiration", "hydration_ml": "hydration", "active_seconds": "activeSeconds",
            "moderate_minutes": "moderateIntensityMinutes", "vigorous_minutes": "vigorousIntensityMinutes",
            "floors": "floorsAscendedInMeters",
        }
        for dest, key in fields.items():
            value = as_number(item.get(key))
            if value is not None:
                target[dest] = value

    health_series: dict[str, list[dict[str, Any]]] = {}
    for record_date, item in records.get("health_status", []):
        current_date = record_date or item.get("calendarDate")
        for metric in item.get("metrics", []) if isinstance(item.get("metrics"), list) else []:
            if not isinstance(metric, dict):
                continue
            label = str(metric.get("type", "Metric")).replace("_", " ").title()
            value = as_number(metric.get("value"))
            target = day(current_date)
            if target is not None and value is not None:
                key = label.lower().replace(" ", "_")
                target[key] = value
                health_series.setdefault(label, []).append({"date": current_date, "value": value})

    for record_date, item in records.get("sleep", []):
        target = day(record_date or item.get("calendarDate"))
        if target is None:
            continue
        asleep_seconds = next(
            (value for key in ("sleepTimeSeconds", "totalSleepSeconds", "sleepingSeconds")
             if (value := as_number(item.get(key))) is not None and value > 0),
            None,
        )
        if asleep_seconds is None:
            asleep_seconds = sum(
                as_number(item.get(key)) or 0
                for key in ("deepSleepSeconds", "lightSleepSeconds", "remSleepSeconds")
            )
        if asleep_seconds > 0:
            target["sleep_hours"] = asleep_seconds / 3600
        target["deep_hours"] = (as_number(item.get("deepSleepSeconds")) or 0) / 3600
        target["light_hours"] = (as_number(item.get("lightSleepSeconds")) or 0) / 3600
        target["rem_hours"] = (as_number(item.get("remSleepSeconds")) or 0) / 3600
        target["sleep_stress"] = as_number(item.get("avgSleepStress"))
        target["sleep_respiration"] = as_number(item.get("averageRespiration"))
        target["awake_count"] = as_number(item.get("awakeCount"))
        scores = item.get("sleepScores") if isinstance(item.get("sleepScores"), dict) else {}
        target["sleep_score"] = as_number(scores.get("overallScore"))

    for dataset, fields in {
        "readiness": {"readiness": "score", "readiness_level": "level", "hrv_weekly": "hrvWeeklyAverage", "recovery_hours": "recoveryTime", "acute_load": "acuteLoad"},
        "training_load": {"acute_training_load": "dailyTrainingLoadAcute", "chronic_training_load": "dailyTrainingLoadChronic", "load_ratio": "dailyAcuteChronicWorkloadRatio"},
        "training_status": {"training_status": "trainingStatus", "fitness_trend": "fitnessLevelTrend"},
        "vo2_max": {"vo2_max": "vo2MaxValue"},
        "endurance_score": {"endurance_score": "overallScore"},
        "hill_score": {"hill_score": "overallScore"},
        "running_tolerance": {"running_tolerance": "acuteTolerance"},
    }.items():
        for record_date, item in records.get(dataset, []):
            target = day(record_date or item.get("calendarDate"))
            if target is None:
                continue
            for dest, key in fields.items():
                value = as_number(item.get(key))
                if value is not None:
                    target[dest] = value
                elif item.get(key) not in (None, ""):
                    target[dest] = item[key]

    all_days = [daily[key] for key in sorted(daily)]
    activities = []
    seen_activities: set[str] = set()
    for record_date, item in records.get("activities", []):
        current_date = record_date or item.get("startTimeLocal") or item.get("startTimeGmt")
        if current_date and start and str(current_date)[:10] < start:
            continue
        activity_key = str(item.get("activityId") or item.get("uuidMsb") or f"{current_date}|{item.get('name')}|{item.get('duration')}")
        if activity_key in seen_activities:
            continue
        seen_activities.add(activity_key)
        activities.append({
            "date": str(current_date)[:10] if current_date else "",
            "name": str(item.get("name") or activity_label(item)),
            "type": activity_label(item),
            "duration_s": as_number(item.get("duration") or item.get("elapsedDuration")),
            "distance_m": as_number(item.get("distance")),
            "calories": as_number(item.get("calories")),
            "avg_hr": next((value for key in ("avgHr", "averageHR", "averageHr", "averageHeartRate", "avgHeartRate", "avg_heart_rate") if (value := as_number(item.get(key))) is not None), None),
            "training_load": as_number(item.get("activityTrainingLoad")),
            "aerobic_effect": as_number(item.get("aerobicTrainingEffect")),
        })
    activities.sort(key=lambda activity: activity["date"], reverse=True)

    activity_daily: dict[str, dict[str, Any]] = {}
    for activity in activities:
        activity_date = activity["date"]
        if not activity_date:
            continue
        totals = activity_daily.setdefault(activity_date, {
            "date": activity_date, "activity_count": 0, "running_m": 0.0, "training_seconds": 0.0
        })
        totals["activity_count"] += 1
        totals["training_seconds"] += activity["duration_s"] or 0
        if "run" in activity["type"].lower() or "lopen" in activity["type"].lower():
            totals["running_m"] += activity["distance_m"] or 0

    by_type: dict[str, int] = {}
    for activity in activities:
        by_type[activity["type"]] = by_type.get(activity["type"], 0) + 1

    def values(field: str) -> list[float]:
        return [v for item in all_days if (v := as_number(item.get(field))) is not None]

    def latest_metric(field: str) -> tuple[float | None, str | None]:
        for item in reversed(all_days):
            value = as_number(item.get(field))
            if value is not None:
                return value, item.get("date")
        return None, None

    readiness_value, readiness_date = latest_metric("readiness")
    steps_value, steps_date = latest_metric("steps")
    battery_value, battery_date = latest_metric("body_battery")
    sleep_values = values("sleep_hours")
    hrv_values = values("hrv_weekly")
    running_distance = sum(
        (activity["distance_m"] or 0) for activity in activities
        if "run" in activity["type"].lower() or "lopen" in activity["type"].lower()
    )
    training_minutes = sum((activity["duration_s"] or 0) for activity in activities) / 60
    available_range = {"from": first_date or (all_days[0]["date"] if all_days else None),
                       "to": last_date or (all_days[-1]["date"] if all_days else None), "imported_at": last_import}

    return {
        "available": bool(records),
        "days": days,
        "range": available_range,
        "kpis": {
            "activities": len(activities),
            "running_km": running_distance / 1000 if running_distance else None,
            "training_hours": training_minutes / 60 if training_minutes else None,
            "avg_sleep_hours": mean(sleep_values),
            "sleep_days": len(sleep_values),
            "avg_hrv": mean(hrv_values),
            "hrv_days": len(hrv_values),
            "readiness": readiness_value,
            "readiness_date": readiness_date,
            "steps": steps_value,
            "steps_date": steps_date,
            "body_battery": battery_value,
            "body_battery_date": battery_date,
        },
        "daily": all_days,
        "activity_daily": [activity_daily[key] for key in sorted(activity_daily)],
        "health_series": health_series,
        "health_intelligence": build_health_intelligence(all_days),
        "long_term_intelligence": build_long_term_intelligence(all_days),
        "activity_guidance": build_activity_guidance(all_days, [activity_daily[key] for key in sorted(activity_daily)]),
        "activities": activities[:30],
        "activity_types": by_type,
        "coverage": {key: len(value) for key, value in records.items()},
        "fit_types": fit_types,
    }


def run_import(job_id: str, upload_path: Path) -> None:
    with _import_lock:
        with _jobs_lock:
            _jobs[job_id]["status"] = "running"
            _jobs[job_id]["started_at"] = datetime.now(timezone.utc).isoformat()
        try:
            def progress(state: dict[str, int]) -> None:
                with _jobs_lock:
                    _jobs[job_id]["progress"] = state

            result = import_archive(upload_path, DB_PATH, progress)
            with _jobs_lock:
                _jobs[job_id].update({"status": "completed", "result": result})
        except Exception as error:
            with _jobs_lock:
                _jobs[job_id].update({"status": "failed", "error": str(error)[:300]})
        finally:
            upload_path.unlink(missing_ok=True)
            with _jobs_lock:
                _jobs[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    try:
        require_auth(request)
    except HTTPException:
        return RedirectResponse("/login", status_code=303)
    try:
        body = PAGE.read_text(encoding="utf-8")
    except OSError as error:
        raise HTTPException(status_code=500, detail="Dashboard page could not be loaded.") from error
    return HTMLResponse(body, headers={"Cache-Control": "no-store"})


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    try:
        require_auth(request)
        return RedirectResponse("/", status_code=303)
    except HTTPException:
        try:
            return HTMLResponse(LOGIN_PAGE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})
        except OSError as error:
            raise HTTPException(status_code=500, detail="Loginpagina kon niet worden geladen.") from error


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)) -> RedirectResponse:
    expected_user = os.environ.get("GARMIN_DASHBOARD_USER", "").strip()
    expected_password = os.environ.get("GARMIN_DASHBOARD_PASSWORD", "")
    if not expected_user or not expected_password:
        raise HTTPException(status_code=503, detail="Dashboardlogin is niet ingesteld op de server.")
    valid = secrets.compare_digest(username, expected_user) and secrets.compare_digest(password, expected_password)
    if not valid:
        return RedirectResponse("/login?fout=1", status_code=303)
    expires = str(int(datetime.now(timezone.utc).timestamp()) + SESSION_SECONDS)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        SESSION_COOKIE, f"{expires}.{session_signature(expires)}", max_age=SESSION_SECONDS,
        httponly=True, secure=request.url.scheme == "https", samesite="lax", path="/",
    )
    return response


@app.post("/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/api/dashboard")
def api_dashboard(days: str = "30", _: str = Depends(require_auth)) -> JSONResponse:
    return JSONResponse(dashboard_data(days), headers={"Cache-Control": "no-store"})


@app.post("/api/import", status_code=202)
async def upload_export(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    _: str = Depends(require_auth),
) -> dict[str, str]:
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=415, detail="Choose a Garmin Connect ZIP export.")
    inbox = DATA_DIR / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    try:
        inbox.chmod(0o700)
    except OSError:
        pass
    job_id = uuid.uuid4().hex
    upload_path = inbox / f"import-{job_id}.zip"
    total = 0
    try:
        with upload_path.open("xb") as output:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPLOAD:
                    raise HTTPException(status_code=413, detail="ZIP exports must be smaller than 300 MB.")
                output.write(chunk)
    except HTTPException:
        upload_path.unlink(missing_ok=True)
        raise
    except OSError as error:
        upload_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Could not save the upload on the server.") from error
    finally:
        await file.close()
    with upload_path.open("rb") as uploaded:
        is_zip = uploaded.read(2) == b"PK"
    if total < 4 or not is_zip:
        upload_path.unlink(missing_ok=True)
        raise HTTPException(status_code=415, detail="The uploaded file does not look like a ZIP archive.")
    with _jobs_lock:
        _jobs[job_id] = {"id": job_id, "status": "queued", "filename": "Garmin export ZIP", "uploaded_bytes": total}
    background_tasks.add_task(run_import, job_id, upload_path)
    return {"id": job_id, "status": "queued"}


@app.get("/api/import/{job_id}")
def import_status(job_id: str, _: str = Depends(require_auth)) -> dict[str, Any]:
    with _jobs_lock:
        job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found.")
    return dict(job)


