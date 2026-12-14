#!/usr/bin/env python3
"""Import Garmin Connect activity CSV exports into a local SQLite database."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

DB_PATH = Path("data/garmin.sqlite3")
ALIASES = {
    "activity_id": {"activity id", "activity_id", "activityid", "id"},
    "activity_name": {"activity name", "activity_name", "name", "title"},
    "activity_type": {"activity type", "activity_type", "activitytype", "type", "sport"},
    "start_time": {"start time", "start_time", "starttime", "date", "begin timestamp"},
    "distance_m": {"distance", "distance (m)", "distance_m", "distance meters"},
    "duration_s": {"duration", "time", "elapsed time", "duration (s)", "duration_s", "moving time"},
    "elevation_gain_m": {"elevation gain", "total ascent", "ascent", "elevation gain (m)", "elevation_gain_m"},
}


def clean_header(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower().replace("_", " "))


def parse_number(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip().replace(",", "")
    if not cleaned:
        return None
    match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", cleaned)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def parse_duration(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    # Garmin exports commonly write time as H:MM:SS or MM:SS.
    parts = cleaned.split(":")
    if 2 <= len(parts) <= 3:
        try:
            nums = [float(part) for part in parts]
            if len(nums) == 2:
                return nums[0] * 60 + nums[1]
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
        except ValueError:
            pass
    return parse_number(cleaned)


def find_columns(headers: list[str]) -> dict[str, str]:
    by_clean = {clean_header(header): header for header in headers}
    result: dict[str, str] = {}
    for field, names in ALIASES.items():
        for name in names:
            match = by_clean.get(clean_header(name))
            if match:
                result[field] = match
                break
    return result


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        sample = handle.read(8192)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(handle, dialect=dialect)
        if not reader.fieldnames:
            raise ValueError("CSV has no header row")
        headers = [header for header in reader.fieldnames if header]
        rows = [{str(k): (v or "") for k, v in row.items() if k is not None} for row in reader]
    return headers, rows


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.execute(
        """CREATE TABLE IF NOT EXISTS activities (
            activity_key TEXT PRIMARY KEY,
            activity_id TEXT,
            activity_name TEXT,
            activity_type TEXT,
            start_time TEXT,
            distance_m REAL,
            duration_s REAL,
            elevation_gain_m REAL,
            raw_json TEXT NOT NULL
        )"""
    )
    return connection


def import_csv(path: Path, db_path: Path) -> int:
    headers, rows = read_rows(path)
    columns = find_columns(headers)
    if not rows:
        print("No activity rows found.")
        return 0

    connection = connect(db_path)
    imported = 0
    try:
        with connection:
            for row in rows:
                raw = json.dumps(row, ensure_ascii=False, sort_keys=True)
                activity_id = row.get(columns.get("activity_id", ""), "").strip() or None
                key = activity_id or hashlib.sha256(raw.encode("utf-8")).hexdigest()
                values: dict[str, Any] = {
                    field: row.get(column, "").strip() for field, column in columns.items()
                }
                connection.execute(
                    """INSERT INTO activities
                    (activity_key, activity_id, activity_name, activity_type, start_time,
                     distance_m, duration_s, elevation_gain_m, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(activity_key) DO UPDATE SET
                      activity_id=excluded.activity_id,
                      activity_name=excluded.activity_name,
                      activity_type=excluded.activity_type,
                      start_time=excluded.start_time,
                      distance_m=excluded.distance_m,
                      duration_s=excluded.duration_s,
                      elevation_gain_m=excluded.elevation_gain_m,
                      raw_json=excluded.raw_json""",
                    (
                        key,
                        activity_id,
                        values.get("activity_name") or None,
                        values.get("activity_type") or None,
                        values.get("start_time") or None,
                        parse_number(values.get("distance_m")),
                        parse_duration(values.get("duration_s")),
                        parse_number(values.get("elevation_gain_m")),
                        raw,
                    ),
                )
                imported += 1
    finally:
        connection.close()

    missing = [field for field in ("activity_id", "distance_m", "duration_s") if field not in columns]
    print(f"Imported or updated {imported} activities into {db_path}.")
    if missing:
        print("Could not map these optional columns from this export: " + ", ".join(missing))
        print("All original CSV fields were retained for later mapping.")
    return imported


def show_stats(db_path: Path) -> None:
    if not db_path.exists():
        print(f"No local database found at {db_path}. Import an export first.")
        return
    connection = connect(db_path)
    try:
        total = connection.execute(
            "SELECT COUNT(*), SUM(distance_m), SUM(duration_s), SUM(elevation_gain_m) FROM activities"
        ).fetchone()
        print(f"Activities: {total[0]}")
        if total[1] is not None:
            print(f"Distance:   {total[1]:.2f} (source units; confirm Garmin export settings)")
        if total[2] is not None:
            print(f"Duration:   {total[2] / 3600:.2f} hours")
        if total[3] is not None:
            print(f"Elevation:  {total[3]:.0f} (source units; confirm Garmin export settings)")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "api_snapshots" in tables:
            snapshots = connection.execute(
                """SELECT dataset, MAX(fetched_at), start_date, end_date
                   FROM api_snapshots GROUP BY dataset ORDER BY dataset"""
            ).fetchall()
            if snapshots:
                print("\\nLatest Garmin API data:")
                for dataset, fetched, start_date, end_date in snapshots:
                    print(f"  {dataset}: {start_date} to {end_date}, updated {fetched}")
        groups = connection.execute(
            """SELECT COALESCE(NULLIF(activity_type, ''), 'Unknown'), COUNT(*)
               FROM activities GROUP BY activity_type ORDER BY COUNT(*) DESC"""
        ).fetchall()
        if groups:
            print("\nBy activity type:")
            for name, count in groups:
                print(f"  {name}: {count}")
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage a local Garmin activity database.")
    parser.add_argument("--db", type=Path, default=DB_PATH, help=f"SQLite path (default: {DB_PATH})")
    commands = parser.add_subparsers(dest="command", required=True)
    import_command = commands.add_parser("import", help="Import a Garmin activity CSV export")
    import_command.add_argument("csv_file", type=Path)
    commands.add_parser("stats", help="Show totals from the local database")
    args = parser.parse_args()

    try:
        if args.command == "import":
            if not args.csv_file.is_file():
                print(f"File not found: {args.csv_file}", file=sys.stderr)
                return 2
            import_csv(args.csv_file, args.db)
        else:
            show_stats(args.db)
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
