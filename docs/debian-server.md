# Garmin Data op je Debian 13-server

Deze handleiding zet een privé dashboard aan op je eigen server. Het dashboard vraagt om een gebruikersnaam en wachtwoord, luistert op poort 8097 en bewaart de Garmin-database onder `/var/lib/garmin-data`. Deel deze poort alleen op je vertrouwde thuisnetwerk of via je privé-Tailscale-netwerk; maak hem niet openbaar toegankelijk.

## 1. Code installeren

De projectcode is openbaar, dus voor het ophalen ervan is geen GitHub-token of SSH-sleutel nodig. Voer Git-opdrachten uit als gebruiker `halil`, zonder `sudo`.

```sh
sudo apt update
sudo apt install git python3 python3-venv
sudo install -d -o halil -g halil -m 0755 /opt/garmin-data-src
git clone https://github.com/DarthKeizer/garmin-data.git /opt/garmin-data-src
getent passwd garmin-data >/dev/null || sudo useradd --system --home-dir /var/lib/garmin-data --create-home --shell /usr/sbin/nologin garmin-data
sudo python3 -m venv /opt/garmin-data-venv
sudo /opt/garmin-data-venv/bin/pip install -r /opt/garmin-data-src/requirements.txt
```

Als `/opt/garmin-data-src` al een Git-checkout bevat, haal dan als gebruiker `halil` de nieuwste code op met `git -C /opt/garmin-data-src pull --ff-only`. Als die map eerder met `sudo git clone` is aangemaakt, herstel dan het eigendom van alleen deze code-map met `sudo chown -R halil:halil /opt/garmin-data-src`. De dashboardservice krijgt alleen leesrechten op de code. Sla exports, de database en Garmin-sleutels op buiten de Git-map.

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

Open op je thuisnetwerk `http://SERVER-IP:8097` of, als Tailscale actief is, `http://TAILSCALE-IP:8097`. Je ziet een gewone inlogpagina; log in met de waarden die je zelf in `dashboard.env` hebt gezet. De sessie blijft 14 dagen actief op dit apparaat. Gebruik **Uitloggen** om haar eerder te beëindigen. Stel je firewall zo in dat poort 8097 alleen vanaf je thuisnetwerk en/of Tailscale bereikbaar is. Maak geen router-port-forward naar deze poort.

Log bekijken:

```sh
sudo journalctl -u garmin-dashboard.service -n 50 --no-pager
```

## 4. Je Garmin-export importeren

1. Vraag je Garmin Connect-export aan via Garmin Connect en download het ZIP-bestand op je computer.
2. Open het dashboard en meld je aan.
3. Kies **Garmin ZIP importeren** en selecteer het ZIP-bestand. ZIP-uploads zijn maximaal 300 MB.
4. Laat de pagina open terwijl de server de JSON-samenvattingen en FIT-bestanden verwerkt. Daarna vullen de statistieken zich vanzelf.

De importer leest geschikte dagelijkse samenvattingen, slaap, herstel, trainingsmetingen, activiteiten en geselecteerde FIT-waarden. Het dashboard toont beschikbare kaarten voor dagelijkse activiteit, slaap, herstel/HRV, Body Battery, training en conditie, plus activiteiten en datadekking. Welke metingen zichtbaar zijn hangt af van wat Garmin in de export heeft opgenomen. De lijst met beschikbare datasets verschijnt onderaan het dashboard. Accountgegevens en GPS-locaties worden uit de lokale dashboarddatabase gefilterd. De oorspronkelijke ZIP wordt na verwerking verwijderd. De database zelf blijft privé op de server.

Je kunt ook rechtstreeks op de server importeren:

```sh
sudo -u garmin-data env HOME=/var/lib/garmin-data /opt/garmin-data-venv/bin/python /opt/garmin-data-src/garmin_archive_import.py /pad/naar/garmin-export.zip --db /var/lib/garmin-data/garmin.sqlite3
```

