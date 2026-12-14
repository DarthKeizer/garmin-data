# Garmin Data

A private, local-first project for importing Garmin Connect activity exports and updating personal statistics on your own server. GitHub stores the code and documentation; raw health data and the generated database stay on your server.

## What it does

- Imports Garmin Connect activity CSV exports into a local SQLite database.
- Re-imports safely: an activity with the same Garmin activity ID is updated rather than duplicated.
- Prints activity counts and available totals for distance, duration, and elevation.
- Keeps original CSV fields so exports with different Garmin column labels can still be inspected and mapped.

## Requirements

- Python 3.10 or newer
- No third-party packages

## Import an export

Download an activity export from Garmin Connect and copy the CSV to your server, for example into `data/inbox/`. Then run:

```sh
python3 garmin_local.py import data/inbox/activities.csv
python3 garmin_local.py stats
```

The first command creates `data/garmin.sqlite3` locally. Keep exports and the database out of Git. See `.gitignore`.

## Where the data lives

- `data/inbox/`: incoming exports (ignored by Git)
- `data/garmin.sqlite3`: local imported data (ignored by Git)

Back up this data securely on your own server. Do not put Garmin exports, database files, credentials, or access tokens in GitHub.

## Current scope

This first version imports activity summary CSV files. It does not connect to Garmin Connect or automatically read a watch. To add new data, export it from Garmin Connect and run the import command. FIT files, health metrics, sleep, and automated syncing can be added after we inspect an example export and decide which statistics you want.

## Git setup

Clone this private repository on your server, then update it when the project code changes:

```sh
git clone https://github.com/DarthKeizer/garmin-data.git
cd garmin-data
```

Your personal data stays in the ignored `data/` directory and does not get pushed when you push code changes.
