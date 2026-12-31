# HPE Aruba Instant (IAP) & AOS 10 Access Points für Home Assistant

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/aruba_instant/brand/dark_logo@2x.png">
    <source media="(prefers-color-scheme: light)" srcset="custom_components/aruba_instant/brand/logo@2x.png">
    <img alt="HPE Aruba Instant und AOS 10 Wi-Fi Integrationslogo für Home Assistant" src="custom_components/aruba_instant/brand/logo@2x.png" width="560">
  </picture>
</p>

[English](https://github.com/MixasikM/ha-aruba-instant/blob/main/README.md) | **Deutsch** · [Dokumentations-Website (DE / EN / FR / NL)](https://mixasikm.github.io/ha-aruba-instant/de/)

**Aruba Instant / AOS Wi-Fi** ist eine lokale, über die Home-Assistant-Oberfläche konfigurierbare Integration (`Home Assistant 2026.8+`, getestet ab `2026.11`) als Nachfolger der veralteten integrierten `aruba`-Plattform (Entfernung geplant für `2027.5`). Sie unterstützt **HPE Aruba Networking** Virtual-Controller-Cluster (`IAP` / `AOS 8.4-8.13`) sowie eigenständige oder gruppierte `AOS 10` Access Points (`IAP-205`, `AP-305`, `AP-315`, `AP-325`, `AP-505`, `AP-515`, `AP-635`, `AP-735`). Die Abfrage erfolgt direkt im lokalen Netzwerk per HTTPS REST (`:4343`) oder SSH (`:22`), ohne Aruba Central Cloud.

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MixasikM&repository=ha-aruba-instant&category=integration)
[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=aruba_instant)