Het weekblok **Beweging deze week** toont intensiteitsequivalenten tegenover een algemene WHO-volwassenenreferentie als die intensiteitsminuten beschikbaar zijn. Als Garmin ze niet aanlevert, toont het blok de werkelijke trainingsduur en activiteiten apart; het doet dan geen alsof die minuten intensief of matig waren. Zie de [WHO-richtlijn](https://www.who.int/initiatives/behealthy/physical-activity/). Dit is context voor je eigen trend en geen persoonlijk medisch beweegadvies.

### Dashboardstatistieken en historische ZIP-imports

De **Indeling aanpassen**-knop laat je dashboardpanelen en statistiekkaartjes verslepen. Kies **Klaar** om de indeling af te sluiten. De indeling wordt lokaal in die browser opgeslagen; dit verandert de database of andere apparaten niet.

De dashboardpagina opent standaard op **Alles**. Klik op een statistiekvak om de datumreeks te openen met een grafiek en tabel; in dat detailvenster kun je ook 30 dagen, 90 dagen, 1 jaar of alles kiezen. Activiteiten, hardloopafstand en trainingsduur zijn totalen; slaap en HRV zijn gemiddelden van de beschikbare meetdagen; andere vakken tonen vaak de laatste meting. Ontbrekende dagen worden niet verzonnen. De slaapduur gebruikt Garmins totaalduur als die beschikbaar is; anders telt het dashboard diepe, lichte en REM-slaap op. Als je een oude ZIP wilt laten verwerken met het nieuwe totaalduurveld, upload die ZIP opnieuw; de importer werkt records bij en bewaart de overige historie.

De periodeknoppen tonen 30 dagen, 90 dagen, 1 jaar of alle beschikbare geschiedenis. Slaap- en HRV-gemiddelden worden over de gekozen periode berekend; het dashboard vermeldt ook hoeveel meetdagen meetellen.

**Gezondheidssignalen** vergelijken de laatste 14 dagen met de 14 dagen ervoor. **Langetermijnsignalen** vergelijken 90 dagen met de 90 dagen ervoor. Een jaar-op-jaarvergelijking verschijnt pas als er minimaal twee jaar historie beschikbaar is en er genoeg meetdagen zijn. Bij weinig gegevens toont het dashboard dat de vergelijking nog niet kan worden gemaakt. Dit zijn persoonlijke trendvergelijkingen, geen medische beoordeling.

Een volgende Garmin ZIP-import voegt records toe aan de bestaande database of werkt overeenkomende records bij. Eerder geïmporteerde historie wordt niet gewist. Upload periodiek een nieuwe export via dezelfde dashboardknop als je recentere of aanvullende historie wilt verwerken. De ruwe ZIP wordt na verwerking verwijderd; de verwerkte records blijven in SQLite staan.

### Waar staan de bestanden op de server?

- `/opt/garmin-data-src` — projectcode, dashboard, scripts en handleidingen.
- `/opt/garmin-data-venv` — Python-omgeving voor de app en importer.
- `/var/lib/garmin-data/garmin.sqlite3` — lokale database met geïmporteerde metingen en API-snapshots.
- `/var/lib/garmin-data/.config/garmin/connect-personal-api-key` — Garmin Personal API-key.
- `/etc/garmin-data/dashboard.env` — dashboard-logininstellingen.
- Tijdelijke ZIP-uploadbestanden staan tijdens verwerking in `/var/lib/garmin-data/inbox`; ze worden na afloop verwijderd.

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

De stappen- en stress-endpoints van Garmin accepteren maximaal 28 dagen per aanvraag. De sync haalt langere periodes in meerdere stukken op.

Voer de eerste synchronisatie uit:

```sh
sudo systemctl start garmin-sync.service
sudo systemctl status garmin-sync.service --no-pager
sudo journalctl -u garmin-sync.service -n 50 --no-pager
```

Schakel na een succesvolle eerste synchronisatie de dagelijkse timer in:

```sh
sudo systemctl enable --now garmin-sync.timer
systemctl list-timers garmin-sync.timer
```

De standaard dagelijkse sync haalt activiteiten uit de ingestelde recente periode. Wil je oudere activiteiten ophalen zonder alle andere API-datasets opnieuw te laden, gebruik dan de activity-only optie. Kies als startdatum een datum die bij je Garmin-historie past:

```sh
sudo -u garmin-data env HOME=/var/lib/garmin-data PYTHONPATH=/opt/garmin-data-src /opt/garmin-data-venv/bin/python /opt/garmin-data-src/garmin_sync.py --activities-only --start-date 2025-01-01 --end-date "$(date +%F)" --db /var/lib/garmin-data/garmin.sqlite3
sudo systemctl restart garmin-dashboard.service
```

De activiteitssynchronisatie haalt pagina voor pagina op. De datum in dit voorbeeld is een voorbeeld; pas die aan als je Garmin-geschiedenis eerder begint.

De timer haalt dagelijks nieuwe API-samenvattingen op; het dashboard leest die lokale snapshots ook in. De ZIP-import is bedoeld voor historische data en FIT-bestanden; API-sync haalt de Garmin-data op die via de Personal API beschikbaar is. Garmin biedt niet ieder horlogeveld of ieder FIT-detail via de API aan.

## 6. Bijwerken en back-up

Haal nieuwe code op en installeer eventuele bijgewerkte Python-pakketten:

```sh
git -C /opt/garmin-data-src pull --ff-only
sudo /opt/garmin-data-venv/bin/pip install -r /opt/garmin-data-src/requirements.txt
sudo systemctl restart garmin-dashboard.service
```

Maak een versleutelde back-up van `/var/lib/garmin-data/garmin.sqlite3` op een plek die jij beheert. Neem de API-key en dashboard-login alleen mee in een veilige wachtwoordkluis of versleutelde back-up. Zet nooit Garmin-exports, databases, tokens of wachtwoorden in GitHub.
