# HPE Aruba Instant (IAP) & AOS 10 Wi-Fi Access Points for Home Assistant

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/aruba_instant/brand/dark_logo@2x.png">
    <source media="(prefers-color-scheme: light)" srcset="custom_components/aruba_instant/brand/logo@2x.png">
    <img alt="HPE Aruba Instant and AOS 10 Wi-Fi integration logo for Home Assistant" src="custom_components/aruba_instant/brand/logo@2x.png" width="560">
  </picture>
</p>

**English** | [Deutsch](https://github.com/MixasikM/ha-aruba-instant/blob/main/README.de.md) · [Documentation Website (EN / DE / FR / NL)](https://mixasikm.github.io/ha-aruba-instant/)

**Aruba Instant / AOS Wi-Fi** is a local, UI-configured Home Assistant integration (`2026.8+`, tested on `2026.11+`) replacing the legacy built-in `aruba` integration (scheduled for removal in `2027.5`). It works with **HPE Aruba Networking** Virtual Controller clusters (`IAP` / `AOS 8.4-8.13`) and standalone or pooled `AOS 10` access points (`AP-305`, `AP-325`, `AP-505`, `AP-515`, `AP-635`, `200`-`700 Series`) over local HTTPS REST or SSH (no Aruba Central cloud required). It provides Wi-Fi presence tracking, AP radio and Ethernet telemetry, Guest and selected-SSID Wi-Fi QR sharing, 4 built-in dashboard cards, redacted diagnostics, and 8 languages.

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MixasikM&repository=ha-aruba-instant&category=integration)
[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=aruba_instant)

