#!/usr/bin/env python3
"""Fetch Garmin Personal API summaries into a local SQLite database."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from garmin_personal_api import GarminPersonalApiClient, PersonalApiAuthenticator, resolve_api_key

DB_PATH = Path("data/garmin.sqlite3")
PAGE_SIZE = 100


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute(
        """CREATE TABLE IF NOT EXISTS api_snapshots (
            dataset TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            data_json TEXT NOT NULL,
            PRIMARY KEY (dataset, start_date, end_date)
        )"""
    )
    return db


def activity_rows(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("activities", "data", "results", "content"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


def fetch_activities(client: GarminPersonalApiClient, start: str, end: str) -> list[Any]:
    all_activities: list[Any] = []
    offset = 0
    while True:
        result = client.search_activities(
            start=offset, limit=PAGE_SIZE, start_date=start, end_date=end
        )
        page = activity_rows(result)
        all_activities.extend(page)
        if len(page) < PAGE_SIZE:
            break
        offset += len(page)
    return all_activities



def sync_activities(start: str, end: str, db_path: Path) -> None:
    """Fetch only activities for a date range and save a separate local snapshot."""
    with PersonalApiAuthenticator() as authenticator:
        token = authenticator.obtain_token(resolve_api_key())
    with GarminPersonalApiClient(token.access_token) as client:
        payload = fetch_activities(client, start, end)

    fetched_at = datetime.now(timezone.utc).isoformat()
    db = connect(db_path)
    try:
        with db:
            db.execute(
                """INSERT INTO api_snapshots
                   (dataset, start_date, end_date, fetched_at, data_json)
                   VALUES ('activities', ?, ?, ?, ?)
                   ON CONFLICT(dataset, start_date, end_date) DO UPDATE SET
                     fetched_at=excluded.fetched_at,
                     data_json=excluded.data_json""",
                (start, end, fetched_at, json.dumps(payload, ensure_ascii=False, sort_keys=True)),
            )
    finally:
        db.close()
    print(f"Updated {len(payload)} activities for {start} through {end} in {db_path}.")
    print("Personal data was stored locally; it was not sent to GitHub.")

def sync(start: str, end: str, db_path: Path) -> None:
    # Garmin's official Python client handles the key-to-bearer-token exchange
    # and caches the short-lived bearer token outside this repository.
    with PersonalApiAuthenticator() as authenticator:
        token = authenticator.obtain_token(resolve_api_key())

    def fetch_daily_chunks(client: GarminPersonalApiClient, method: Any) -> list[Any]:
        # Garmin's steps and stress endpoints reject ranges longer than 28 days.
        cursor = date.fromisoformat(start)
        finish = date.fromisoformat(end)
        combined: list[Any] = []
        while cursor <= finish:
            chunk_end = min(cursor + timedelta(days=27), finish)
            payload = method(cursor.isoformat(), chunk_end.isoformat())
            if isinstance(payload, list):
                combined.extend(payload)
            elif isinstance(payload, dict):
                rows = next((value for value in payload.values() if isinstance(value, list)), None)
                combined.extend(rows if rows is not None else [payload])
            elif payload is not None:
                combined.append(payload)
            cursor = chunk_end + timedelta(days=1)
        return combined

    with GarminPersonalApiClient(token.access_token) as client:
        datasets = {
            "activities": fetch_activities(client, start, end),
            "daily_summaries": client.get_daily_summaries(start, end),
            "sleep_summaries": client.get_daily_sleep_summaries(start, end),
            "steps": fetch_daily_chunks(client, client.get_daily_steps),
            "hrv_summaries": client.get_daily_hrv_summaries(start, end),
            "stress": fetch_daily_chunks(client, client.get_daily_stress),
            "body_battery": client.get_daily_body_battery(start, end),
            "vo2_max": client.get_daily_vo2_max(start, end),
        }

    fetched_at = datetime.now(timezone.utc).isoformat()
    db = connect(db_path)
    try:
        with db:
            for dataset, payload in datasets.items():
                db.execute(
                    """INSERT INTO api_snapshots
                       (dataset, start_date, end_date, fetched_at, data_json)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(dataset, start_date, end_date) DO UPDATE SET
                         fetched_at=excluded.fetched_at,
                         data_json=excluded.data_json""",
                    (dataset, start, end, fetched_at,
                     json.dumps(payload, ensure_ascii=False, sort_keys=True)),
                )
    finally:
        db.close()
    print(f"Updated {len(datasets)} Garmin datasets for {start} through {end} in {db_path}.")
    print("Personal data was stored locally; it was not sent to GitHub.")


def main() -> int:
    today = date.today()
    parser = argparse.ArgumentParser(description="Sync Garmin summaries to a local SQLite database.")
    parser.add_argument("--start-date", default=(today - timedelta(days=30)).isoformat())
    parser.add_argument("--end-date", default=today.isoformat())
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument(
        "--activities-only",
        action="store_true",
        help="Fetch and store only activity history for the selected date range.",
    )
    args = parser.parse_args()
    try:
        start = date.fromisoformat(args.start_date).isoformat()
        end = date.fromisoformat(args.end_date).isoformat()
        if start > end:
            parser.error("--start-date must be on or before --end-date")
        if args.activities_only:
            sync_activities(start, end, args.db)
        else:
            sync(start, end, args.db)
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Sync failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        # Report only safe HTTP metadata. Never print headers, response bodies, or credentials.
        status = getattr(error, "status_code", None)
        method = getattr(error, "method", None)
        request_url = getattr(error, "url", "")
        path = urlsplit(request_url).path if isinstance(request_url, str) else ""
        if status is not None:
            request = " ".join(part for part in (str(method) if method else "", path) if part)
            print(f"Garmin API request failed: HTTP {status} {request}. Response and credentials omitted.", file=sys.stderr)
        else:
            print(f"Garmin API request failed ({type(error).__name__}). Check server connectivity.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
