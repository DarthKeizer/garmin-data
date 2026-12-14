# Install on the Debian 13 home server

This setup runs a private, headless systemd job on the Debian 13 server. It opens no network port. The Garmin key, bearer-token cache, and SQLite database live under `/var/lib/garmin-data`, outside this Git repository.

## 1. Install the project

Run the following on `debian-server` from an authorized SSH session. The repository is private; use the server's existing approved GitHub access method when cloning. Do not put a GitHub token in a command or shell history.

```sh
sudo apt update
sudo apt install git python3 python3-venv
sudo git clone https://github.com/DarthKeizer/garmin-data.git /opt/garmin-data-src
sudo python3 -m venv /opt/garmin-data-venv
sudo /opt/garmin-data-venv/bin/pip install -r /opt/garmin-data-src/requirements.txt
```

Debian 13 ships a recent Python version suitable for the Garmin client. If the project is already cloned on the server, update it with a fast-forward-only pull before installing its requirements.

## 2. Create a dedicated service account and store the API key

Create a non-login account and its private credential directory:

```sh
sudo useradd --system --home-dir /var/lib/garmin-data --create-home --shell /usr/sbin/nologin garmin-data
sudo install -d -o garmin-data -g garmin-data -m 0700 /var/lib/garmin-data/.config/garmin
sudoedit /var/lib/garmin-data/.config/garmin/connect-personal-api-key
sudo chown garmin-data:garmin-data /var/lib/garmin-data/.config/garmin/connect-personal-api-key
sudo chmod 0600 /var/lib/garmin-data/.config/garmin/connect-personal-api-key
```

Paste the Garmin Personal API key into the editor, save, and exit. The file should contain only the key. It is not stored in GitHub or in this repository. The Garmin client keeps its short-lived bearer-token cache under the same service account's home directory.

## 3. Install and run the systemd job

```sh
sudo install -m 0644 /opt/garmin-data-src/deploy/systemd/garmin-sync.service /etc/systemd/system/garmin-sync.service
sudo install -m 0644 /opt/garmin-data-src/deploy/systemd/garmin-sync.timer /etc/systemd/system/garmin-sync.timer
sudo systemctl daemon-reload
sudo systemctl start garmin-sync.service
sudo systemctl status garmin-sync.service --no-pager
sudo journalctl -u garmin-sync.service -n 50 --no-pager
```

The first run syncs the most recent 30 days. To load an older period, run a one-time backfill (adjust the dates):

```sh
sudo -u garmin-data env HOME=/var/lib/garmin-data /opt/garmin-data-venv/bin/python /opt/garmin-data-src/garmin_sync.py --start-date 2025-01-01 --end-date 2025-12-31 --db /var/lib/garmin-data/garmin.sqlite3
```

After the first successful sync, enable the daily timer:

```sh
sudo systemctl enable --now garmin-sync.timer
systemctl list-timers garmin-sync.timer
```

The timer runs daily around 05:15 server time, with up to 15 minutes of randomized delay. It refreshes the latest 30 days each run so recent edits and late-arriving records are picked up. The service logs to the system journal.

## 4. Read the local database

Show activity CSV totals and the date ranges/dates of the latest Garmin API snapshots:

```sh
sudo -u garmin-data /opt/garmin-data-venv/bin/python /opt/garmin-data-src/garmin_local.py --db /var/lib/garmin-data/garmin.sqlite3 stats
```

The API responses are retained as JSON snapshots in SQLite. This gives local tools and later analysis access to the downloaded data without making another Garmin request. The current stats command reports which API datasets were synced; derived weekly/monthly/yearly dashboards are a later step.

## 5. Updating the code

Keep the code in `/opt/garmin-data-src` separate from the private data in `/var/lib/garmin-data`. After updating the repository, refresh the dependency environment if `requirements.txt` changed:

```sh
sudo /opt/garmin-data-venv/bin/pip install -r /opt/garmin-data-src/requirements.txt
sudo systemctl start garmin-sync.service
```

Do not commit `/var/lib/garmin-data`, API keys, token-cache files, SQLite databases, or Garmin exports. If the Personal API key expires, create a replacement in Garmin Connect and replace the key file on the server, then run `sudo systemctl start garmin-sync.service`.