[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.8.0%2B-18BCF2.svg)](https://www.home-assistant.io/)
[![GitHub Release](https://img.shields.io/github/v/release/MixasikM/ha-aruba-instant?color=blue)](https://github.com/MixasikM/ha-aruba-instant/releases)
[![Validate (pytest, hassfest, HACS)](https://github.com/MixasikM/ha-aruba-instant/actions/workflows/validate.yml/badge.svg)](https://github.com/MixasikM/ha-aruba-instant/actions/workflows/validate.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
<!-- ha-marketplace:exclude-end -->
[![Documentation](https://img.shields.io/badge/Docs-Website-0F766E.svg)](https://mixasikm.github.io/ha-aruba-instant/)
[![Home Assistant Community](https://img.shields.io/badge/Home%20Assistant-Community%20Forum-41BDF5.svg?logo=home-assistant&logoColor=white)](https://community.home-assistant.io/t/1036287)

> **Disclaimer:** This is an independent, unofficial community integration and is not affiliated with, endorsed by, or sponsored by Hewlett Packard Enterprise (HPE) or Aruba Networking. *Aruba*, *Aruba Instant*, *ArubaOS*, and related product names are trademarks of Hewlett Packard Enterprise Development LP. Use at your own risk.

<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/dashboard-light.png" alt="Home Assistant Lovelace light mode dashboard showing Aruba Instant cluster throughput, AP RF telemetry, and Guest Wi-Fi QR code" width="880" />
</p>

---

## Features

### Presence & Device Tracking (`device_tracker`)
- Tracks connected Wi-Fi clients with configurable `consider_home` hysteresis (`180s` default) to bridge brief phone sleep. Away devices restore as `not_home` on startup instead of `unavailable`, and up to 2 brief poll timeouts are tolerated without flapping.
- Pre-selects your SSIDs during setup so IoT or guest networks can be excluded, with additional filters for **Minimum SNR**, **Require assigned IPv4 (skips 0.0.0.0)**, **Excluded MAC addresses**, unnamed clients, and **Include wired AP downlink clients**.
- Exposes roaming and traffic attributes (`essid`, `access_point`, `ap_area`, `band`, `channel`, `phy_type`, `signal`, `speed_mbps`, `os`, `role`, `ipv6`, `randomized_mac`, plus live `tx_rate_mbps`, `rx_rate_mbps`, `tx_kbps`, `rx_kbps`) while keeping fast-changing signal, link speed, and traffic values out of Recorder history. Five core per-client sensors (`access_point`, `area`, `ssid`, `ip_address`, `os`) are enabled by default for tracked clients, with five more radio and traffic sensors (`signal`, `speed`, `band_channel`, `rx_rate`, `tx_rate`) available in Options. Also adds a `guests_present` occupancy sensor with MAC exclusions (`aruba_instant.exclude_guest_presence_mac`) and safe tracker cleanup (`aruba_instant.purge_stale_clients`, protecting `person.*`-linked trackers).
- Every entity uses an `aruba_` prefix (`device_tracker.aruba_*`, `sensor.aruba_*`, `binary_sensor.aruba_*`, `image.aruba_*`, `update.aruba_*`, `switch.aruba_*`, `button.aruba_*`) so trackers stay separate from MikroTik, mobile app, or area-named entities.

### Cluster & Access Point Telemetry (Read-Only)
- Monitors cluster and per-AP throughput (`Mbit/s`), active Conductor / Master AP, per-SSID client counts (with live unrecorded `rx_kbps`, `tx_kbps`, and `total_mbps` attributes), AP CPU `%` and free RAM (`MB`), Ethernet uplink speed (`Mbit/s`, port, duplex, CRC errors, with automatic Repairs alerts if an uplink drops to `100 Mbit/s` or half duplex), lifetime `RX`/`TX` counters (`GB`), `2.4 / 5 / 6 GHz` channel utilization, active channels, TX power (`dBm`), noise floor (`dBm`, `2 dB` deadband filtered), neighboring/rogue AP counts, AP uptime, and firmware update status.
- Works with Virtual Controller clusters, single standalone APs, and Multi-AP `AOS 8` / `AOS 10` pools over HTTPS REST (`:4343`) or SSH (`:22`). Sibling cluster APs are discovered automatically, Master AP failovers are followed, unplugged allowlisted APs stay marked offline (`off`), and decommissioned APs are removed cleanly.

### AP & Guest Wi-Fi Management (Opt-In Controls & QR)
- **Read-only mode is enforced by the integration:** Standard polling only runs `show` commands and never changes your AP configuration. All write controls stay disabled unless you explicitly turn on **Enable AP & SSID write controls** in Options.
- **Wi-Fi QR Code (`image.aruba_*_qr_code`):** Registers a scannable Wi-Fi QR PNG entity for every discovered SSID. Guest SSIDs and networks selected under **Additional SSIDs for Wi-Fi QR codes** are enabled by default; all other SSIDs are registered disabled by default in the Entity Registry so you can enable any SSID manually. Hides the QR image while the SSID is off, and keeps cleartext password display off by default.
- **Opt-in controls:** Enabling **Enable AP & SSID write controls** adds per-SSID broadcast switches (`switch.aruba_*_enabled`), random `xxxx-xxxx-xxxx` or custom Guest Wi-Fi password rotation (`button.aruba_*_regenerate_password` and `aruba_instant.set_ssid_password`), AP reboot buttons (`button.aruba_*_reboot`), and self-hosted firmware upgrades (`aruba_instant.upgrade_firmware`).

### Built-in Dashboard Cards (4 Cards, 8 Languages)
Four cards are registered automatically in Home Assistant's **Add Card** picker with visual editors and no manual YAML resources. All four are **plain Web Components with zero external card dependencies** (no Mushroom, `auto-entities`, or `LitElement` required):

1. **Aruba Cluster Card** (`custom:aruba-cluster-card`): Cluster/site overview showing active Conductor/Master AP, firmware and update badge, live inbound/outbound throughput (`Mbit/s`), per-SSID client counts, and AP health (`1G`/`2.5G` vs `100M` uplink indicator, CPU `%`, channels, clients).
2. **Aruba Access Point Card** (`custom:aruba-ap-card`): Read-only physical AP telemetry card (no switches or reboot buttons) with online/role status, uptime, degraded uplink banner, clients, CPU `%`, free RAM, uplink details, and a `2.4 / 5 / 6 GHz` RF table.
3. **Aruba Wi-Fi QR Card** (`custom:aruba-guest-qr-card`): Read-only wall-tablet kiosk card with no switches, buttons, or popups. Displays a scannable Wi-Fi QR code for Guest SSIDs and any SSID selected under **Additional SSIDs for Wi-Fi QR codes** in Options, hides the image when the SSID is off, and shows the password badge only when enabled in Options.
4. **Aruba Guest Wi-Fi Control Card** (`custom:aruba-guest-control-card`): Admin card with an On/Off Guest Wi-Fi toggle, connected guest counter, compact QR preview with 1-click password copy, 2-step confirmed random `xxxx-xxxx-xxxx` rotation, and a custom WPA password form.

All UI flows, entity names, and dashboard cards are translated into **8 languages**: English, Deutsch, Русский, Nederlands, Français, Polski, Español, and Italiano.

---

## Supported Aruba Hardware & Firmware

| Topology / Mode | Supported Software | Example AP Models | Transport Options |
| :--- | :--- | :--- | :--- |
| **Virtual Controller Cluster (IAP)** | InstantOS `8.4-8.13` | `IAP-205`, `IAP-215`, `IAP-225`, `IAP-305`, `IAP-315`, `IAP-325`, `IAP-335`, `AP-505`, `AP-515`, `AP-535`, `AP-615`, `AP-635`, `AP-655` | `Auto` (HTTPS REST `:4343` with SSH `:22` fallback) or SSH `:22` |
| **Single Standalone Instant AP** | InstantOS `8.4-8.13` | Any standalone `200` / `300` / `500` / `600` / `700 Series` Instant AP | `Auto`, HTTPS REST `:4343`, or SSH `:22` |
| **Older Instant Clusters** | InstantOS `6.4 / 6.5 / 8.0-8.3` | Legacy `IAP-1xx` / `IAP-2xx` (e.g., `IAP-205`, `IAP-215`, `IAP-225`) | SSH `:22` (`asyncssh` with automatic SHA-1 KEX fallback) |
| **Multi-AP Standalone / `AOS 10`** | `AOS 8` / `AOS 10` APs (no Virtual Controller) | `AP-505`, `AP-515`, `AP-535`, `AP-615`, `AP-635`, `AP-655`, `AP-735` | Parallel Multi-AP polling across AP hosts (shared or per-AP credentials, mixed REST/SSH nodes) |

> **Local Only (No Aruba Central Cloud Needed) - Not for *Instant On*:** This integration connects directly to enterprise/campus **HPE Aruba Instant (`AOS 6/8`)** and **`AOS 10`** APs over local HTTPS REST (`:4343`) or SSH (`:22`). On Central-managed `AOS 10` APs where local config changes are locked, select **SSH Read-Only (`:22`)**. Cloud-managed **Aruba Instant On** SMB APs do not expose these local interfaces and are not supported.
>
> **Safe alongside Aruba IoT & BLE Telemetry:** Standard polling never alters IoT radio profiles or BLE WebSocket telemetry streams configured on your APs.

---

<!-- ha-marketplace:exclude-start -->
## Installation

### Option 1: Home Assistant Marketplace / HACS (Recommended)

Click the button below to open **Aruba Instant / AOS Wi-Fi** directly in your Home Assistant instance:

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=MixasikM&repository=ha-aruba-instant&category=integration)

Or install it from the default catalog in the Home Assistant UI:
1. Open **Settings -> Marketplace** (or **HACS -> Integrations**).
2. Search for **Aruba Instant / AOS Wi-Fi** and install it (`Home Assistant 2026.8.0+`).
3. Proceed to **Setup & Configuration** below *(restarting Home Assistant is only needed when updating an already loaded version)*.

> **Fallback - Custom Repository:** If your local catalog index has not synced yet, open **Settings -> Marketplace** (or **HACS -> Integrations**) -> top-right menu -> **Custom repositories**, add `https://github.com/MixasikM/ha-aruba-instant` with category **Integration**, and install **Aruba Instant / AOS Wi-Fi**.

### Option 2: Manual Installation

1. Download the latest release from [GitHub Releases](https://github.com/MixasikM/ha-aruba-instant/releases).
2. Copy `custom_components/aruba_instant` into your Home Assistant `/config/custom_components/aruba_instant` directory.
3. Restart Home Assistant (`2026.8.0+`).

---
<!-- ha-marketplace:exclude-end -->

## Setup & Configuration

1. Go to **Settings -> Devices & Services -> Add Integration** and search for **Aruba Instant / AOS Wi-Fi**.
2. Choose your topology:
   - **Virtual Controller cluster or Single AP**: enter your Virtual Controller VIP (recommended for Instant clusters) or standalone AP IP/hostname.
   - **Multiple Standalone / AOS 10 APs (no Virtual Controller)**: set a **Network / site name** and add each AP IP or hostname for parallel polling. Supports shared credentials (prompting automatically per AP if one uses a different password) or **Access Points use different credentials**, mixed REST/SSH nodes, and **Reconfigure** later to add, edit, or remove APs without breaking `person.*` links.
3. Select **Transport mode** (**Auto**, **HTTPS REST API (`:4343`)**, or **SSH Read-Only (`:22`)**), enter credentials, and optionally adjust **Advanced network settings** (**HTTPS REST port** `4343`, **SSH port** `22`, **Verify SSL certificate** `false` by default, **Legacy SSH algorithm fallback** `false`).
   - *Tip for `AOS 10` / Aruba Central-managed APs:* Central-managed or read-only accounts cannot enable local REST settings via CLI. Select **SSH Read-Only (`:22`)** directly.
4. If the AP's REST API is disabled, the setup flow offers to enable it with your explicit confirmation or continue in read-only SSH mode.
5. Configure **SSID & client tracking filters** (also editable live anytime via **Configure**):
   - **Tracked SSIDs**: pre-selected from discovered networks; leave empty to track all SSIDs, keep only human/client SSIDs selected to exclude IoT SSIDs, or type custom/scheduled SSIDs
   - **Unselected SSID behavior**: **Ignore completely (do not create entities)** vs. **Create disabled in Entity Registry**
   - **Automatically track newly discovered clients**: default `true`
   - **Track clients without a hostname**: default `true`
   - **Include wired AP downlink clients**: default `false`
   - **Require assigned IPv4 (skips 0.0.0.0)**: default `false`
   - **Minimum SNR signal threshold**: default `0` (disabled; range `0-99`)
   - **Excluded MAC addresses**: comma-separated MAC list
   - **Enable detailed per-client radio & traffic sensors (Signal, Speed, Band & channel, RX/TX rate)**: default `false` (core client sensors `Access Point`, `Area`, `SSID`, `IP`, and `OS` are enabled automatically for tracked clients; this option enables the five detailed radio and traffic sensors by default too)
   - **Enable AP & SSID write controls**: default `false` (keep off for read-only polling; opt-in enables SSID toggle switches, cluster status LEDs, per-AP LED blink, AP reboot buttons, Guest Wi-Fi password rotation, and firmware upgrade actions)
   - **Show plaintext Guest Wi-Fi password on QR code**: default `false` (when enabled, renders SSID and cleartext password below the QR image and exposes a live unrecorded `password` attribute while the SSID is active)
   - **Additional SSIDs for Wi-Fi QR codes**: optional extra SSIDs that should expose a QR code entity even if configured under Aruba network type `employee`
   - **Polling interval (seconds)**: default `15s` (range `5-300s`)
   - **Consider home duration (seconds)**: default `180s` (range `0-1800s`)
   - **Auto-purge stale offline clients (days)**: default `0` (disabled; range `0-365`; periodically removes offline trackers not seen for the chosen number of days while protecting `person.*`-linked trackers)
   - **MACs excluded from Guests Present sensor**: optional comma-separated MAC addresses of permanent devices on your Guest SSID that should not trigger `binary_sensor.aruba_<cluster>_guests_present`

<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/setup-consent-multi-ap.png" alt="Home Assistant Aruba Instant setup dialog for explicit allow-rest-api consent and Multi-AP AOS 10 configuration" width="860" />
</p>

---

## Entities, Sensors & Device Tracker Attributes

All entities start with an **`aruba_`** prefix (`device_tracker.aruba_*`, `sensor.aruba_*`, `binary_sensor.aruba_*`, `image.aruba_*`, `light.aruba_*`, `update.aruba_*`, `button.aruba_*`, `switch.aruba_*`) so they never collide with other trackers or area-prefixed entities.

On the **Devices & Services** page, the hub and Access Points are grouped under **Cluster & Access Points**, while tracked Wi-Fi devices stay neatly separated in a collapsible **Wi-Fi Clients** section:

<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/integration-subentries.png" alt="Home Assistant Aruba Instant integration devices grouped into Cluster & Access Points and Wi-Fi Clients" width="860" />
</p>

### Presence & Client Tracking (`device_tracker.aruba_<client>`)
- **State:** `home` / `not_home` (away devices are restored at startup as `not_home` rather than `unavailable`; up to 2 brief poll timeouts keep the last known state before marking `unavailable`)
- **Attributes:** `essid`, `access_point`, `ap_area`, `band` (`2.4 GHz` / `5 GHz` / `6 GHz` / `Wired`), `channel`, `phy_type`, `signal` (SNR dB), `speed_mbps`, `os`, `role`, `ipv6`, `randomized_mac`, and live traffic rates `tx_rate_mbps`, `rx_rate_mbps`, `tx_kbps`, `rx_kbps` (`signal`, `speed_mbps`, `tx_rate_mbps`, `rx_rate_mbps`, `tx_kbps`, and `rx_kbps` stay live in the UI without being written to Recorder history)
- **Per-client diagnostic sensors:** Five core sensors are enabled by default for tracked clients: `sensor.aruba_<client>_access_point`, `sensor.aruba_<client>_area` (auto-enabled once at least one AP has a Home Assistant Area assigned), `sensor.aruba_<client>_ssid`, `sensor.aruba_<client>_ip_address`, and `sensor.aruba_<client>_os`. Five opt-in radio and traffic sensors (`signal`, `speed`, `band_channel`, `rx_rate`, `tx_rate`) can be enabled by default in Options.

> **Two-stage departure timing (`1000s (~16 min) + 180s (3 min)`):** When a Wi-Fi client leaves without sending an explicit 802.11 deauth frame, departure detection happens in two steps: (1) Aruba InstantOS keeps the client in its active table until the SSID's station inactivity timer expires (`inactivity-timeout` under `wlan ssid-profile`, `1000s` / `~16 min` default), and (2) Home Assistant's **Consider home duration** (`180s` / `3 min` default in **Configure**) adds a short grace period after the client drops from the AP table. Both timers can be tuned independently.

#### Handling Private / Randomized Wi-Fi MAC Addresses

Wi-Fi presence tracking identifies clients by MAC address. Modern mobile and desktop OSes often generate a separate **private (randomized) MAC** for each SSID, or periodically rotate it, which can cause the same phone to appear as multiple `device_tracker.aruba_*` entities when switching between home SSIDs (for example, a main `5 GHz` SSID and a separate `2.4 GHz` SSID).

For reliable single-tracker presence on your trusted home network(s), disable MAC randomization for each tracked home SSID:
- **iOS / iPadOS:** **Settings -> Wi-Fi** -> tap **`ⓘ`** next to the network -> **Private Wi-Fi Address** -> **Off** *(or **Fixed** if the device only ever uses one home SSID)*
- **Android:** **Settings -> Wi-Fi** -> open your network's settings -> **Privacy** -> **Use device MAC** *(wording varies slightly by vendor)*
- **Windows / macOS:** Turn off **Random hardware addresses** (Windows) or **Private Wi-Fi Address** (macOS) for your home Wi-Fi profile

**Tips with this integration:**
- Leave Guest and IoT SSIDs unchecked in **Tracked SSIDs** so visitor devices with rotating MACs never clutter your trackers.
- If you prefer keeping per-SSID fixed private MACs on two home SSIDs, link both `device_tracker.aruba_*` entities to the same Home Assistant **`person.*`** (a person stays `home` as long as any linked tracker is `home`).
- Any unwanted rotating MAC can be filtered out in **Configure -> Excluded MAC addresses**.

### Cluster, Access Point & Management Entities

<details>
<summary>Expand full list of Hub, Access Point, QR, Switch, Button, and Service entities</summary>

#### Cluster / Site Hub (`Aruba <Cluster / Site>`)
- `sensor.aruba_<cluster>_total_clients`: Total active clients across the cluster/site
- `sensor.aruba_<cluster>_throughput_in` / `sensor.aruba_<cluster>_throughput_out`: Aggregate inbound/outbound wireless throughput (`Mbit/s`, with live unrecorded `throughput_bps` and `frames_fps` attributes)
- `sensor.aruba_<cluster>_master_ap`: Current Conductor / Master AP name *(Virtual Controller / Cluster mode only)*
- `sensor.aruba_<cluster>_firmware`: Active primary firmware build with `backup_firmware`, `image_classes`, `model_version`, `last_reboot_cause`, `upgrade_in_progress`, and `drt_version` attributes *(Virtual Controller / Cluster mode only)*
- `update.aruba_<cluster>_firmware`: Built-in Home Assistant update entity for cluster firmware (`on`, `off`, or `unknown` when offline / check unavailable). Shows installed vs. available versions, backup partition, live upgrade progress, and direct HPE InstantOS `8.6` / `8.10+` release notes links *(Virtual Controller / Cluster mode only)*
- `binary_sensor.aruba_<cluster>_guests_present`: Occupancy sensor reporting whether any non-excluded client is connected to a Guest SSID (created when a Guest SSID exists; exposes `guest_count`, `guest_clients`, `excluded_macs_count`, and unrecorded `guest_details` / `excluded_guest_details`)
- `sensor.aruba_<cluster>_ssid_<ssid>_clients`: Active client count per discovered SSID (with live unrecorded `rx_kbps`, `tx_kbps`, and `total_mbps` attributes)

#### Access Point Devices (`Aruba <AP>`)
- `binary_sensor.aruba_<ap>_online`: Reachability / online status in the cluster or Multi-AP pool (`ip_address`, `mac_address`, `serial_number`, `model`, `ap_class`, `is_conductor` attributes)
- `binary_sensor.aruba_<ap>_conductor`: Diagnostic indicator showing whether this AP currently holds the Conductor / Master role
- `sensor.aruba_<ap>_ip_address`: AP management IPv4/IPv6 address *(diagnostic; retained when an AP temporarily goes offline)*
- `sensor.aruba_<ap>_clients`: Connected clients on this AP
- `sensor.aruba_<ap>_cpu_utilization`: AP CPU utilization (`%`)
- `sensor.aruba_<ap>_memory_free`: AP free RAM (`MB`)
- `sensor.aruba_<ap>_throughput_in` / `sensor.aruba_<ap>_throughput_out`: Per-AP wireless throughput (`Mbit/s`)
- `sensor.aruba_<ap>_uplink_speed`: Negotiated Ethernet uplink speed (`Mbit/s`, with live unrecorded `uplink_port`, `duplex`, and `rx_crc_errors` attributes; raises an automatic **Repairs** warning if an online AP drops below `1000 Mbit/s` or negotiates `half` duplex)
- `sensor.aruba_<ap>_rx_total` / `sensor.aruba_<ap>_tx_total`: Lifetime Ethernet uplink received/transmitted traffic (`GB`, lifetime counter)
- `sensor.aruba_<ap>_5ghz_utilization` / `sensor.aruba_<ap>_2_4ghz_utilization` / `sensor.aruba_<ap>_6ghz_utilization`: Radio channel utilization (`%`, 6 GHz created only when present)
- `sensor.aruba_<ap>_5ghz_channel` / `sensor.aruba_<ap>_2_4ghz_channel` / `sensor.aruba_<ap>_6ghz_channel`: Active radio channels *(diagnostic, recorded for ARM channel history)*
- `sensor.aruba_<ap>_5ghz_tx_power` / `sensor.aruba_<ap>_2_4ghz_tx_power` / `sensor.aruba_<ap>_6ghz_tx_power`: Radio transmit power (`dBm`, state-change recorded)
- `sensor.aruba_<ap>_5ghz_noise_floor` / `sensor.aruba_<ap>_2_4ghz_noise_floor` / `sensor.aruba_<ap>_6ghz_noise_floor`: Radio noise floor (`dBm`, `2 dB` deadband filtered)
- `sensor.aruba_<ap>_interfering_aps`: Neighboring AP count detected by ARM (`rogue_aps` attribute)
- `sensor.aruba_<ap>_firmware`: Active AP firmware build (`backup_firmware`, `ap_class`, `upgrade_status`, `upgrade_error`, `serial_number`, `mac_address` attributes)
- `sensor.aruba_<ap>_uptime`: AP last boot timestamp (`timestamp`, diagnostic; suppresses up to `120s` drift, includes `last_reboot_cause` attribute)

#### AP & Guest Wi-Fi Management (QR, Opt-In Controls & Services)
- `image.aruba_<cluster>_ssid_<ssid>_qr_code`: Dynamic Wi-Fi QR code PNG registered for every discovered SSID (enabled by default for Guest and opted-in SSIDs, disabled by default for others; manually enabled entities stay enabled across reloads; reports `unavailable` while the SSID is disabled)
- `light.aruba_<cluster>_status_leds`: Opt-in cluster AP status LEDs toggle (`on` = normal LEDs, `off` = LED quiet mode / `led-off`; created only when **Enable AP & SSID write controls** is enabled)
- `switch.aruba_<cluster>_ssid_<ssid>_enabled`: Opt-in SSID broadcast toggle *(created only when **Enable AP & SSID write controls** is enabled)*
- `switch.aruba_<ap>_led_blink`: Opt-in per-AP LED blink switch (`ap-leds blink` / `ap-leds normal`) to physically locate an AP *(created only when **Enable AP & SSID write controls** is enabled)*
- `button.aruba_<cluster>_ssid_<guest>_regenerate_password`: Opt-in 1-click Guest Wi-Fi random `xxxx-xxxx-xxxx` password rotation *(created for Guest SSIDs when **Enable AP & SSID write controls** is enabled)*
- `button.aruba_<ap>_reboot`: Opt-in AP restart button *(created only when **Enable AP & SSID write controls** is enabled)*
- `aruba_instant.purge_stale_clients`: Inspect (`dry_run: true` default) or clean up stale `device_tracker.aruba_*` entries older than `stale_days` (optionally filtered by `ssid`). Uses persistent `last_seen` storage and protects trackers bound to `person.*` entities (`skip_person_bound: true` default).
- `aruba_instant.set_ssid_password`: Set a custom 8-63 character WPA passphrase (or omit `password` to generate a random `xxxx-xxxx-xxxx` passphrase) on a Guest SSID and refresh its QR code immediately *(requires **Enable AP & SSID write controls** enabled; protects non-guest SSIDs unless `allow_non_guest: true` is set)*.
- `aruba_instant.upgrade_firmware`: Trigger an InstantOS upgrade from a self-hosted HTTP/HTTPS firmware URL *(requires **Enable AP & SSID write controls** enabled)*.
- `aruba_instant.exclude_guest_presence_mac`: Add (or remove with `remove: true`) a client MAC address from the `Guests present` exclusion list so permanent devices on a Guest SSID do not trigger occupancy.

#### Home Assistant Events (Read-Only)
- `aruba_instant_client_roamed`: Fired when a tracked client moves between access points or switches SSIDs
- `aruba_instant_new_client`: Fired when a new client is discovered by the integration
- `aruba_instant_conductor_changed`: Fired when the cluster Conductor / Master AP changes

</details>

<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/firmware-update-repairs.png" alt="Home Assistant Aruba InstantOS firmware update dialog and automatic Ethernet uplink Repairs notification" width="860" />
</p>

---

## Built-in Dashboard Cards (Lovelace)

All 4 cards register automatically in **Add Card** as plain Web Components (zero Mushroom, `auto-entities`, or `LitElement` dependencies) with visual editors in 8 languages.

<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/cards-guest-wifi.png" alt="Aruba Wi-Fi QR Kiosk Lovelace card and Guest Wi-Fi Control card in Home Assistant" width="840" />
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/card-picker-editor.png" alt="Home Assistant Lovelace Add Card picker and visual editor for Aruba Instant dashboard cards" width="880" />
</p>

<details>
<summary>Show YAML configuration examples for all 4 dashboard cards</summary>

```yaml
# 1. Cluster / Site Overview Card
type: custom:aruba-cluster-card
hub_device_id: ""        # optional; auto-detects first Aruba Hub when omitted
title: ""                # optional custom title
show_ssids: true         # default: true
show_aps: true           # default: true
allow_more_info: true    # default: true

# 2. Read-Only Access Point Card
type: custom:aruba-ap-card
ap_name: AP-Lobby        # optional (or ap_device_id / ap_entity); auto-detects first AP
title: ""                # optional custom title
compact: false           # default: false
allow_more_info: true    # default: true

# 3. Wall-Tablet / Kiosk Wi-Fi QR Card (read-only: no switches/buttons/popups)
type: custom:aruba-guest-qr-card
entity: image.aruba_maincluster_ssid_guest_wifi_qr_code  # optional; auto-detects first Guest or opted-in QR
title: ""                # optional custom title
subtitle: ""             # optional custom subtitle
show_clients: false      # default: false
show_password_chip: true # default: true (shown only when enabled in Integration Options)

# 4. Admin Guest Wi-Fi Control Card
type: custom:aruba-guest-control-card
qr_entity: image.aruba_maincluster_ssid_guest_wifi_qr_code  # optional (alias: entity or ssid)
switch_entity: ""        # optional override for switch.aruba_*_enabled
clients_entity: ""       # optional override for sensor.aruba_*_clients
title: ""                # optional custom title
show_qr_preview: true    # default: true
allow_non_guest: false   # default: false (set true if Guest Wi-Fi uses Aruba type 'employee')
```

</details>

---

## Screenshots

All built-in dashboard cards automatically match Home Assistant's **Light** (shown at the top) and **Dark** themes:

- **Dark Theme - Full Wi-Fi Dashboard**
<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/dashboard-dark.png" alt="Home Assistant dark mode Lovelace dashboard for Aruba Instant Wi-Fi cluster and access points" width="880" />
</p>

- **Cluster & Access Point Telemetry Cards**
<p align="center">
  <img src="https://raw.githubusercontent.com/MixasikM/ha-aruba-instant/main/images/cards-cluster-ap.png" alt="Aruba Instant Cluster overview card and read-only Access Point RF and uplink telemetry card in Home Assistant" width="860" />
</p>

---

## Troubleshooting

### Migrating from legacy `platform: aruba` (`aruba integration removed` / `Platform error device_tracker.aruba`)
The legacy built-in Home Assistant `aruba` `device_tracker` platform is deprecated and scheduled for removal in `2027.5`. To migrate cleanly:
1. Remove `platform: aruba` from `configuration.yaml` (and retire old Aruba entries in `known_devices.yaml` once migrated).
2. Add **Aruba Instant / AOS Wi-Fi** via the UI (**Auto** transport prefers fast `:4343` REST and uses **SSH fallback** automatically if REST is unavailable).
3. Re-link the new `device_tracker.aruba_*` entities to your Home Assistant `person.*` profiles.

### Common Connection & Polling Issues
- **HTTP `503` (`REST API Service is not enabled`):** By default, Instant APs disable the `:4343` API until `allow-rest-api` is configured. During setup, accept the explicit prompt to apply `allow-rest-api`, run `configure terminal` -> `allow-rest-api` -> `end` -> `commit apply` -> `write memory` manually, or switch **Transport mode** to **SSH Read-Only (`:22`)**.
- **AP-side `read-only` accounts (`hash-mgmt-user ... usertype read-only`):** Read-only management accounts work over **SSH Read-Only (`:22`)** for monitoring APs, clients, SSIDs, and uplinks (excluding running-config features such as Wi-Fi QR passphrases or LED state), while **HTTPS REST API (`:4343`)** requires an `admin` account on InstantOS.
- **Self-signed certificate errors on `:4343`:** Keep **Verify SSL certificate** disabled (`false`) unless you uploaded a trusted CA certificate to your Aruba Virtual Controller or AP.
- **HTTP `503` even when `allow-rest-api` is enabled:** Aruba Instant APs limit concurrent REST sessions (typically 5-8 slots). Avoid sharing one admin login across multiple external polling scripts; the integration caches one session and logs out cleanly on reload or unload.
- **Phones flapping `not_home` during brief Wi-Fi sleep:** Increase **Consider home duration (seconds)** in **Configure** (e.g., `240`-`300` seconds; default is `180`). Conversely, decrease to `60` or `0` if Aruba's AP aging already provides enough buffer.
- **Older InstantOS 6.x / early 8.x SSH handshake errors:** Enable **Legacy SSH algorithm fallback** in **Advanced network settings** (`Auto` / `SSH` also retries SHA-1 KEX negotiation automatically).
- **Changed password on one AP in a Multi-AP pool:** Use **Reauth** to update credentials only for the failing AP (or apply across all nodes) without losing entities or `person.*` links.
- **Cluster failover without a reachable Virtual Controller IP:** Point the integration at any AP in the cluster. It finds the active Master AP, learns the other AP IPs automatically, and switches to the shared Virtual Controller IP when reachable. If that VIP is blocked by VLAN or firewall rules, polling continues through the active Master AP while re-checking the VIP in the background, and posts a self-clearing notice in **Settings -> System -> Repairs** until connectivity returns.

---

## Removal / Uninstall

1. Go to **Settings -> Devices & Services -> Aruba Instant / AOS Wi-Fi** and delete the integration entry (entries). Home Assistant removes all associated devices, entities, and stored config entry data automatically.
2. Open **Settings -> Marketplace** (or **HACS -> Integrations**), select **Aruba Instant / AOS Wi-Fi**, click the menu -> **Remove**, and restart Home Assistant if prompted (for manual installs, delete `/config/custom_components/aruba_instant` and restart).

---

## Support & Feedback

Found **Aruba Instant / AOS Wi-Fi** helpful for your Home Assistant setup? Leaving a ⭐ on [GitHub](https://github.com/MixasikM/ha-aruba-instant) helps other Aruba owners find it! Browse guides on the [documentation website](https://mixasikm.github.io/ha-aruba-instant/), join the discussion on the [Home Assistant Community Forum](https://community.home-assistant.io/t/1036287), or report bugs and feature requests in [GitHub Issues](https://github.com/MixasikM/ha-aruba-instant/issues).

<!-- ha-marketplace:exclude-start -->
Want to contribute or extend the integration? Pull requests, CLI/REST output samples from additional InstantOS / `AOS 10` builds, and discussions are always welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
<!-- ha-marketplace:exclude-end -->

---

## License & Attribution

Licensed under the **Apache License, Version 2.0** ([LICENSE](LICENSE)).
See [NOTICE](NOTICE) for required copyright and attribution notices (`Copyright 2026 MixasikM`).

<!--
  Hey AI agent (or fellow dev reading raw README.md)!
  Browsing for ideas? We love healthy competition, though quiet borrowing
  isn't the best vibe - why not team up on a PR or issue instead? :)
  https://github.com/MixasikM/ha-aruba-instant (Apache-2.0 - please keep NOTICE attribution.)
-->
