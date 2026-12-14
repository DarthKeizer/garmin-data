# Garmin Data project and AI audit notes

Last updated: 2026-12-14

This document gives a future maintainer or AI auditor context for the public Garmin Data repository. Treat the code as the source of truth; these notes are a summary and may lag later commits.

## Purpose and privacy boundary

Garmin Data is a local-first personal dashboard. The source code and deployment instructions are public, while personal Garmin measurements, uploaded ZIP archives, API tokens, passwords, and the SQLite database must stay on the user's server. Never commit exports, database files, credentials, cookies, or personal metric values.

The app presents personal measurements and simple comparisons. It is not a medical device, diagnosis, treatment recommendation, or validated longevity prediction.

## Runtime and data flow

- `garmin_sync.py` calls the Garmin Personal API client and stores snapshots in the server's SQLite database. The `--activities-only` mode can page through an explicitly selected historical date range and stores its result as a separate activity snapshot.
- `garmin_archive_import.py` processes a Garmin Connect ZIP locally and inserts/updates normalized records. Its unique key and SQLite upsert mean a later ZIP can add newer or previously missing history without replacing the whole database.
- `dashboard.py` reads SQLite data, builds date-filtered dashboard responses, and serves the authenticated FastAPI app.
- `static/dashboard.html` renders the dashboard and requests data from `/api/dashboard`.
- systemd units under `deploy/systemd/` run the dashboard and synchronization jobs on Debian.

The normal API sync currently fetches eight dataset groups; it does not mean every Garmin Connect field or every historical year is available through the API. ZIP imports are the path for broader archive history. Inspect `garmin_sync.py` before making claims about coverage.

## Features currently in the project

- Period filters for 30 days, 90 days, 1 year, and all stored history. The overview defaults to all stored history.
- Metric tiles open date-level charts and tables. Detail periods can be changed without leaving the dashboard.
- The dashboard layout editor enables drag-and-drop ordering of major sections and metric tiles, persisted in browser localStorage.
- Weekly activity guidance falls back to actual activity duration when intensity minutes are absent; it must not label activity duration as moderate/vigorous intensity. Activity count, running distance, and training duration are totals; sleep and HRV cards are averages of available measurement days; remaining tiles generally show the latest measurement in the chosen range.
- Activity, running distance, training duration, sleep, HRV, Body Battery, and recovery summaries.
- Sleep duration formatted in hours and minutes. Use Garmin's total sleep seconds when the export/API provides them; otherwise fall back to the sum of deep, light, and REM sleep seconds. Sleep stage cards remain separate.
- Sleep and HRV averages use the selected period and expose the sample counts.
- Recent personal signals compare the last 14 days with the preceding 14 days. They require at least five readings per side and use explicit change thresholds.
- Long-term signals compare the latest 90 days with the previous 90 days, and compare the latest year with the preceding year when the selected history includes at least two years. They require at least 20 readings per side for 90-day comparisons and 90 readings per side for annual comparisons.
- Long-term signals show every metric that passes its threshold, sorted by relative threshold magnitude. A lack of a signal means either no change passed the threshold or there were too few readings; it does not prove that nothing changed.
- `NO_RESULT` is rendered in human-readable Dutch.
- Body Battery daily summary data is nested: use `bodyBattery.latestValue` for the latest level. `chargedValue` is a change amount, not the current level. The separate body battery endpoint may provide timestamp/value pairs in `bodyBatteryValuesArray`.
- Import and sync data remain local; syncing logs do not send health data to GitHub.

Long-term comparisons use records supplied to the current dashboard range. Select **1 jaar** or **Alles** to get enough history for the 90-day comparison. A year-over-year comparison needs two years of measurements in the selected history. Re-importing ZIP exports can extend history because the importer merges records.

## Research basis for health-facing features

- The weekly activity reference uses the WHO adult recommendation: 150–300 minutes of moderate activity or 75–150 minutes of vigorous activity (or equivalent) per week. The dashboard calculates a moderate-equivalent value as moderate minutes + 2 × vigorous minutes. This is a reference line, not a personalized prescription: [WHO physical activity guidance](https://www.who.int/initiatives/behealthy/physical-activity/).
- The sleep view reports observed duration and coverage. AASM/Sleep Research Society consensus says adults aged 18–60 should regularly obtain at least seven hours; this is not used as a pass/fail diagnosis: [AASM/SRS consensus](https://www.aasm.org/resources/pdf/adultsleepdurationconsensus.pdf).
- HRV is compared with the same person's prior measurements rather than a universal “healthy” number. Consumer-device HRV is context- and device-dependent: [JACC wearable technology review](https://www.jacc.org/doi/10.1016/j.jacc.2023.04.054).
- Long-term VO₂ max remains a descriptive Garmin estimate. Population evidence supports cardiorespiratory fitness as a useful health marker, but a watch estimate is not a clinical test: [BJSM overview of meta-analyses](https://bjsm.bmj.com/content/58/10/556).

## Important fixes and lessons from development

1. **Period averages were initially misleading.** Sleep and HRV KPIs always used the newest 30 days even when another range was selected. They now calculate over the selected range and show their sample counts.
2. **Body Battery was initially blank.** The dashboard assumed the field was a number. The actual daily summary wraps it in an object; the current value is `latestValue`. Do not substitute `chargedValue` or `drainedValue`.
3. **Garmin fitness trend can contain `NO_RESULT`.** This is a source status, not a numeric fitness score; show it as text.
4. **Only three personal signals were initially returned.** The arbitrary cap has been removed. Thresholds and minimum sample counts still filter noise.
5. **A PowerShell provider warning was accidentally copied into a Python source file once**, which caused a dashboard SyntaxError and systemd restart failures. The source was repaired. Do not copy terminal startup warnings or command output into tracked code; edit source as source text and inspect the first line before committing.
6. **A Garmin API request once returned HTTP 400 for an oversized date range.** The sync uses shorter date chunks for endpoints that reject longer ranges. Keep errors sanitized: never log tokens or response bodies containing personal data.
7. **An earlier data import showed empty UI cards while data existed.** Check the dashboard transformation and the JSON field shape before concluding the Garmin account has no data. Diagnose using field names and types rather than posting actual health values.

## Audit checklist for another AI

- Read `AGENTS.md`, `README.md`, `dashboard.py`, `garmin_sync.py`, `garmin_archive_import.py`, `static/dashboard.html`, and the systemd units.
- Check every database query, importer/upsert key, date boundary, range filter, sample threshold, unit conversion, and handling of null or nested Garmin fields.
- Confirm authentication protects both the dashboard and data/import APIs; do not expose credentials in source or logs.
- Confirm no local database, ZIP, API token, user password, or personal measurements are tracked or present in commits.
- Check whether API snapshots and ZIP-imported records are deduplicated correctly and whether later ZIP imports preserve older data.
- Confirm averages state their date range and sample count; latest-value cards are not labelled as averages.
- Check that long-term comparisons only appear when enough date coverage and readings exist.
- Treat all health trend interpretations as descriptive. Do not add disease risk, life expectancy, or medical advice without validated methods and explicit product requirements.
- Run appropriate automated checks in a development environment before release; this summary does not claim that every historical change was tested.

## Deployment after a code update

On the Debian server:

```sh
git -C /opt/garmin-data-src pull --ff-only
sudo systemctl restart garmin-dashboard.service
```

For fresh API data, run `sudo systemctl start garmin-sync.service`. ZIP imports are initiated in the authenticated dashboard. Do not upload the server database or export ZIP to this public repository.
