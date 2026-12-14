# Garmin Data

Een privé Garmin-dashboard voor je Debian-server. GitHub bewaart alleen de code en handleidingen; Garmin-exports, meetgegevens, API-sleutel en SQLite-database blijven op je eigen server.

Voor een overdracht of onafhankelijke AI-review: [projectstatus, ontwikkelgeschiedenis en audit-checklist](docs/ai-audit-context.md).

## Wat je krijgt

- Een lokaal dashboard met activiteiten, slaap, HRV, herstel, dagelijkse metingen en beschikbare trainingsstatistieken.
- Import van Garmin Connect ZIP-exports, inclusief samenvattingen en geselecteerde FIT-gegevens.
- Een aparte, optionele Garmin Personal API-synchronisatie voor de datasets die Garmin via de API beschikbaar maakt.
- Een lokale SQLite-database waarop je later scripts of AI-tools op je eigen server kunt aansluiten.

Het dashboard filtert accountgegevens en GPS-locaties bij ZIP-import. De oorspronkelijke ZIP wordt na verwerking verwijderd. De app heeft een eigen login en is bedoeld voor toegang via je thuisnetwerk of privé-Tailscale; stel geen openbare router-port-forward in.

## Op de server installeren

De complete stap-voor-stap handleiding staat in [docs/debian-server.md](docs/debian-server.md). Kort samengevat:

1. Clone deze repository naar `/opt/garmin-data-src` op je Debian-server.
2. Installeer de Python-pakketten uit `requirements.txt`.
3. Maak zelf een dashboardgebruikersnaam en wachtwoord in `/etc/garmin-data/dashboard.env`.
4. Start `garmin-dashboard.service`.
5. Open `http://SERVER-IP:8097`, log in en upload je Garmin Connect ZIP-export.

De API-sync is optioneel. Sla de Garmin Personal API-key alleen op in `/var/lib/garmin-data/.config/garmin/connect-personal-api-key` en schakel de bestaande `garmin-sync.timer` in als je dagelijkse updates wilt.

## Welke data kan mee?

Een ZIP-export kan historische activiteiten, dagelijkse samenvattingen, slaap, gezondheidsmetingen, trainingsgereedheid en FIT-bestanden bevatten. De precieze inhoud verschilt per export en apparaat. De importer bewaart toegestane samenvattingsvelden en geselecteerde metingen uit FIT-bestanden; niet elk detailveld verschijnt als dashboardstatistiek.

De Garmin Personal API kan nieuwe beschikbare gegevens ophalen. Garmin biedt niet alle horlogegegevens of ruwe FIT-details via de API aan. Daarom is een ZIP-export de basis voor de historische import en is API-sync een aanvullende bron.

## Lokale bestanden

- Database: `/var/lib/garmin-data/garmin.sqlite3`
- Tijdelijke ZIP-inbox: `/var/lib/garmin-data/inbox/` (wordt na verwerking geleegd)
- Garmin API-key: `/var/lib/garmin-data/.config/garmin/connect-personal-api-key`
- Dashboard-logininstellingen: `/etc/garmin-data/dashboard.env`

Deze bestanden horen nooit in GitHub. Ze worden door de Git-ignore-regels uitgesloten.

## Ontwerp

De structuur van het dashboard is geïnspireerd op dagelijkse rapporten, activiteitdetails en trendlijnen uit [GarminDB](https://github.com/tcgoetz/GarminDB). De eigen kleuren, pagina-indeling en componenten staan in [DESIGN.md](DESIGN.md).
