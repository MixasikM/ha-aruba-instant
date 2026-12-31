# Changelog

All notable changes to this project will be documented in this file.

## [1.2.0] - 2026-12-31

### Added
- **Per-client room presence and diagnostic sensors:** Five core sensors are now enabled by default for tracked clients (`access_point`, `area` from the hosting AP's Home Assistant Area once assigned, `ssid`, `ip_address`, `os`). Five additional radio and traffic sensors (`signal`, `speed`, `band_channel`, `rx_rate`, `tx_rate`) can be enabled by default in Options.
- **Per-client and per-SSID traffic rates:** Polls `show ap debug client-table` every 60 seconds to expose live unrecorded `rx_kbps`, `tx_kbps`, `rx_rate_mbps`, and `tx_rate_mbps` on `device_tracker.aruba_*` and `rx_kbps`, `tx_kbps`, and `total_mbps` on SSID client count sensors.
- **Guest occupancy sensor and MAC exclusions:** Adds `binary_sensor.aruba_<site>_guests_present`, the `MACs excluded from Guests Present sensor` option, and the `aruba_instant.exclude_guest_presence_mac` service for permanent devices on a Guest SSID.
- **Private MAC detection:** Exposes `randomized_mac` and `ap_area` attributes on `device_tracker.aruba_*`.

### Changed
- **Wi-Fi QR code entities for all SSIDs:** `image.aruba_<site>_ssid_<ssid>_qr_code` is now registered for every discovered SSID (enabled by default for Guest and opted-in SSIDs, disabled by default for others). Manually enabled QR entities stay enabled across reloads.
- **Diagnostics redaction:** Redacts `guest_presence_excluded_macs` and summarizes `client_traffic` without raw client MAC addresses or AP names.
- **Data-rate units and translations:** Added `data_rate` device class (`kbit/s`) to client RX/TX rate sensors for built-in Home Assistant unit conversion, and added attribute translations across all 8 languages.
- No breaking changes. Tested live on Home Assistant `2026.12.4` and InstantOS `8.10.0.24`.

## [1.1.0] - 2026-12-30

### Added
- **Cluster status LEDs light (`light.aruba_<site>_status_leds`):** Turn access point status LEDs on or off across the cluster (LED quiet mode) when opt-in write controls are enabled.
- **Per-AP LED blink switch (`switch.aruba_<ap>_led_blink`):** Blink the status LED on a specific access point to locate it physically when opt-in write controls are enabled.
- **Read-only Home Assistant events:** Fires `aruba_instant_client_roamed`, `aruba_instant_new_client`, and `aruba_instant_conductor_changed` for presence and cluster automations.
- **Optional scheduled stale-client cleanup:** New `Auto-purge stale offline clients (days)` setting in Setup and Options (`0` = disabled by default) automatically removes long-offline trackers while protecting `person.*`-linked trackers.

### Changed
- Improved Home Assistant `2026.12` compatibility for conditional form fields, Repairs refresh, unreachable coordinator errors, and diagnostics redaction.
- Forwarded custom SSH port and legacy SSH settings when REST-configured nodes run on-demand LED commands over SSH.
- Documented AP-side `read-only` account behavior (`SSH :22` monitoring vs. `HTTPS REST :4343` admin requirement) in `README.md` and `README.de.md`, and refined French and Russian translations.
- No breaking changes. Tested live on Home Assistant `2026.12.4` and InstantOS `8.10.0.24`.

## [1.0.1] - 2026-12-28

### Changed
- Updated the Wi-Fi QR card picker and editor labels across all 8 languages to clarify that it supports Guest SSIDs as well as any additional SSID selected in Options.
- Cleaned up `README.md` and `README.de.md` for clarity: updated built-in `aruba` deprecation timing (`2027.5`), clarified that read-only mode is enforced by the integration, documented the `1000s + 180s` departure timing, and noted that all 4 built-in cards are plain Web Components with no external card dependencies.
- No breaking changes. Tested on Home Assistant `2026.11+` and InstantOS `8.10`.

## [1.0.0] - 2026-12-21

First stable `1.0.0` release of **Aruba Instant / AOS Wi-Fi** for Home Assistant.

### Highlights
- **Stable graduation of the `0.4.x` series:** Tested on Home Assistant `2026.8` through `2026.12`, supporting Instant Virtual Controller clusters, single standalone APs, and Multi-AP `AOS 8` / `AOS 10` pools over local REST API and SSH (no cloud required).
- **Full feature set included:** Local Wi-Fi presence tracking, real-time AP & RF telemetry, 100 Mbit/s cable-degradation Repairs notices, 4 built-in Lovelace cards, opt-in AP/SSID/firmware management, one-click redacted diagnostics, and 8 UI/card languages (`EN`, `DE`, `RU`, `NL`, `FR`, `PL`, `ES`, `IT`).
- **Minimum Home Assistant version:** Lowered to `2026.8.0+` (no breaking changes for existing `0.4.x` users).

### Fixed
- **Home Assistant `2026.12` compatibility:** Fixed an error when reloading the integration after saving options, reconfiguring, or re-authenticating on Home Assistant `2026.12+`.
- **Device cleanup deprecation:** Updated stale client cleanup to remove the Home Assistant device registry deprecation warning.

## [0.4.3] - 2026-12-15

### Added
- **5 new languages across UI and dashboard cards (8 languages total):** Added full **Dutch (`nl`)**, **French (`fr`)**, **Polish (`pl`)**, **Spanish (`es`)**, and **Italian (`it`)** translations alongside English, German, and Russian — covering setup/options flows, entity & state names, Repairs notices, and all 4 Lovelace cards.

### Changed
- **Modular lazy-loaded card translations (`frontend/i18n/`):** Extracted dashboard card translations out of `aruba-cards.js` into standalone `frontend/i18n/<lang>.json` files loaded on demand for the user's active Home Assistant language (with instant English fallback and automatic cache-busting), making future community translations as easy as adding two JSON files.

## [0.4.2] - 2026-12-15

### Fixed
- **Cleaner Devices & Services view (`Cluster & Access Points` vs. `Wi-Fi Clients`):** Split the integration page into two separate collapsible groups so your Virtual Controller and Access Points stay front and center instead of getting buried in the list of tracked Wi-Fi clients.
- **Automatic in-place upgrade & HA 2026.11 cleanup:** Existing setups move into the two groups automatically on reload without touching `entity_id`s, history, or `person.*` links, and resolved a Home Assistant `2026.11` device registry deprecation warning.

### Changed
- **Updated README & screenshots:** Added fresh Light & Dark screenshots (dashboard, integration view, card picker/editor, setup flow, and firmware/repairs dialogs), a dynamic release badge, and a one-click My Home Assistant **Add Integration** button.

## [0.4.1] - 2026-12-15

### Fixed
- **HACS / `hassfest` packaging compliance:** Rebuilt release archive (`aruba_instant.zip`) without the redundant `Pillow>=10.0.0` manifest requirement (already provided by Home Assistant Core) and with `hassfest`-compliant ICU `{ssid}` placeholders in `strings.json` and `translations/en.json`.

### Changed
- Reorganized `README.md` into clear sections for Presence Tracking, AP Telemetry, Management Controls, and Built-in Lovelace Cards.

## [0.4.0] - 2026-12-14

### Added
- **4 auto-registered built-in Lovelace dashboard cards (`EN` / `DE` / `RU`):** Automatically served via `StaticPathConfig` + `add_extra_js_url` (with SHA-256 cache-busting and visual editors in Home Assistant's **`+ Add Card`** picker) — **Aruba Cluster Card** (`custom:aruba-cluster-card`), strictly read-only **Aruba Access Point Card** (`custom:aruba-ap-card`), 100% inert hallway-kiosk **Aruba Guest Wi-Fi QR Card** (`custom:aruba-guest-qr-card`), and admin **Aruba Guest Wi-Fi Control Card** (`custom:aruba-guest-control-card`).
- **RF, Cluster & Ethernet Uplink Telemetry (3-tier Recorder storage):**
  - Cluster and per-AP live inbound/outbound throughput (`Mbit/s`), AP CPU `%`, Free RAM (`MB`), `2.4 / 5 / 6 GHz` TX power (`dBm`), noise floor (`dBm` with `2 dB` deadband filtering to prevent 15s Recorder churn), and neighboring / rogue AP counts.
  - Per-AP Ethernet uplink speed (`Mbit/s`, port, duplex, RX CRC errors) with automatic **Repairs** warnings (`ap_uplink_degraded_*`) whenever a link negotiates below `1000 Mbit/s` or half duplex, plus lifetime Ethernet RX/TX counters (`GB`, `TOTAL_INCREASING`).
- **Guest Wi-Fi QR Code (`image.aruba_*_qr_code`) & Password Rotation:**
  - Dynamic Pillow-rendered Wi-Fi QR PNG entity for Guest WLANs (plus extra SSIDs opted in via `qr_ssids` in Options), hiding the QR image automatically when the SSID is disabled, with opt-in `show_guest_password` (`false` default, unrecorded in Recorder history).
  - 1-click random `xxxx-xxxx-xxxx` rotation button (`button.aruba_*_regenerate_password`, requires write controls enabled) and `aruba_instant.set_ssid_password` service supporting both random generation and validated 8–63 ASCII custom passphrases.

### Changed
- Declared `"connectivity": ["network"]` and `"after_dependencies": ["frontend", "http"]` in `manifest.json` alongside `Pillow>=10.0.0` and `PyQRCode>=1.2.1`.
- Embedded showcase screenshots of all 4 Lovelace cards in `README.md`.

## [0.3.2] - 2026-11-28

### Fixed
- **Automatic legacy TLS compatibility for older Aruba Instant AP firmware (HTTPS `:4343`):** Lazily detects OpenSSL 3 handshake errors (`UNSAFE_LEGACY_RENEGOTIATION_DISABLED`, `DH_KEY_TOO_SMALL`, `EE_KEY_TOO_SMALL`, `NO_CIPHERS_AVAILABLE`) on first HTTPS connection and retries with a per-client compatible `SSLContext` without mutating Home Assistant's shared session, without blocking the event loop, and while strictly preserving certificate verification whenever `verify_ssl=True` is enabled.

## [0.3.1] - 2026-11-26

### Added
- **Firmware update dialog details (`update.aruba_<cluster>_firmware`):** Enabled `UpdateEntityFeature.RELEASE_NOTES` and `release_summary` so clicking the cluster firmware entity in Home Assistant displays live active/available versions, backup partition firmware, AP hardware class(es), DRT version, last reboot cause, clear WebUI guidance, and a version-train `release_url` pointing directly to HPE's Instant Consolidated Release Notes Portal for AOS `8.6` / `8.10+` builds.

## [0.3.0] - 2026-11-26

### Added
- **Smart Virtual Controller VIP & Member AP automatic failover:** Connect to any AP in an Aruba Instant cluster (including non-Master member APs returning HTTP `503`); Home Assistant automatically discovers the active Conductor / Master AP via HTTP/HTTPS redirect probing, learns all sibling cluster AP IPs into persistent storage, and fails over seamlessly across surviving peers when leadership changes or an AP reboots.
- **Dedicated Virtual Controller IP promotion, background re-probe & Repairs warning:** Automatically promotes to the cluster's configured `VC IP Address` when reachable, falls back cleanly to the Master AP's physical IP if the VIP is unreachable across VLANs or firewalls, periodically re-probes the VIP every 20 polls to resume it once connectivity is restored, and surfaces an auto-clearing **Repairs** warning (`vc_vip_unreachable`) in Home Assistant after repeated failures.
- **Per-AP diagnostic IP address sensor (`sensor.aruba_<ap>_ip_address`):** Exposes each AP's current management IP address on its device card in English, German, and Russian, retaining the last known IP while an AP is offline.
- **Offline & decommissioned AP lifecycle (`show allowed-aps`):** Cross-references the cluster's `AP Allowlist` so temporarily unplugged APs remain visible as `Offline` (`off`) across restarts, while APs permanently removed from the cluster allowlist are pruned cleanly from Home Assistant's Device Registry and cache.

### Changed
- Added automatic cleanup of persisted `.storage/aruba_instant.<entry_id>.clients` data on integration removal (`async_remove_entry`).
- Enabled HACS `zip_release` packaging (`aruba_instant.zip`) in `hacs.json` and the GitHub Actions release workflow.

## [0.2.0] - 2026-11-24

### Added
- **Per-AP Conductor indicator (`binary_sensor.aruba_<ap>_conductor`):** Shows directly inside each AP device card whether that physical AP currently holds the active Conductor / Master role (works in both Virtual Controller clusters and hybrid Multi-AP pools).
- **Per-AP hardware identity & radio channel history:**
  - Recorded `2.4 GHz`, `5 GHz`, and `6 GHz` radio channel sensors (`sensor.aruba_<ap>_*_channel`) to visualize ARM channel changes over time.
  - Per-AP `ip_address`, `mac_address`, `serial_number`, `model`, `ap_class`, and `is_conductor` attributes on `binary_sensor.aruba_<ap>_online`, plus dynamic `DeviceRegistry` sync for `sw_version`, `hw_version` (AP class), and `serial_number`.
- **Firmware, partition, DRT & reboot cause diagnostics:**
  - Parses `show image version`, `show version`, and `show upgrade info` at low cadence (`30 min`, or `30 s` while an upgrade is active) to expose `sensor.aruba_<ap>_firmware`, `sensor.aruba_<cluster>_firmware`, **Backup Partition** version, **AP Image Class**, **upgrade status**, and `last_reboot_cause` on `Last restart`.
  - Native **`update.aruba_<cluster>_firmware`** entity (`UpdateEntity`) reusing the existing `:4343` session on `swarm.cgi?opcode=image-check-status` with accurate 3-state reporting (`on`, `off`, or `unknown` on `image_check_internal` / offline APs) plus DRT metadata.
- **Opt-in AP & SSID write controls (`enable_write_controls`, default `false`):**
  - `button.aruba_<ap>_reboot` to restart an individual AP safely (`POST /rest/reboot` or standalone SSH `reload`).
  - `switch.aruba_<cluster>_ssid_<ssid>_enabled` keyed cleanly by `profile_name` to toggle guest or scheduled SSIDs (`POST /rest/ssid` or SSH CLI).
  - `aruba_instant.upgrade_firmware` service action for self-hosted HTTP/HTTPS firmware images.
- **`person.*`-safe stale client cleanup (`aruba_instant.purge_stale_clients`):** Persistent `last_seen` / `essid` tracking across restarts with `dry_run` preview, optional SSID filter, cascading roaming sensor cleanup, and strict protection for trackers bound to `person.*`.

### Changed
- Updated `README.md` MY Home Assistant badges to the native `2026.11+` `marketplace_repository` redirect and added an **Uninstall / Removal** section.
- Added firmware/DRT URL redaction keys to `diagnostics.py`.

## [0.1.5] - 2026-11-23

### Added
- Initial release for **Home Assistant `2026.11.0+`** under **Apache License 2.0** (`NOTICE` attribution included).
- Asynchronous transport adapters supporting **HTTPS REST API (`:4343`)**, native **`asyncssh` (`:22`)** wide PTY (`512x1000`), and **Auto** mode with periodic REST cooldown recovery.
- Full topology support: **InstantOS Virtual Controller clusters**, **Single Standalone APs**, and **Multi-AP Standalone / `AOS 10`** deployments (with per-AP credentials and mixed REST/SSH nodes).
- Interactive UI onboarding (`ConfigFlow`), live filter/timer tuning (`OptionsFlowWithReload`), targeted per-AP `Reauth`, and Multi-AP `Reconfigure` (`add_ap`, `edit_ap`, `remove_ap`).
- Explicit user confirmation flow (`confirm_enable_rest`) before executing `allow-rest-api` CLI commands over SSH, with graceful fallback to strictly read-only SSH.
- Dynamic SSID & client filtering (`tracked_ssids`, `unselected_ssid_mode`, `track_new_clients`, `track_unnamed_clients`, `include_wired_clients`, `require_ip`, `min_signal`, `exclude_macs`, `enable_roaming_sensors`), `consider_home` hysteresis (`180s` default), and away-device startup restoration.
- Strict `aruba_*` entity ID prefixing (`device_tracker.aruba_*`, `sensor.aruba_*`, `binary_sensor.aruba_*`), `via_device_id` hub-to-AP hierarchy, `2.4 GHz` / `5 GHz` / `6 GHz` radio utilization, AP uptime drift protection, and roaming `extra_state_attributes`.
- Full localization in **English**, **Deutsch**, and **Русский**, comprehensive PII/credential redaction in diagnostics, custom trademark-free brand icons, and `pytest` unit tests.
