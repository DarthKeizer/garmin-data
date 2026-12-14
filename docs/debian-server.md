# Garmin Data op je Debian 13-server

Deze handleiding zet een privé dashboard aan op je eigen server. Het dashboard vraagt om een gebruikersnaam en wachtwoord, luistert op poort 8097 en bewaart de Garmin-database onder `/var/lib/garmin-data`. Deel deze poort alleen op je vertrouwde thuisnetwerk of via je privé-Tailscale-netwerk; maak hem niet openbaar toegankelijk.

## 1. Code installeren

De repository is privé. GitHub accepteert hier geen accountwachtwoord voor Git. Maak op de server daarom een aparte SSH-deploysleutel voor alleen deze repository. De publieke sleutel voeg je toe in GitHub; de privésleutel blijft op de server. Laat schrijfrechten uitgeschakeld.

```sh
sudo apt update
sudo apt install git python3 python3-venv
install -d -m 0700 ~/.ssh
ssh-keygen -t ed25519 -C "debian-server garmin-data deploy key" -f ~/.ssh/garmin-data-deploy -N ""
cat ~/.ssh/garmin-data-deploy.pub
```

Kopieer de getoonde **publieke** sleutel. Open GitHub: `DarthKeizer/garmin-data` → **Settings** → **Deploy keys** → **Add deploy key**. Plak de sleutel en laat **Allow write access** uitgeschakeld. Ga daarna terug naar de SSH-sessie:

```sh
cat >> ~/.ssh/config <<'EOF'
Host github-garmin-data
  HostName github.com
  User git
  IdentityFile ~/.ssh/garmin-data-deploy
  IdentitiesOnly yes
EOF
chmod 0600 ~/.ssh/config
sudo install -d -o halil -g halil -m 0755 /opt/garmin-data-src
git clone git@github-garmin-data:DarthKeizer/garmin-data.git /opt/garmin-data-src
getent passwd garmin-data >/dev/null || sudo useradd --system --home-dir /var/lib/garmin-data --create-home --shell /usr/sbin/nologin garmin-data
sudo python3 -m venv /opt/garmin-data-venv
sudo /opt/garmin-data-venv/bin/pip install -r /opt/garmin-data-src/requirements.txt
```

Als `/opt/garmin-data-src` al een Git-checkout bevat, maak dan geen tweede clone: stel de SSH-sleutel/config hierboven in en voer `git -C /opt/garmin-data-src pull --ff-only` uit als gebruiker `halil`. Is die map eerder met `sudo git clone` aangemaakt, herstel dan eerst het eigendom van alleen deze code-map met `sudo chown -R halil:halil /opt/garmin-data-src`. Door de checkout eigendom te laten van `halil` kan Git de deploysleutel gebruiken; de dashboardservice krijgt alleen leesrechten op de code. Sla exports, de database en Garmin-sleutels op buiten de Git-map.

## 2. Dashboard-login instellen

Kies zelf een dashboardgebruikersnaam en een lang, uniek wachtwoord. Dit is een lokale dashboard-login, geen Garmin- of GitHub-wachtwoord.

```sh
sudo install -d -o root -g garmin-data -m 0750 /etc/garmin-data
sudoedit /etc/garmin-data/dashboard.env
```

Zet in het bestand twee regels (vervang de voorbeeldwaarden):

```ini
GARMIN_DASHBOARD_USER=halil
GARMIN_DASHBOARD_PASSWORD=vervang-door-een-lang-uniek-wachtwoord
```

Sla het bestand op en beperk de leesrechten:

```sh
sudo chown root:garmin-data /etc/garmin-data/dashboard.env
sudo chmod 0640 /etc/garmin-data/dashboard.env
```

## 3. Dashboard starten

```sh
sudo install -m 0644 /opt/garmin-data-src/deploy/systemd/garmin-dashboard.service /etc/systemd/system/garmin-dashboard.service
sudo systemctl daemon-reload
sudo systemctl enable --now garmin-dashboard.service
sudo systemctl status garmin-dashboard.service --no-pager
```

