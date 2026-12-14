#!/usr/bin/env python3
"""Import useful Garmin export summaries and FIT measurements into local SQLite."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sqlite3
import sys
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

DEFAULT_DB = Path("data/garmin.sqlite3")
MAX_ARCHIVE_BYTES = 1_000_000_000
MAX_MEMBER_BYTES = 80_000_000
MAX_ENTRIES = 100_000
MAX_NESTING = 3

JSON_DATASETS = (
    ("summarizedactivities", "activities"),
    ("udSfile".lower(), "daily_summary"),
    ("healthstatusdata", "health_status"),
    ("sleepdata", "sleep"),
    ("trainingreadinessdto", "readiness"),
    ("metricsacutetrainingload", "training_load"),
    ("traininghistory", "training_status"),
    ("metricsmaxmetdata", "vo2_max"),
    ("fitnessagedata", "fitness_age"),
    ("endurancescore", "endurance_score"),
    ("hillscore", "hill_score"),
    ("runningtolerancehistory", "running_tolerance_history"),
    ("runningtolerance", "running_tolerance"),
    ("cyclingability", "cycling_ability"),
    ("runracepredictions", "race_predictions"),
    ("hydrationlogfile", "hydration"),
    ("nutritionlogs", "nutrition"),
)

FIELDS: dict[str, set[str]] = {
    "activities": {
        "activityId", "uuidMsb", "uuidLsb", "name", "activityType", "sportType",
        "beginTimestamp", "startTimeGmt", "startTimeLocal", "duration", "elapsedDuration",
        "movingDuration", "distance", "calories", "avgHr", "maxHr", "minHr", "steps",
        "elevationGain", "elevationLoss", "aerobicTrainingEffect", "anaerobicTrainingEffect",
        "activityTrainingLoad", "trainingEffectLabel", "lapCount", "activeSets", "totalSets",
        "totalReps", "moderateIntensityMinutes", "vigorousIntensityMinutes", "differenceBodyBattery",
        "vO2MaxValue", "avgSpeed", "avgPower", "maxPower", "normPower", "avgRunCadence",
        "avgStrideLength", "avgGroundContactTime", "avgVerticalOscillation", "avgVerticalRatio",
        "avgFractionalCadence", "maxFractionalCadence", "maxRunCadence", "hrTimeInZone_0",
        "hrTimeInZone_1", "hrTimeInZone_2", "hrTimeInZone_3", "hrTimeInZone_4",
        "hrTimeInZone_5", "hrTimeInZone_6", "powerTimeInZone_0", "powerTimeInZone_1",
        "powerTimeInZone_2", "powerTimeInZone_3", "powerTimeInZone_4", "powerTimeInZone_5",
    },
    "daily_summary": {
        "calendarDate", "durationInMilliseconds", "totalKilocalories", "activeKilocalories",
        "bmrKilocalories", "wellnessKilocalories", "consumedKilocalories", "remainingKilocalories",
        "totalSteps", "dailyStepGoal", "totalDistanceMeters", "wellnessDistanceMeters",
        "highlyActiveSeconds", "activeSeconds", "moderateIntensityMinutes", "vigorousIntensityMinutes",
        "floorsAscendedInMeters", "floorsDescendedInMeters", "minHeartRate", "maxHeartRate",
        "restingHeartRate", "currentDayRestingHeartRate", "allDayStress", "bodyBattery", "respiration",
        "hydration", "averageMonitoringEnvironmentAltitude", "isVigorousDay",
    },
    "health_status": {"calendarDate", "metrics", "outliersCount"},
    "sleep": {
        "calendarDate", "sleepStartTimestampGMT", "sleepEndTimestampGMT", "deepSleepSeconds",
        "lightSleepSeconds", "remSleepSeconds", "sleepTimeSeconds", "totalSleepSeconds", "sleepingSeconds",
        "awakeSleepSeconds", "unmeasurableSeconds",
        "averageRespiration", "lowestRespiration", "highestRespiration", "avgSleepStress",
        "awakeCount", "restlessMomentCount", "sleepScores", "sleepNeedDTO", "sleepAlignmentDto",
    },
    "readiness": {
        "calendarDate", "score", "level", "sleepScore", "hrvWeeklyAverage", "acuteLoad", "recoveryTime",
        "sleepScoreFactorPercent", "recoveryTimeFactorPercent", "acwrFactorPercent",
        "stressHistoryFactorPercent", "hrvFactorPercent", "sleepHistoryFactorPercent", "validSleep",
    },
    "training_load": {
        "calendarDate", "acwrPercent", "acwrStatus", "dailyTrainingLoadAcute",
        "dailyTrainingLoadChronic", "dailyAcuteChronicWorkloadRatio",
    },
    "training_status": {"calendarDate", "trainingStatus", "fitnessLevelTrend"},
    "vo2_max": {"calendarDate", "sport", "subSport", "vo2MaxValue", "maxMet", "maxMetCategory"},
    "fitness_age": {
        "asOfDateGmt", "currentBioAge", "healthyActiveBioAge", "healthyAllBioAge",
        "healthyBmiFatBioAge", "biometricVo2Max", "totalVigorousDays", "totalVigorousIMs",
    },
    "endurance_score": {"calendarDate", "overallScore", "classification", "feedbackPhrase"},
    "hill_score": {"calendarDate", "strengthScore", "enduranceScore", "overallScore"},
    "running_tolerance_history": {"calendarDate", "totalImpactLoad", "totalDistance", "tolerance", "weekIndex"},
    "running_tolerance": {"calendarDate", "acuteImpactLoad", "acuteDistance", "acuteTolerance"},
    "cycling_ability": {"calendarDate", "aerobicEndurance", "aerobicCapacity", "anaerobicCapacity"},
    "race_predictions": {"calendarDate", "raceTime5K", "raceTime10K", "raceTimeHalf", "raceTimeMarathon"},
    "hydration": {"calendarDate", "timestampLocal", "hydrationSource", "valueInML", "estimatedSweatLossInML", "duration"},
    "nutrition": {"calendarDate", "mfpCalorie"},
}

FIT_FIELDS = {
    "timestamp", "start_time", "start_time_local", "time_created", "elapsed_time", "timer_time",
    "total_timer_time", "duration", "distance", "total_distance", "heart_rate", "avg_heart_rate",
    "max_heart_rate", "min_heart_rate", "resting_heart_rate", "hrv", "value", "sleep_level",
    "temperature", "skin_temp", "respiration_rate", "spo2", "stress_level", "body_battery",
    "steps", "total_steps", "calories", "total_calories", "active_calories", "intensity",
    "activity_type", "sport", "event", "deep_sleep_seconds", "light_sleep_seconds", "rem_sleep_seconds",
}


class ImportLimits:
    def __init__(self) -> None:
        self.bytes_read = 0
        self.entries = 0
        self.json_records = 0
        self.fit_files = 0
        self.fit_messages = 0
        self.fit_errors = 0


def json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    if hasattr(value, "item"):
        return value.item()
    return str(value)


def iso_day(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        number = int(value)
        try:
            seconds = number / 1000 if number > 10_000_000_000 else number
            if seconds > 1_000_000_000:
                return datetime.fromtimestamp(seconds, tz=timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if len(text) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def record_date(dataset: str, item: dict[str, Any]) -> str | None:
    candidates = (
        "calendarDate", "asOfDateGmt", "startTimeLocal", "startTimeGmt", "beginTimestamp",
        "timestampLocal", "timestampGMT", "timestampGmt", "timestamp",
    )
    for key in candidates:
        value = iso_day(item.get(key))
        if value:
            return value
    return None


def dataset_for(path: str) -> str | None:
    name = Path(path).name.lower()
    for marker, dataset in JSON_DATASETS:
        if marker.lower() in name:
            return dataset
    return None


def safe_nested(value: Any) -> Any:
    """Keep useful nested metric details while dropping identity and location fields."""
    if isinstance(value, dict):
        return {
            str(key): safe_nested(item)
            for key, item in value.items()
            if str(key).lower() not in {
                "userprofilepk", "userprofileid", "userid", "deviceid", "email", "emailaddress",
                "position_lat", "position_long", "latitude", "longitude", "startlatitude",
                "startlongitude", "endlatitude", "endlongitude", "locationname", "geopoints",
            }
        }
    if isinstance(value, list):
        return [safe_nested(item) for item in value]
    return value


def sanitize_record(dataset: str, item: dict[str, Any]) -> dict[str, Any]:
    keep = FIELDS.get(dataset, set())
    result = {key: safe_nested(value) for key, value in item.items() if key in keep}
    if dataset == "activities":
        for key in ("activityType", "sportType"):
            value = item.get(key)
            if isinstance(value, dict):
                result[key] = {
                    subkey: safe_nested(subvalue)
                    for subkey, subvalue in value.items()
                    if subkey.lower() not in {"userprofileid", "deviceid", "email"}
                }
    return result


def stable_key(dataset: str, item: dict[str, Any], date_value: str | None, serialized: str) -> str:
    if dataset == "activities":
        return str(item.get("activityId") or f"{item.get('uuidMsb', '')}-{item.get('uuidLsb', '')}")
    for key in ("uuid", "calendarDate", "asOfDateGmt", "timestampLocal", "timestampGMT", "timestampGmt", "timestamp"):
        value = item.get(key)
        if value not in (None, ""):
            return str(value)
    return date_value or hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def create_schema(db: sqlite3.Connection) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS garmin_records (
            dataset TEXT NOT NULL,
            record_key TEXT NOT NULL,
            record_date TEXT,
            data_json TEXT NOT NULL,
            source_kind TEXT NOT NULL DEFAULT 'archive',
            imported_at TEXT NOT NULL,
            PRIMARY KEY (dataset, record_key)
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_garmin_records_date ON garmin_records(record_date)")
    db.execute(
        """CREATE TABLE IF NOT EXISTS fit_samples (
            source_hash TEXT NOT NULL,
            message_type TEXT NOT NULL,
            message_index INTEGER NOT NULL,
            record_date TEXT,
            data_json TEXT NOT NULL,
            PRIMARY KEY (source_hash, message_type, message_index)
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_fit_samples_date ON fit_samples(record_date)")


def save_json_file(db: sqlite3.Connection, path: str, payload: bytes, imported_at: str, limits: ImportLimits) -> None:
    dataset = dataset_for(path)
    if not dataset:
        return
    try:
        root = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return
    if isinstance(root, dict):
        for key in ("summarizedActivitiesExport", "data"):
            if isinstance(root.get(key), list):
                root = root[key]
                break
    items = root if isinstance(root, list) else [root]
    for item in items:
        if not isinstance(item, dict):
            continue
        clean = sanitize_record(dataset, item)
        if not clean:
            continue
        day = record_date(dataset, item)
        serialized = json.dumps(clean, ensure_ascii=False, sort_keys=True, default=json_default)
        key = stable_key(dataset, item, day, serialized)
        db.execute(
            """INSERT INTO garmin_records(dataset, record_key, record_date, data_json, imported_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(dataset, record_key) DO UPDATE SET
                 record_date=excluded.record_date, data_json=excluded.data_json,
                 imported_at=excluded.imported_at""",
            (dataset, key, day, serialized, imported_at),
        )
        limits.json_records += 1


def fit_day(message: dict[str, Any]) -> str | None:
    for key in ("timestamp", "start_time", "start_time_local", "time_created"):
        day = iso_day(message.get(key))
        if day:
            return day
    return None


def decode_fit(db: sqlite3.Connection, path: str, payload: bytes, limits: ImportLimits) -> None:
    try:
        from garmin_fit_sdk import Decoder, Stream

        decoder = Decoder(Stream.from_byte_io(io.BytesIO(payload)))
        messages, errors = decoder.read()
    except Exception:
        limits.fit_errors += 1
        return
    if errors:
        limits.fit_errors += 1
    source_hash = hashlib.sha256(payload).hexdigest()
    limits.fit_files += 1
    index = 0
    for message_type, records in messages.items():
        if not isinstance(records, list):
            continue
        clean_type = str(message_type).removesuffix("_mesgs")
        for message in records:
            if not isinstance(message, dict):
                continue
            clean = {key: safe_nested(value) for key, value in message.items() if key in FIT_FIELDS}
            if not clean:
                continue
            db.execute(
                """INSERT OR REPLACE INTO fit_samples
                   (source_hash, message_type, message_index, record_date, data_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (source_hash, clean_type, index, fit_day(message),
                 json.dumps(clean, ensure_ascii=False, sort_keys=True, default=json_default)),
            )
            index += 1
            limits.fit_messages += 1


def walk_zip(
    archive: zipfile.ZipFile,
    prefix: str,
    depth: int,
    db: sqlite3.Connection,
    imported_at: str,
    limits: ImportLimits,
    progress: Callable[[dict[str, int]], None] | None,
) -> None:
    if depth > MAX_NESTING:
        return
    for info in archive.infolist():
        if info.is_dir():
            continue
        limits.entries += 1
        if limits.entries > MAX_ENTRIES:
            raise ValueError("The archive contains too many files to process safely.")
        if info.file_size > MAX_MEMBER_BYTES:
            raise ValueError("The archive contains a file larger than the allowed 80 MB.")
        limits.bytes_read += info.file_size
        if limits.bytes_read > MAX_ARCHIVE_BYTES:
            raise ValueError("The expanded archive is larger than the 1 GB safety limit.")
        path = f"{prefix}/{info.filename}" if prefix else info.filename
        lower = info.filename.lower()
        if lower.endswith(".zip"):
            raw = archive.read(info)
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as nested:
                    walk_zip(nested, path, depth + 1, db, imported_at, limits, progress)
            except zipfile.BadZipFile:
                continue
        elif lower.endswith(".json"):
            save_json_file(db, path, archive.read(info), imported_at, limits)
        elif lower.endswith(".fit"):
            decode_fit(db, path, archive.read(info), limits)
        if progress and limits.entries % 100 == 0:
            progress({"entries": limits.entries, "records": limits.json_records, "fit_files": limits.fit_files})


def import_archive(
    archive_path: Path,
    db_path: Path = DEFAULT_DB,
    progress: Callable[[dict[str, int]], None] | None = None,
) -> dict[str, int]:
    if not archive_path.is_file():
        raise FileNotFoundError(f"Archive not found: {archive_path}")
    if archive_path.stat().st_size > 300_000_000:
        raise ValueError("Upload is larger than the 300 MB limit.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    limits = ImportLimits()
    imported_at = datetime.now(timezone.utc).isoformat()
    db = sqlite3.connect(db_path, timeout=60)
    try:
        create_schema(db)
        with db:
            with zipfile.ZipFile(archive_path) as archive:
                walk_zip(archive, "", 0, db, imported_at, limits, progress)
    except zipfile.BadZipFile as error:
        raise ValueError("The upload is not a valid ZIP archive.") from error
    finally:
        db.close()
    return {
        "files_seen": limits.entries,
        "json_records": limits.json_records,
        "fit_files": limits.fit_files,
        "fit_messages": limits.fit_messages,
        "fit_errors": limits.fit_errors,
        "expanded_bytes": limits.bytes_read,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import a Garmin Connect export ZIP locally.")
    parser.add_argument("archive", type=Path, help="Garmin Connect export ZIP")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    try:
        result = import_archive(args.archive, args.db)
        print(json.dumps(result, indent=2))
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Import failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
