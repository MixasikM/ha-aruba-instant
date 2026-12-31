# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Constants for the Aruba Instant / AOS Wi-Fi integration."""
from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN = "aruba_instant"

PLATFORMS: list[Platform] = [
    Platform.DEVICE_TRACKER,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.UPDATE,
    Platform.BUTTON,
    Platform.SWITCH,
    Platform.LIGHT,
    Platform.IMAGE,
]

# Topology & transport modes
TOPOLOGY_CLUSTER = "cluster"
TOPOLOGY_MULTI_AP = "multi_ap"

TRANSPORT_AUTO = "auto"
TRANSPORT_REST = "rest"
TRANSPORT_SSH = "ssh"

# Config entry data keys
CONF_TOPOLOGY_MODE = "topology_mode"
CONF_SITE_NAME = "site_name"
CONF_NETWORK_NAME = "network_name"
CONF_NODES = "nodes"
CONF_HOSTS = "hosts"
CONF_TRANSPORT = "transport"
CONF_REST_PORT = "rest_port"
CONF_SSH_PORT = "ssh_port"
CONF_VERIFY_SSL = "verify_ssl"
CONF_LEGACY_SSH = "legacy_ssh"
CONF_AP_ID = "ap_id"
CONF_AP_NAME = "name"
CONF_SEPARATE_CREDENTIALS = "separate_credentials_per_ap"
CONF_APPLY_TO_ALL_NODES = "apply_to_all_nodes"
CONF_TARGET_HOST = "target_host"
CONF_CONFIRM_ACTION = "confirm_action"

CONFIRM_ENABLE_REST = "enable_rest"
CONFIRM_USE_SSH_READONLY = "ssh_readonly"

# Defaults
DEFAULT_REST_PORT = 4343
DEFAULT_SSH_PORT = 22
DEFAULT_VERIFY_SSL = False
DEFAULT_LEGACY_SSH = False
DEFAULT_SITE_NAME = "Site Wi-Fi"
DEFAULT_SCAN_INTERVAL = 15
DEFAULT_CONSIDER_HOME = 180
DEFAULT_MIN_SIGNAL = 0

# Options & filter keys
CONF_TRACKED_SSIDS = "tracked_ssids"
CONF_UNSELECTED_SSID_MODE = "unselected_ssid_mode"
CONF_TRACK_NEW_CLIENTS = "track_new_clients"
CONF_TRACK_UNNAMED_CLIENTS = "track_unnamed_clients"
CONF_INCLUDE_WIRED_CLIENTS = "include_wired_clients"
CONF_REQUIRE_IP = "require_ip"
CONF_MIN_SIGNAL = "min_signal"
CONF_EXCLUDE_MACS = "exclude_macs"
CONF_ENABLE_ROAMING_SENSORS = "enable_roaming_sensors"
CONF_ENABLE_WRITE_CONTROLS = "enable_write_controls"
CONF_SHOW_GUEST_PASSWORD = "show_guest_password"
CONF_QR_SSIDS = "qr_ssids"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_CONSIDER_HOME = "consider_home"
CONF_AUTO_PURGE_STALE_DAYS = "auto_purge_stale_days"
CONF_GUEST_PRESENCE_EXCLUDED_MACS = "guest_presence_excluded_macs"
DEFAULT_AUTO_PURGE_STALE_DAYS = 0

UNSELECTED_SSID_IGNORE = "ignore"
UNSELECTED_SSID_DISABLE = "disable"

UPTIME_BOOT_DRIFT_TOLERANCE_SECONDS = 120
NOISE_FLOOR_DRIFT_TOLERANCE_DB: Final = 2
DEGRADED_UPLINK_THRESHOLD_MBPS: Final = 1000
MAX_TRANSIENT_POLL_FAILURES: Final = 2
DEFAULT_TELEMETRY_REFRESH_SECONDS: Final = 60
DEFAULT_CLIENT_TRAFFIC_REFRESH_SECONDS: Final = 60
DEFAULT_INTERFACE_REFRESH_SECONDS: Final = 300
DEFAULT_FIRMWARE_REFRESH_SECONDS: Final = 1800
ACTIVE_UPGRADE_FIRMWARE_REFRESH_SECONDS: Final = 30

SERVICE_PURGE_STALE_CLIENTS: Final = "purge_stale_clients"
SERVICE_UPGRADE_FIRMWARE: Final = "upgrade_firmware"
SERVICE_SET_SSID_PASSWORD: Final = "set_ssid_password"
SERVICE_EXCLUDE_GUEST_PRESENCE_MAC: Final = "exclude_guest_presence_mac"

EVENT_CLIENT_ROAMED: Final = "aruba_instant_client_roamed"
EVENT_NEW_CLIENT: Final = "aruba_instant_new_client"
EVENT_CONDUCTOR_CHANGED: Final = "aruba_instant_conductor_changed"

FRONTEND_CARDS_URL_PATH: Final = "/aruba_instant_static/aruba-cards.js"
FRONTEND_I18N_URL_PATH: Final = "/aruba_instant_static/i18n"

# Config subentry types & titles (grouping Hub+APs vs Wi-Fi Clients in HA UI)
SUBENTRY_TYPE_INFRASTRUCTURE: Final = "infrastructure"
SUBENTRY_TITLE_INFRASTRUCTURE: Final = "Cluster & Access Points"
SUBENTRY_TYPE_CLIENTS: Final = "clients"
SUBENTRY_TITLE_CLIENTS: Final = "Wi-Fi Clients"

# Per-client diagnostic sensor suffixes (5 core enabled by default, 5 radio/traffic opt-in)
CLIENT_CORE_SENSOR_SUFFIXES: Final[tuple[str, ...]] = (
    "access_point",
    "area",
    "ssid",
    "ip_address",
    "os",
)
CLIENT_RADIO_SENSOR_SUFFIXES: Final[tuple[str, ...]] = (
    "signal",
    "speed",
    "band_channel",
    "rx_rate",
    "tx_rate",
)
CLIENT_ALL_SENSOR_SUFFIXES: Final[tuple[str, ...]] = (
    *CLIENT_CORE_SENSOR_SUFFIXES,
    *CLIENT_RADIO_SENSOR_SUFFIXES,
)
