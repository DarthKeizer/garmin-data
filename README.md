# Garmin Data

A private, local-first project for importing Garmin Connect activity exports and updating personal statistics on your own server. GitHub stores the code and documentation; raw health data and the generated database stay on your server.

## What it does

- Imports Garmin Connect activity CSV exports into a local SQLite database.
- Re-imports safely: an activity with the same Garmin activity ID is updated rather than duplicated.
- Prints activity counts and available totals for distance, duration, and elevation.
- Keeps original CSV fields so exports with different Garmin column labels can still be inspected and mapped.

## Requirements

- Python 3.12 or newer for Garmin API sync
- The packages in `requirements.txt`

## Import an export

Download an activity export from Garmin Connect and copy the CSV to your server, for example into `data/inbox/`. Then run:

```sh
python3 garmin_local.py import data/inbox/activities.csv
python3 garmin_local.py stats
```

The first command creates `data/garmin.sqlite3` locally. Keep exports and the database out of Git. See `.gitignore`.

## Connect to Garmin Personal API

The API sync uses Garmin's Personal API and Garmin's Python client. It exchanges your long-lived Personal API key for a short-lived access token automatically. Garmin says these access tokens last up to 24 hours; the personal key lasts for the expiry period you selected (up to one year).

On your Linux server, create a private key file outside this repository. The Garmin client reads `~/.config/garmin/connect-personal-api-key` by default:

```sh
mkdir -p ~/.config/garmin
nano ~/.config/garmin/connect-personal-api-key
chmod 600 ~/.config/garmin/connect-personal-api-key
```

Paste the key into that file on the server only. Do not paste it into chat, GitHub, a command line, or this repository. Install the dependency and sync the most recent 30 days:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python garmin_sync.py
```

Choose a different date range when needed:

```sh
python garmin_sync.py --start-date 2025-01-01 --end-date 2025-12-31
```

Each sync stores activities, daily summaries, sleep, steps, HRV, stress, Body Battery, and VO2 Max API responses in the local SQLite database. Re-running the same date range updates those saved responses. Garmin/API changes can affect availability; use `python garmin_sync.py --help` for options. Refresh or replace the Personal API key on Garmin Connect when it nears expiry.

## Where the data lives

- `data/inbox/`: incoming exports (ignored by Git)
- `data/garmin.sqlite3`: local imported data and API snapshots (ignored by Git)
- `~/.config/garmin/connect-personal-api-key`: API key on the server, outside the project

Back up this data securely on your own server. Do not put Garmin exports, database files, credentials, or access tokens in GitHub.

## Current scope

This first version imports activity summary CSV files. It does not connect to Garmin Connect or automatically read a watch. To add new data, export it from Garmin Connect and run the import command. FIT files, health metrics, sleep, and automated syncing can be added after we inspect an example export and decide which statistics you want.

## Run on your Debian 13 server

Server setup, a dedicated systemd service account, private key storage, and a daily systemd timer are documented in [docs/debian-server.md](docs/debian-server.md). The scheduled service has no network listener; the database and credentials stay under `/var/lib/garmin-data` on the server.

## Git setup

Clone this private repository on your server, then update it when the project code changes:

```sh
git clone https://github.com/DarthKeizer/garmin-data.git
cd garmin-data
```

Your personal data stays in the ignored `data/` directory and does not get pushed when you push code changes.