Open op je thuisnetwerk `http://SERVER-IP:8097` of, als Tailscale actief is, `http://TAILSCALE-IP:8097`. Log in met de waarden die je zelf in `dashboard.env` hebt gezet. Stel je firewall zo in dat poort 8097 alleen vanaf je thuisnetwerk en/of Tailscale bereikbaar is. Maak geen router-port-forward naar deze poort.

Log bekijken:

```sh
sudo journalctl -u garmin-dashboard.service -n 50 --no-pager
```

## 4. Je Garmin-export importeren

1. Vraag je Garmin Connect-export aan via Garmin Connect en download het ZIP-bestand op je computer.
2. Open het dashboard en meld je aan.
3. Kies **Garmin ZIP importeren** en selecteer het ZIP-bestand. ZIP-uploads zijn maximaal 300 MB.
4. Laat de pagina open terwijl de server de JSON-samenvattingen en FIT-bestanden verwerkt. Daarna vullen de statistieken zich vanzelf.

De importer leest geschikte dagelijkse samenvattingen, slaap, herstel, trainingsmetingen, activiteiten en geselecteerde FIT-waarden. De lijst met beschikbare datasets verschijnt onderaan het dashboard. Accountgegevens en GPS-locaties worden uit de lokale dashboarddatabase gefilterd. De oorspronkelijke ZIP wordt na verwerking verwijderd. De database zelf blijft privé op de server.

Je kunt ook rechtstreeks op de server importeren:

```sh
sudo -u garmin-data env HOME=/var/lib/garmin-data /opt/garmin-data-venv/bin/python /opt/garmin-data-src/garmin_archive_import.py /pad/naar/garmin-export.zip --db /var/lib/garmin-data/garmin.sqlite3
```

## 5. Garmin Connect automatisch bijwerken

De Personal API kan nieuwe samenvattingen van Garmin Connect ophalen. Sla de Garmin Personal API-key op de server op, buiten Git:

```sh
sudo install -d -o garmin-data -g garmin-data -m 0700 /var/lib/garmin-data/.config/garmin
sudoedit /var/lib/garmin-data/.config/garmin/connect-personal-api-key
sudo chown garmin-data:garmin-data /var/lib/garmin-data/.config/garmin/connect-personal-api-key
sudo chmod 0600 /var/lib/garmin-data/.config/garmin/connect-personal-api-key
```

Installeer de automatische sync-service en timer:

```sh
sudo install -m 0644 /opt/garmin-data-src/deploy/systemd/garmin-sync.service /etc/systemd/system/garmin-sync.service
sudo install -m 0644 /opt/garmin-data-src/deploy/systemd/garmin-sync.timer /etc/systemd/system/garmin-sync.timer
sudo systemctl daemon-reload
```

Voer de eerste synchronisatie uit:

```sh
sudo systemctl start garmin-sync.service
sudo journalctl -u garmin-sync.service -n 50 --no-pager
```

Schakel na een succesvolle eerste synchronisatie de dagelijkse timer in:

```sh
sudo systemctl enable --now garmin-sync.timer
systemctl list-timers garmin-sync.timer
```

De timer haalt dagelijks nieuwe API-samenvattingen op; het dashboard leest die lokale snapshots ook in. De ZIP-import is bedoeld voor historische data en FIT-bestanden; API-sync haalt de Garmin-data op die via de Personal API beschikbaar is. Garmin biedt niet ieder horlogeveld of ieder FIT-detail via de API aan.

## 6. Bijwerken en back-up

Haal nieuwe code op en installeer eventuele bijgewerkte Python-pakketten:

```sh
git -C /opt/garmin-data-src pull --ff-only
sudo /opt/garmin-data-venv/bin/pip install -r /opt/garmin-data-src/requirements.txt
sudo systemctl restart garmin-dashboard.service
```

Maak een versleutelde back-up van `/var/lib/garmin-data/garmin.sqlite3` op een plek die jij beheert. Neem de API-key en dashboard-login alleen mee in een veilige wachtwoordkluis of versleutelde back-up. Zet nooit Garmin-exports, databases, tokens of wachtwoorden in GitHub.