[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.8.0%2B-18BCF2.svg)](https://www.home-assistant.io/)
[![GitHub Release](https://img.shields.io/github/v/release/MixasikM/ha-aruba-instant?color=blue)](https://github.com/MixasikM/ha-aruba-instant/releases)
[![Validate (pytest, hassfest, HACS)](https://github.com/MixasikM/ha-aruba-instant/actions/workflows/validate.yml/badge.svg)](https://github.com/MixasikM/ha-aruba-instant/actions/workflows/validate.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/MixasikM/ha-aruba-instant/blob/main/LICENSE)
[![Dokumentation](https://img.shields.io/badge/Doku-Website-0F766E.svg)](https://mixasikm.github.io/ha-aruba-instant/de/)
[![Home Assistant Community](https://img.shields.io/badge/Home%20Assistant-Community%20Forum-41BDF5.svg?logo=home-assistant&logoColor=white)](https://community.home-assistant.io/t/1036287)

> **Hinweis:** Dies ist eine unabhängige, inoffizielle Community-Integration und steht in keiner Verbindung zu Hewlett Packard Enterprise (HPE) oder Aruba Networking. *Aruba*, *Aruba Instant* und *ArubaOS* sind Marken der Hewlett Packard Enterprise Development LP. Nutzung auf eigene Verantwortung.

<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/dashboard-light.png" alt="Home Assistant Dashboard im hellen Design mit Aruba Instant Cluster-Durchsatz, AP-Funkwerten und Gast-WLAN QR-Code" width="880" />
</p>

---

## Funktionen

### Anwesenheitserkennung (`device_tracker`)
- Erkennt verbundene WLAN-Geräte mit einstellbarer `consider_home`-Verzögerung (Standard: `180 s` / 3 Min.), zusätzlich zum Aruba-eigenen Station-Inactivity-Timer (`1000 s` / ~16 Min. Standard auf dem AP). Nach einem Home-Assistant-Neustart starten abwesende Geräte als `not_home` statt `unavailable`, und bis zu 2 kurze Abfrage-Timeouts werden ohne Flattern abgefedert.
- Bereits bei der Einrichtung lassen sich die gewünschten SSIDs auswählen (z. B. nur Heimnetz-SSIDs, ohne IoT- oder Gast-Geräte). Zusätzlich stehen Filter für minimalen SNR-Wert, **Zugewiesene IPv4-Adresse erforderlich (überspringt 0.0.0.0)**, ausgeschlossene MAC-Adressen, Geräte ohne Hostnamen und kabelgebundene Downlink-Clients bereit.
- Jede `device_tracker`-Entität liefert `essid`, `access_point`, `ap_area`, `band`, `channel`, `phy_type`, `signal`, `speed_mbps`, `os`, `role`, `ipv6`, `randomized_mac` sowie Live-Traffic-Werte (`tx_rate_mbps`, `rx_rate_mbps`, `tx_kbps`, `rx_kbps`). Schnell schwankende Werte (`signal`, `speed_mbps`, `tx_rate_mbps`, `rx_rate_mbps`, `tx_kbps`, `rx_kbps`) bleiben in der UI live sichtbar, ohne die Recorder-Datenbank unnötig aufzublähen. Pro getracktem Client sind fünf Basis-Sensoren automatisch aktiv (`access_point`, `area` über den HA-Bereich des verbundenen APs, `ssid`, `ip_address`, `os`); fünf weitere Funk- und Traffic-Sensoren (`signal`, `speed`, `band_channel`, `rx_rate`, `tx_rate`) lassen sich in den Optionen aktivieren. Zusätzlich gibt es den Belegungssensor `binary_sensor.aruba_<cluster>_guests_present` (*Gäste anwesend*) mit MAC-Ausschlussliste (`aruba_instant.exclude_guest_presence_mac`) sowie eine automatische Bereinigung alter Offline-Clients (zusätzlich zum Dienst `aruba_instant.purge_stale_clients`, jeweils mit Schutz für `person.*`-Verknüpfungen). Für Automationen feuert die Integration die Read-Only-Events `aruba_instant_client_roamed`, `aruba_instant_new_client` und `aruba_instant_conductor_changed`.
- Alle Entitäten starten mit `aruba_` (`device_tracker.aruba_*`, `sensor.aruba_*`, `binary_sensor.aruba_*`, `image.aruba_*`, `light.aruba_*`, `update.aruba_*`, `switch.aruba_*`, `button.aruba_*`) und kollidieren nicht mit MikroTik, der Companion App oder Bereichsnamen.

### Cluster-, Access-Point- & RF-Monitoring (Read-Only)
- Live-Telemetrie für Cluster und einzelne APs: Durchsatz (`Mbit/s`), aktiver Conductor / Master-AP, Client-Anzahl pro SSID (inkl. Live-Attributen `rx_kbps`, `tx_kbps` und `total_mbps`) und pro Access Point, AP-CPU (`%`), freier RAM (`MB`), Betriebszeit sowie integrierte Firmware-Update-Entität (`update.aruba_*`).
- Funk- und Uplink-Werte pro Access Point: Funkkanäle, Kanalauslastung (`%`), Sendeleistung (`dBm`), Grundrauschen (`dBm`), Nachbar-/Rogue-APs (`2.4 / 5 / 6 GHz`), Ethernet-Uplink-Geschwindigkeit (inkl. Hinweis unter *Reparaturen*, falls ein AP auf `100 Mbit/s` oder Halbduplex zurückfällt) und Traffic-Zähler (`GB`).
- Funktioniert mit Virtual-Controller-Clustern, einzelnen Instant APs und parallelen Multi-AP-Pools (`AOS 8` / `AOS 10`, auch mit unterschiedlichen Zugangsdaten oder gemischtem REST/SSH). Geschwister-APs im Cluster werden automatisch erkannt und Master-AP-Wechsel verfolgt.

### Gast-WLAN, QR-Code & optionale Steuerung
- **Read-Only wird von der Integration erzwungen:** Im Standardbetrieb führt die Integration ausschließlich lesende `show`-Befehle aus und ändert niemals die AP-Konfiguration. Alle Schreibfunktionen bleiben deaktiviert, solange du **AP- & SSID-Schreibfunktionen aktivieren** in den Optionen nicht ausdrücklich einschaltest.
- **WLAN-QR-Code (`image.aruba_*_qr_code`):** Legt für jede gefundene SSID eine scannbare QR-Code-Entität an. Gast-SSIDs und unter **Zusätzliche SSIDs für WLAN-QR-Codes** ausgewählte SSIDs sind standardmäßig aktiv; alle übrigen SSIDs sind standardmäßig deaktiviert und lassen sich bei Bedarf direkt im Entitätsregister einschalten. Ist die SSID ausgeschaltet, wird der QR-Code automatisch ausgeblendet. Die Klartext-Passwortanzeige ist standardmäßig deaktiviert.
- **Optionale Schreibfunktionen:** Nach Aktivierung stehen SSID-Schalter (`switch.aruba_*_enabled`), Cluster-Status-LEDs (`light.aruba_*_status_leds`), AP-LED-Blinkschalter zum Auffinden einzelner Access Points (`switch.aruba_*_led_blink`), 1-Klick-Passwortwechsel (`xxxx-xxxx-xxxx`) oder eigenes Passwort für Gast-SSIDs (`button.aruba_*_regenerate_password` / `aruba_instant.set_ssid_password`), AP-Neustart-Buttons (`button.aruba_*_reboot`) sowie Firmware-Updates von einem eigenen HTTP/HTTPS-Server (`aruba_instant.upgrade_firmware`) bereit.

### 4 eingebaute Dashboard-Karten & 8 Sprachen
Nach dem Laden der Integration erscheinen vier fertige Karten automatisch unter **„Karte hinzufügen“** mit visuellem Editor (ohne manuelle YAML-Ressourcen). Alle vier sind **reine Web Components ohne externe Karten-Abhängigkeiten** (kein Mushroom, kein `auto-entities`, kein `LitElement` nötig):

1. **Aruba Cluster Card** (`custom:aruba-cluster-card`): Übersicht über Cluster, Master-AP, Firmware-Status, Durchsatz, SSIDs und den Zustand aller APs.
2. **Aruba Access Point Card** (`custom:aruba-ap-card`): Reine Monitoring-Karte ohne Schalter oder Reboot-Buttons für CPU, RAM, Uplink und `2.4 / 5 / 6 GHz`-Funkwerte.
3. **Aruba Wi-Fi QR Card** (`custom:aruba-guest-qr-card`): Reine Kiosk- und Wandtablet-Karte ohne Bedienelemente. Zeigt den scanbaren QR-Code für Gast-SSIDs sowie alle in den Optionen gewählten Zusatz-SSIDs.
4. **Aruba Guest Wi-Fi Control Card** (`custom:aruba-guest-control-card`): Admin-Karte mit Ein/Aus-Schalter für das Gast-WLAN, Gast-Zähler, QR-Vorschau, Kopier-Button und Passwort-Rotation.

Oberfläche, Entitäten und Karten sind vollständig auf **Deutsch** übersetzt (außerdem EN, RU, NL, FR, PL, ES, IT) und enthalten einen anonymisierten Diagnose-Export.

---

## Unterstützte Hardware & Firmware

| Topologie / Modus | Unterstützte Software | Beispiel-Modelle | Transport |
| :--- | :--- | :--- | :--- |
| **Virtual-Controller-Cluster (IAP)** | InstantOS `8.4-8.13` | `IAP-205`, `IAP-215`, `IAP-225`, `IAP-305`, `IAP-315`, `IAP-325`, `IAP-335`, `AP-505`, `AP-515`, `AP-535`, `AP-615`, `AP-635`, `AP-655` | `Auto` (HTTPS REST `:4343` mit SSH-Fallback) oder SSH `:22` |
| **Einzelner Instant AP** | InstantOS `8.4-8.13` | Alle eigenständigen `200` / `300` / `500` / `600` / `700 Series` Instant APs | `Auto`, HTTPS REST `:4343` oder SSH `:22` |
| **Ältere Instant-Cluster** | InstantOS `6.4 / 6.5 / 8.0-8.3` | Ältere `IAP-1xx` / `IAP-2xx` (z. B. `IAP-205`, `IAP-215`, `IAP-225`) | SSH `:22` (mit automatischem SHA-1-KEX-Fallback) |
| **Multi-AP Standalone / `AOS 10`** | `AOS 8` / `AOS 10` ohne Virtual Controller | `AP-505`, `AP-515`, `AP-535`, `AP-615`, `AP-635`, `AP-655`, `AP-735` | Paralleles Polling mehrerer APs (geteilte oder separate Zugangsdaten, REST/SSH gemischt) |

> **Nur lokal (keine Aruba Central Cloud) - nicht für *Aruba Instant On*:** Diese Integration spricht direkt mit Enterprise-/Campus-APs der Serien **HPE Aruba Instant (`AOS 6/8`)** und **`AOS 10`**. Bei über Aruba Central verwalteten `AOS 10` APs mit gesperrter lokaler Konfiguration einfach **SSH Read-Only (`:22`)** wählen. Die Cloud-verwaltete SMB-Serie **Aruba Instant On** bietet diese lokalen Schnittstellen nicht und wird nicht unterstützt.
>
> **Sicher neben Aruba IoT & BLE:** Die normale Abfrage arbeitet rein lesend und verändert keine bestehenden IoT-Funkprofile oder BLE-WebSocket-Streams.

---

## Installation

### Option 1: Home Assistant Marketplace / HACS (empfohlen)

1. Oben auf den **My Home Assistant**-Button klicken, oder in Home Assistant **Einstellungen -> Marketplace** (bzw. **HACS -> Integrationen**) öffnen.
2. Nach **Aruba Instant / AOS Wi-Fi** suchen und installieren (`Home Assistant 2026.8.0+`).
3. Danach direkt mit der Einrichtung fortfahren *(ein Neustart ist nur beim Update einer bereits geladenen Version nötig)*.

> **Falls der Katalog-Index lokal noch nicht synchronisiert ist:** In **Marketplace** / **HACS** oben rechts über das Menü -> **Benutzerdefinierte Repositories** die URL `https://github.com/MixasikM/ha-aruba-instant` mit der Kategorie **Integration** hinzufügen.

### Option 2: Manuelle Installation

1. Das aktuelle Release unter [GitHub Releases](https://github.com/MixasikM/ha-aruba-instant/releases) herunterladen.
2. Den Ordner `custom_components/aruba_instant` nach `/config/custom_components/aruba_instant` kopieren.
3. Home Assistant (`2026.8.0+`) neu starten.

---

## Einrichtung & wichtige Hinweise

1. **Einstellungen -> Geräte & Dienste -> Integration hinzufügen** öffnen und **Aruba Instant / AOS Wi-Fi** wählen.
2. Topologie auswählen (**Virtual-Controller-Cluster / Einzel-AP** oder **Mehrere eigenständige / AOS 10 APs**), IP/Hostname und Zugangsdaten eingeben.
3. Ist die REST-API (`:4343`) auf dem AP noch deaktiviert, fragt die Integration ausdrücklich nach, bevor sie `allow-rest-api` per CLI aktiviert. Alternativ lässt sich ohne jede AP-Änderung der reine **SSH Read-Only (`:22`)**-Modus wählen (AP-seitige `read-only`-Konten funktionieren über SSH `:22` für das Monitoring, während HTTPS REST `:4343` ein Admin-Konto erfordert).
4. Gewünschte SSIDs und Filter festlegen (jederzeit später unter **Konfigurieren** anpassbar).

### Private / zufällige WLAN-MAC-Adressen
Da die Anwesenheitserkennung über die MAC-Adresse arbeitet, erzeugen iOS, Android, Windows und macOS standardmäßig pro SSID zufällige MAC-Adressen. Für eine zuverlässige Erkennung im Heimnetz empfiehlt es sich, für die getrackte(n) Heim-SSID(s) die **Private WLAN-Adresse** auf *Aus* bzw. *Geräte-MAC verwenden* zu stellen und Gast- sowie IoT-SSIDs im Filter abgewählt zu lassen.

### Umstieg von der alten `platform: aruba`
Falls zuvor noch die alte YAML-Plattform genutzt wurde (`Entfernung geplant für 2027.5`): `platform: aruba` aus `configuration.yaml` entfernen, **Aruba Instant / AOS Wi-Fi** über die Oberfläche einrichten und die neuen `device_tracker.aruba_*`-Entitäten den jeweiligen `person.*`-Profilen zuordnen.

---

## Vollständige Dokumentation & Support

- **Dokumentations-Website (DE / EN / FR / NL):** [mixasikm.github.io/ha-aruba-instant/de/](https://mixasikm.github.io/ha-aruba-instant/de/)
- **Ausführliche Dokumentation (Englisch):** Die vollständige Liste aller Entitäten, YAML-Beispiele für alle 4 Lovelace-Karten, Screenshots im Dark Mode und ausführliches Troubleshooting findest du in der [englischen README.md](https://github.com/MixasikM/ha-aruba-instant/blob/main/README.md).
- **Fragen & Austausch:** [Home Assistant Community Forum](https://community.home-assistant.io/t/1036287)
- **Fehler melden & Ideen:** [GitHub Issues](https://github.com/MixasikM/ha-aruba-instant/issues)
- **Lizenz:** [Apache License 2.0](https://github.com/MixasikM/ha-aruba-instant/blob/main/LICENSE) ([NOTICE](https://github.com/MixasikM/ha-aruba-instant/blob/main/NOTICE))
