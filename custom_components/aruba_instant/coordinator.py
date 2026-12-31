# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""DataUpdateCoordinator and entity-registry filter sync for Aruba Instant."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, TypeAlias

from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
    update_coordinator as _uc,
)
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

UpdateFailedUnreachable = getattr(_uc, "UpdateFailedUnreachable", UpdateFailed)

from .const import (
    ACTIVE_UPGRADE_FIRMWARE_REFRESH_SECONDS,
    CLIENT_ALL_SENSOR_SUFFIXES,
    CLIENT_RADIO_SENSOR_SUFFIXES,
    CONF_AUTO_PURGE_STALE_DAYS,
    CONF_CONSIDER_HOME,
    CONF_ENABLE_ROAMING_SENSORS,
    CONF_ENABLE_WRITE_CONTROLS,
    CONF_EXCLUDE_MACS,
    CONF_GUEST_PRESENCE_EXCLUDED_MACS,
    CONF_INCLUDE_WIRED_CLIENTS,
    CONF_MIN_SIGNAL,
    CONF_QR_SSIDS,
    CONF_REQUIRE_IP,
    CONF_SCAN_INTERVAL,
    CONF_SHOW_GUEST_PASSWORD,
    CONF_TRACK_NEW_CLIENTS,
    CONF_TRACK_UNNAMED_CLIENTS,
    CONF_TRACKED_SSIDS,
    CONF_UNSELECTED_SSID_MODE,
    DEFAULT_AUTO_PURGE_STALE_DAYS,
    DEFAULT_CLIENT_TRAFFIC_REFRESH_SECONDS,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_FIRMWARE_REFRESH_SECONDS,
    DEFAULT_INTERFACE_REFRESH_SECONDS,
    DEFAULT_MIN_SIGNAL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TELEMETRY_REFRESH_SECONDS,
    DEGRADED_UPLINK_THRESHOLD_MBPS,
    DOMAIN,
    EVENT_CLIENT_ROAMED,
    EVENT_CONDUCTOR_CHANGED,
    EVENT_NEW_CLIENT,
    MAX_TRANSIENT_POLL_FAILURES,
    TOPOLOGY_CLUSTER,
    UNSELECTED_SSID_DISABLE,
    UNSELECTED_SSID_IGNORE,
)
from .engine.client_traffic import (
    ClientTrafficRate,
    ClientTrafficSnapshot,
    aggregate_ssid_traffic_kbps,
    compute_client_traffic,
)
from .engine.filters import ClientDecision, FilterConfig, evaluate_client, parse_mac_set
from .engine.models import (
    AccessPoint,
    ApHardwareStats,
    ClusterSnapshot,
    ClusterTrafficStats,
    FirmwareCheckResult,
    FirmwareImageInfo,
    SsidSecurityConfig,
    WirelessClient,
    WirelessNetwork,
    normalize_mac,
    parse_client_sensor_unique_id,
)
from .engine.parsers import enrich_snapshot_with_firmware, enrich_snapshot_with_telemetry
from .ports.cluster_client import (
    ArubaAuthError,
    ArubaClientError,
    ArubaConnectionError,
    ArubaMultiAuthError,
    BaseArubaClusterClient,
)

_LOGGER = logging.getLogger(__name__)
VC_VIP_FAILURE_ISSUE_THRESHOLD = 2


@dataclass
class ArubaRuntimeData:
    """Runtime objects stored on `ConfigEntry.runtime_data`."""

    coordinator: ArubaDataUpdateCoordinator
    client: BaseArubaClusterClient
    cluster_device_id: str
    site_name: str
    topology_mode: str
    infrastructure_subentry_id: str | None = None
    clients_subentry_id: str | None = None


ArubaInstantConfigEntry: TypeAlias = ConfigEntry[ArubaRuntimeData]


class ArubaDataUpdateCoordinator(DataUpdateCoordinator[ClusterSnapshot]):
    """Coordinator polling an Aruba Instant cluster or Multi-AP site."""

    config_entry: ArubaInstantConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ArubaInstantConfigEntry,
        client: BaseArubaClusterClient,
        site_name: str,
        topology_mode: str,
    ) -> None:
        scan_seconds = int(
            config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"Aruba {site_name}",
            update_interval=timedelta(seconds=max(5, scan_seconds)),
        )
        self.client = client
        self.site_name = site_name
        self.topology_mode = topology_mode
        self.last_seen: dict[str, datetime] = {}
        self.last_known_essid: dict[str, str] = {}
        self.known_clients: dict[str, WirelessClient] = {}
        self.known_cluster_ips: list[str] = []
        self.known_aps: dict[str, dict[str, str]] = {}
        self._checked_missing_aps: set[str] = set()
        self.discovered_ssids: set[str] = set()
        self._consecutive_failures: int = 0
        self._firmware_info: FirmwareImageInfo | None = None
        self._firmware_check: FirmwareCheckResult | None = None
        self._last_firmware_fetch: datetime | None = None
        self._cluster_stats: ClusterTrafficStats | None = None
        self._ap_stats_by_ip: dict[str, ApHardwareStats] = {}
        self._last_telemetry_fetch: datetime | None = None
        self._interface_by_ip: dict[str, dict[str, Any]] = {}
        self._ssid_configs: tuple[SsidSecurityConfig, ...] = ()
        self._last_interface_fetch: datetime | None = None
        self._active_uplink_issue_ids: set[str] = set()
        self._last_conductor_name: str | None = None
        self._last_auto_purge: datetime | None = None
        self._led_quiet_mode: bool | None = None
        self._ap_led_blinking: dict[str, bool] = {}
        self._client_traffic: ClientTrafficSnapshot | None = None
        self._client_traffic_counters: dict[str, tuple[float, int, int]] = {}
        self._last_client_traffic_fetch: datetime | None = None
        self._store: Store[dict[str, Any]] = Store(
            hass,
            version=1,
            key=f"{DOMAIN}.{config_entry.entry_id}.clients",
        )

    @property
    def consider_home_delta(self) -> timedelta:
        """Return consider_home hysteresis duration."""
        seconds = int(
            self.config_entry.options.get(CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME)
        )
        return timedelta(seconds=max(0, seconds))

    @property
    def auto_purge_stale_days(self) -> int:
        """Return age threshold in days for automatic stale offline client cleanup (0 = disabled)."""
        return max(
            0,
            int(
                self.config_entry.options.get(
                    CONF_AUTO_PURGE_STALE_DAYS, DEFAULT_AUTO_PURGE_STALE_DAYS
                )
            ),
        )

    @property
    def enable_roaming_sensors(self) -> bool:
        """Return True if optional client roaming sensors are enabled."""
        return bool(self.config_entry.options.get(CONF_ENABLE_ROAMING_SENSORS, False))

    @property
    def enable_write_controls(self) -> bool:
        """Return True if opt-in write controls (switches, reboot button, firmware install) are enabled."""
        return bool(self.config_entry.options.get(CONF_ENABLE_WRITE_CONTROLS, False))

    def _notify_listeners(self) -> None:
        """Push current snapshot or notify listeners after local state updates."""
        if self.data is not None and hasattr(self, "async_set_updated_data"):
            self.async_set_updated_data(self.data)
        elif hasattr(self, "async_update_listeners"):
            self.async_update_listeners()
        else:
            for cb in list(getattr(self, "_listeners", ())):
                cb()

    def is_ap_led_blinking(self, ap_stable_id: str) -> bool:
        """Return True if identify/blink LED mode was toggled on for this AP."""
        return bool(self._ap_led_blinking.get(ap_stable_id, False))

    def set_ap_led_blinking(self, ap_stable_id: str, blinking: bool) -> None:
        """Update tracked identify/blink LED state for an AP and notify listeners."""
        if blinking:
            self._ap_led_blinking[ap_stable_id] = True
        else:
            self._ap_led_blinking.pop(ap_stable_id, None)
        self._notify_listeners()

    def set_led_quiet_mode_optimistic(self, enabled: bool) -> None:
        """Optimistically update LED quiet mode after successful CLI toggle."""
        self._led_quiet_mode = enabled
        if self.data is not None:
            updated = enrich_snapshot_with_telemetry(
                self.data,
                led_quiet_mode=enabled,
            )
            if hasattr(self, "async_set_updated_data"):
                self.async_set_updated_data(updated)
            else:
                self.data = updated

    @property
    def show_guest_password(self) -> bool:
        """Return True if plaintext guest password should be rendered on QR and attributes."""
        return bool(self.config_entry.options.get(CONF_SHOW_GUEST_PASSWORD, False))

    @property
    def guest_presence_excluded_macs(self) -> frozenset[str]:
        """Return normalized MACs excluded from the Guests Present occupancy sensor."""
        return frozenset(
            parse_mac_set(
                self.config_entry.options.get(CONF_GUEST_PRESENCE_EXCLUDED_MACS, "")
            )
        )

    def get_active_guest_clients(self) -> list[WirelessClient]:
        """Return currently connected/consider_home clients on guest SSIDs excluding ignored MACs."""
        if self.data is None:
            return []
        guest_essids = {
            net.essid.strip().lower()
            for net in self.data.networks
            if net.is_guest and net.essid and net.essid != "--"
        }
        if not guest_essids:
            return []
        excluded = self.guest_presence_excluded_macs
        active: list[WirelessClient] = []
        seen_macs: set[str] = set()
        for client in self.data.clients:
            norm = normalize_mac(client.mac)
            if norm in excluded or norm in seen_macs:
                continue
            if (client.essid or "").strip().lower() in guest_essids:
                active.append(client)
                seen_macs.add(norm)
        for norm, prev_client in self.known_clients.items():
            if norm in excluded or norm in seen_macs:
                continue
            if (prev_client.essid or "").strip().lower() in guest_essids and self.is_client_connected(norm):
                active.append(prev_client)
                seen_macs.add(norm)
        return active

    def get_excluded_guest_clients(self) -> list[WirelessClient]:
        """Return currently connected/consider_home clients on guest SSIDs whose MAC is excluded."""
        if self.data is None:
            return []
        excluded = self.guest_presence_excluded_macs
        if not excluded:
            return []
        guest_essids = {
            net.essid.strip().lower()
            for net in self.data.networks
            if net.is_guest and net.essid and net.essid != "--"
        }
        if not guest_essids:
            return []
        found: list[WirelessClient] = []
        seen_macs: set[str] = set()
        for client in self.data.clients:
            norm = normalize_mac(client.mac)
            if norm not in excluded or norm in seen_macs:
                continue
            if (client.essid or "").strip().lower() in guest_essids:
                found.append(client)
                seen_macs.add(norm)
        for norm, prev_client in self.known_clients.items():
            if norm not in excluded or norm in seen_macs:
                continue
            if (prev_client.essid or "").strip().lower() in guest_essids and self.is_client_connected(norm):
                found.append(prev_client)
                seen_macs.add(norm)
        return found

    @property
    def guests_present(self) -> bool:
        """Return True if at least one non-excluded guest client is present."""
        return bool(self.get_active_guest_clients())

    def get_client_traffic(self, mac: str) -> ClientTrafficRate | None:
        """Return latest computed traffic rate for `mac`, if available."""
        snap = self.data
        traffic = getattr(snap, "client_traffic", None) if snap is not None else self._client_traffic
        if traffic is None:
            return None
        return traffic.clients_by_mac.get(normalize_mac(mac))

    def get_ssid_traffic_kbps(self, essid: str) -> tuple[float, float]:
        """Return aggregate `(rx_kbps, tx_kbps)` across connected clients on `essid`."""
        snap = self.data
        if snap is None:
            return (0.0, 0.0)
        traffic = getattr(snap, "client_traffic", None)
        return aggregate_ssid_traffic_kbps(traffic, snap.clients, essid)

    @property
    def qr_ssids(self) -> set[str]:
        """Return additional SSIDs explicitly opted into Wi-Fi QR code entities."""
        return {
            str(s).strip()
            for s in self.config_entry.options.get(CONF_QR_SSIDS, [])
            if str(s).strip()
        }

    def is_qr_enabled_for_network(self, net: WirelessNetwork) -> bool:
        """Return True if a WirelessNetwork should expose a Wi-Fi QR code image entity."""
        extra = self.qr_ssids
        return net.is_guest or net.essid in extra or net.profile_name in extra

    def get_ssid_security_config(self, net: WirelessNetwork) -> SsidSecurityConfig | None:
        """Look up parsed `SsidSecurityConfig` for a `WirelessNetwork`."""
        configs = self.data.ssid_configs if self.data is not None else self._ssid_configs
        for cfg in configs:
            if cfg.profile_name == net.profile_name:
                return cfg
        for cfg in configs:
            if cfg.essid == net.essid:
                return cfg
        return None

    @callback
    def clear_repairs_issues(self) -> None:
        """Delete all Repairs issues raised for this config entry."""
        entry_id = self.config_entry.entry_id
        ir.async_delete_issue(self.hass, DOMAIN, f"vc_vip_unreachable_{entry_id}")
        candidate_ids = set(self._active_uplink_issue_ids)
        for sid in self.known_aps:
            candidate_ids.add(f"ap_uplink_degraded_{entry_id}_{sid}")
        if self.data is not None:
            for ap in self.data.access_points:
                candidate_ids.add(f"ap_uplink_degraded_{entry_id}_{ap.stable_id}")
        for issue_id in candidate_ids:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self._active_uplink_issue_ids.clear()

    async def async_load_client_store(self) -> None:
        """Restore persisted per-MAC last_seen timestamps and ESSIDs from HA storage."""
        try:
            payload = await self._store.async_load()
        except Exception:
            payload = None
        if isinstance(payload, dict):
            raw_peers = payload.get("known_cluster_ips", [])
            if isinstance(raw_peers, list):
                for raw_ip in raw_peers:
                    ip_str = str(raw_ip or "").strip()
                    if ip_str and ip_str not in self.known_cluster_ips:
                        self.known_cluster_ips.append(ip_str)

            raw_aps = payload.get("known_aps", {})
            if isinstance(raw_aps, dict):
                for ap_id, meta in raw_aps.items():
                    if isinstance(meta, dict) and str(ap_id or "").strip():
                        self.known_aps[str(ap_id).strip()] = {
                            str(k): str(v) for k, v in meta.items() if v is not None
                        }

            clients_map = payload.get("clients", {})
            if isinstance(clients_map, dict):
                for raw_mac, meta in clients_map.items():
                    if not isinstance(meta, dict):
                        continue
                    norm = normalize_mac(str(raw_mac))
                    seen_iso = meta.get("last_seen")
                    if isinstance(seen_iso, str) and seen_iso:
                        try:
                            parsed_dt = datetime.fromisoformat(seen_iso)
                            if parsed_dt.tzinfo is None:
                                parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
                            self.last_seen[norm] = parsed_dt
                        except ValueError:
                            pass
                    essid = str(meta.get("essid") or "").strip()
                    if essid:
                        self.last_known_essid[norm] = essid

        seed_peers: list[str] = list(self.known_cluster_ips)
        for node in self.config_entry.data.get("nodes", []):
            if isinstance(node, dict):
                for kp in node.get("known_peers", []):
                    kp_str = str(kp or "").strip()
                    if kp_str and kp_str not in seed_peers:
                        seed_peers.append(kp_str)
        states = getattr(self.hass, "states", None)
        if states is not None and hasattr(states, "get"):
            reg = er.async_get(self.hass)
            for reg_entry in reg.entities.get_entries_for_config_entry_id(
                self.config_entry.entry_id
            ):
                if not reg_entry.unique_id.endswith(("_ip_address", "_online")):
                    continue
                if (st := states.get(reg_entry.entity_id)) is None:
                    continue
                candidate = (
                    st.state
                    if reg_entry.unique_id.endswith("_ip_address")
                    else (st.attributes or {}).get("ip_address")
                )
                cand_str = str(candidate or "").strip()
                if (
                    cand_str
                    and cand_str not in ("unknown", "unavailable", "-", "--")
                    and cand_str not in seed_peers
                ):
                    seed_peers.append(cand_str)
        if seed_peers:
            set_peers = getattr(self.client, "set_known_peer_ips", None)
            if callable(set_peers):
                set_peers(seed_peers)

    def _serialize_client_store(self) -> dict[str, Any]:
        """Serialize persisted last_seen & cluster peer IPs for HA Store."""
        out: dict[str, dict[str, str]] = {}
        for mac in sorted(set(self.last_seen) | set(self.last_known_essid)):
            item: dict[str, str] = {}
            if mac in self.last_seen:
                item["last_seen"] = self.last_seen[mac].isoformat()
            if mac in self.last_known_essid:
                item["essid"] = self.last_known_essid[mac]
            if item:
                out[mac] = item
        return {
            "clients": out,
            "known_cluster_ips": list(self.known_cluster_ips),
            "known_aps": dict(self.known_aps),
        }

    def schedule_store_save(self) -> None:
        """Schedule debounced persistence of client last_seen metadata."""
        self._store.async_delay_save(self._serialize_client_store, 300)

    async def async_flush_client_store(self) -> None:
        """Persist client metadata immediately (e.g., on unload or purge)."""
        await self._store.async_save(self._serialize_client_store())

    @property
    def filter_config(self) -> FilterConfig:
        """Build pure FilterConfig from current entry options."""
        opts = self.config_entry.options
        tracked = tuple(str(s) for s in opts.get(CONF_TRACKED_SSIDS, []) if str(s))
        excluded = frozenset(parse_mac_set(opts.get(CONF_EXCLUDE_MACS, "")))
        return FilterConfig(
            tracked_ssids=tracked,
            unselected_ssid_mode=str(
                opts.get(CONF_UNSELECTED_SSID_MODE, UNSELECTED_SSID_IGNORE)
            ),
            track_new_clients=bool(opts.get(CONF_TRACK_NEW_CLIENTS, True)),
            track_unnamed_clients=bool(opts.get(CONF_TRACK_UNNAMED_CLIENTS, True)),
            include_wired_clients=bool(opts.get(CONF_INCLUDE_WIRED_CLIENTS, False)),
            require_ip=bool(opts.get(CONF_REQUIRE_IP, False)),
            min_signal=int(opts.get(CONF_MIN_SIGNAL, DEFAULT_MIN_SIGNAL)),
            exclude_macs=excluded,
        )

    def restore_client(self, mac: str, display_name: str | None = None) -> None:
        """Restore a previously registered client so away devices report `not_home` on startup."""
        norm = normalize_mac(mac)
        if norm not in self.last_seen:
            # Start retention clock on upgrade/restore while keeping restored away state off
            offset = max(self.consider_home_delta + timedelta(seconds=60), timedelta(hours=1))
            self.last_seen[norm] = dt_util.utcnow() - offset
            self.schedule_store_save()
        if norm in self.known_clients:
            return
        cleaned_name = (display_name or "").strip()
        if cleaned_name.lower() == format_mac(norm).lower():
            cleaned_name = ""
        self.known_clients[norm] = WirelessClient(
            mac=norm,
            ip_address="",
            name=cleaned_name,
            os="",
            essid="",
            access_point="",
            channel="--",
            phy_type="--",
            role="",
            ipv6_address=None,
            signal=None,
            speed_mbps=None,
            band="",
            is_wired=False,
        )

    def is_client_connected(self, mac: str) -> bool:
        """Return True if client is currently active or within consider_home hysteresis."""
        norm = normalize_mac(mac)
        if self.data is not None:
            for client in self.data.clients:
                if normalize_mac(client.mac) == norm:
                    return True
        seen_at = self.last_seen.get(norm)
        if seen_at is None:
            return False
        delta = self.consider_home_delta
        if delta.total_seconds() <= 0:
            return False
        return (dt_util.utcnow() - seen_at) < delta

    def get_client(self, mac: str) -> WirelessClient | None:
        """Return latest live client record, or last known metadata if offline."""
        norm = normalize_mac(mac)
        if self.data is not None:
            for client in self.data.clients:
                if normalize_mac(client.mac) == norm:
                    return client
        return self.known_clients.get(norm)

    def get_client_ap_area_info(self, mac: str) -> tuple[str | None, str | None]:
        """Resolve `(area_name, area_id)` of the AP currently hosting a connected client."""
        if not self.is_client_connected(mac) or self.data is None:
            return (None, None)
        client = self.get_client(mac)
        ap_ref = (client.access_point or "").strip() if client is not None else ""
        if not ap_ref or ap_ref == "--":
            return (None, None)

        ap_ref_lower = ap_ref.lower()
        matched_ap: AccessPoint | None = None
        for ap in self.data.access_points:
            if ap.name.strip() == ap_ref:
                matched_ap = ap
                break
        if matched_ap is None:
            for ap in self.data.access_points:
                if (
                    ap.name.strip().lower() == ap_ref_lower
                    or ap.ip_address.rstrip("*").strip() == ap_ref
                    or ap.stable_id == ap_ref
                ):
                    matched_ap = ap
                    break
        if matched_ap is None:
            return (None, None)

        dev_reg = dr.async_get(self.hass)
        ap_dev = dev_reg.async_get_device_by_identifier(
            (DOMAIN, f"ap_{self.config_entry.entry_id}_{matched_ap.stable_id}"),
            self.config_entry.entry_id,
        )
        if ap_dev is None or not getattr(ap_dev, "area_id", None):
            return (None, None)

        area = ar.async_get(self.hass).async_get_area(ap_dev.area_id)
        if area is None:
            return (None, None)
        return (area.name, area.id)

    def get_client_ap_area(self, mac: str) -> str | None:
        """Return the HA Area name assigned to the AP currently hosting this client."""
        return self.get_client_ap_area_info(mac)[0]

    def has_any_ap_area(self) -> bool:
        """Return True if at least one AP DeviceEntry for this hub has an HA Area assigned."""
        dev_reg = dr.async_get(self.hass)
        area_reg = ar.async_get(self.hass)
        for dev in dr.async_entries_for_config_entry(dev_reg, self.config_entry.entry_id):
            area_id = getattr(dev, "area_id", None)
            if not area_id:
                continue
            if any(
                domain == DOMAIN and str(val).startswith("ap_")
                for domain, val in getattr(dev, "identifiers", ())
            ):
                if area_reg.async_get_area(area_id) is not None:
                    return True
        return False

    @callback
    def sync_registry_filters(self) -> None:
        """Apply updated SSID / MAC / roaming-sensor filters to existing registry entries."""
        registry = er.async_get(self.hass)
        entries = registry.entities.get_entries_for_config_entry_id(
            self.config_entry.entry_id
        )
        cfg = self.filter_config
        prefix = f"{self.config_entry.entry_id}_"
        roaming_enabled = self.enable_roaming_sensors
        has_ap_area = self.has_any_ap_area()
        enabled_tracker_macs = {
            normalize_mac(e.unique_id[len(prefix) :])
            for e in entries
            if e.domain == "device_tracker"
            and e.unique_id.startswith(prefix)
            and e.disabled_by is None
        }

        for reg_entry in entries:
            uid = reg_entry.unique_id
            if not uid.startswith(prefix):
                continue
            suffix = uid[len(prefix) :]

            # Detect per-client tracker vs per-client diagnostic sensor
            mac: str | None = None
            is_radio_sensor = False
            is_area_sensor = False
            if reg_entry.domain == "device_tracker":
                mac = normalize_mac(suffix)
            elif reg_entry.domain == "sensor" and (
                parsed_cs := parse_client_sensor_unique_id(
                    self.config_entry.entry_id, uid, CLIENT_ALL_SENSOR_SUFFIXES
                )
            ) is not None:
                mac, sensor_kind = parsed_cs
                is_radio_sensor = sensor_kind in CLIENT_RADIO_SENSOR_SUFFIXES
                is_area_sensor = sensor_kind == "area"

            elif reg_entry.domain == Platform.BUTTON and (
                suffix.endswith("_reboot") or suffix.endswith("_regenerate_password")
            ):
                if not self.enable_write_controls and reg_entry.disabled_by is None:
                    registry.async_update_entity(
                        reg_entry.entity_id,
                        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                    )
                elif self.enable_write_controls and reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                    registry.async_update_entity(reg_entry.entity_id, disabled_by=None)
                continue
            elif reg_entry.domain == Platform.SWITCH and (
                suffix.endswith("_enabled") or suffix.endswith("_led_blink")
            ):
                if not self.enable_write_controls and reg_entry.disabled_by is None:
                    registry.async_update_entity(
                        reg_entry.entity_id,
                        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                    )
                elif self.enable_write_controls and reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                    registry.async_update_entity(reg_entry.entity_id, disabled_by=None)
                continue
            elif reg_entry.domain == Platform.LIGHT and suffix == "status_leds":
                if not self.enable_write_controls and reg_entry.disabled_by is None:
                    registry.async_update_entity(
                        reg_entry.entity_id,
                        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                    )
                elif self.enable_write_controls and reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                    registry.async_update_entity(reg_entry.entity_id, disabled_by=None)
                continue
            elif (
                reg_entry.domain == Platform.IMAGE
                and suffix.startswith("ssid_")
                and suffix.endswith("_qr")
            ):
                if self.data is not None:
                    prof = suffix.removeprefix("ssid_").removesuffix("_qr")
                    net = next(
                        (n for n in self.data.networks if n.profile_name == prof),
                        None,
                    )
                    if net is not None:
                        qr_on = self.is_qr_enabled_for_network(net)
                        if (
                            qr_on
                            and reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
                        ):
                            registry.async_update_entity(
                                reg_entry.entity_id, disabled_by=None
                            )
                continue

            if mac is None:
                continue

            if is_radio_sensor and not roaming_enabled:
                if reg_entry.disabled_by is None:
                    registry.async_update_entity(
                        reg_entry.entity_id,
                        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                    )
                continue

            if mac in cfg.exclude_macs:
                if cfg.unselected_ssid_mode == UNSELECTED_SSID_IGNORE:
                    registry.async_remove(reg_entry.entity_id)
                elif reg_entry.disabled_by is None:
                    registry.async_update_entity(
                        reg_entry.entity_id,
                        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                    )
                continue

            known = self.known_clients.get(mac)
            if is_area_sensor:
                if not has_ap_area:
                    if (
                        known is not None
                        and known.essid
                        and evaluate_client(known, cfg) == ClientDecision.IGNORE
                    ):
                        registry.async_remove(reg_entry.entity_id)
                    elif reg_entry.disabled_by is None:
                        registry.async_update_entity(
                            reg_entry.entity_id,
                            disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                        )
                    continue
                if known is None or not known.essid:
                    if (
                        reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION
                        and mac in enabled_tracker_macs
                    ):
                        registry.async_update_entity(reg_entry.entity_id, disabled_by=None)
                    continue

            if known is None or not known.essid:
                # Offline/away client without current ESSID: preserve existing disabled state
                continue

            decision = evaluate_client(known, cfg)
            if decision == ClientDecision.IGNORE:
                registry.async_remove(reg_entry.entity_id)
            elif decision == ClientDecision.CREATE_DISABLED:
                if reg_entry.disabled_by is None:
                    registry.async_update_entity(
                        reg_entry.entity_id,
                        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
                    )
            elif decision == ClientDecision.TRACK_ENABLED:
                if reg_entry.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                    if not is_radio_sensor or roaming_enabled:
                        registry.async_update_entity(reg_entry.entity_id, disabled_by=None)

    async def _async_update_data(self) -> ClusterSnapshot:
        """Fetch latest snapshot from Aruba cluster or Multi-AP pool."""
        try:
            snapshot = await self.client.async_fetch_snapshot()
        except ArubaAuthError as exc:
            if isinstance(exc, ArubaMultiAuthError):
                failed_hosts = list(exc.failed_hosts)
            elif exc.host:
                failed_hosts = [exc.host]
            else:
                failed_hosts = []

            if not any(
                self.config_entry.async_get_active_flows(
                    self.hass, {SOURCE_REAUTH, SOURCE_RECONFIGURE}
                )
            ):
                self.config_entry.async_start_reauth(
                    self.hass, data={"failed_hosts": failed_hosts}
                )
            host_label = ", ".join(failed_hosts) if failed_hosts else self.site_name
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="ap_auth_failed",
                translation_placeholders={"host": host_label},
            ) from exc
        except ArubaClientError as exc:
            self._consecutive_failures += 1
            if (
                self.data is not None
                and self._consecutive_failures <= MAX_TRANSIENT_POLL_FAILURES
            ):
                _LOGGER.debug(
                    "Transient poll failure %d/%d for %s (%s); keeping previous snapshot",
                    self._consecutive_failures,
                    MAX_TRANSIENT_POLL_FAILURES + 1,
                    self.site_name,
                    exc,
                )
                return self.data
            if isinstance(exc, ArubaConnectionError):
                raise UpdateFailedUnreachable(str(exc)) from exc
            raise UpdateFailed(str(exc)) from exc

        self._consecutive_failures = 0
        if self.topology_mode == TOPOLOGY_CLUSTER:
            issue_id = f"vc_vip_unreachable_{self.config_entry.entry_id}"
            vc_ip = (snapshot.summary.vc_ip or "").strip()
            get_vip_fails = getattr(self.client, "get_vc_vip_failure_count", None)
            vip_fails = get_vip_fails(vc_ip) if (vc_ip and callable(get_vip_fails)) else 0
            if vc_ip and vip_fails >= VC_VIP_FAILURE_ISSUE_THRESHOLD:
                issue_kwargs: dict[str, Any] = {}
                if callable(getattr(ir, "async_refresh_issues", None)):
                    issue_kwargs["config_entry_id"] = self.config_entry.entry_id
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    issue_id,
                    is_fixable=False,
                    is_persistent=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="vc_vip_unreachable",
                    translation_placeholders={
                        "site_name": self.site_name,
                        "vc_ip": vc_ip,
                        "conductor_ip": (
                            snapshot.summary.conductor_ip
                            or getattr(self.client, "active_host", None)
                            or ""
                        ),
                    },
                    **issue_kwargs,
                )
            elif not vc_ip or vip_fails == 0:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        now = snapshot.fetched_at or dt_util.utcnow()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        clients_updated = False
        missing_ids: list[str] = []
        if self.topology_mode == TOPOLOGY_CLUSTER and snapshot.access_points and self.known_aps:
            live_ids = {ap.stable_id for ap in snapshot.access_points}
            missing_ids = [sid for sid in list(self.known_aps) if sid not in live_ids]
        has_unchecked_missing_ap = bool(
            missing_ids
            and (
                self._firmware_info is None
                or any(sid not in self._checked_missing_aps for sid in missing_ids)
            )
        )

        refresh_interval = (
            ACTIVE_UPGRADE_FIRMWARE_REFRESH_SECONDS
            if self._firmware_info is not None and self._firmware_info.upgrade_in_progress
            else DEFAULT_FIRMWARE_REFRESH_SECONDS
        )
        if (
            self._last_firmware_fetch is None
            or (now - self._last_firmware_fetch).total_seconds() >= refresh_interval
            or has_unchecked_missing_ap
        ):
            fetch_fw = getattr(self.client, "async_fetch_firmware_details", None)
            if callable(fetch_fw):
                try:
                    fw_info, fw_check = await fetch_fw()
                    if fw_info is not None or fw_check is not None:
                        self._firmware_info = fw_info
                        self._firmware_check = fw_check
                    self._last_firmware_fetch = now
                except ArubaAuthError:
                    self._last_firmware_fetch = now
                except ArubaClientError as exc:
                    self._last_firmware_fetch = now
                    _LOGGER.debug(
                        "Auxiliary firmware refresh skipped for %s: %s",
                        self.site_name,
                        exc,
                    )
            else:
                self._last_firmware_fetch = now

        if self._firmware_info is not None or self._firmware_check is not None:
            snapshot = enrich_snapshot_with_firmware(
                snapshot,
                self._firmware_info,
                self._firmware_check,
            )

        online_ap_ips = [
            ap.ip_address.rstrip("*").strip()
            for ap in snapshot.access_points
            if ap.online and ap.ip_address
        ]
        preferred_ports = {
            ap.ip_address.rstrip("*").strip(): ap.uplink_port
            for ap in snapshot.access_points
            if ap.online and ap.ip_address and ap.uplink_port
        }

        if (
            self._last_telemetry_fetch is None
            or (now - self._last_telemetry_fetch).total_seconds()
            >= DEFAULT_TELEMETRY_REFRESH_SECONDS
        ):
            fetch_tel = getattr(self.client, "async_fetch_telemetry_stats", None)
            if callable(fetch_tel):
                try:
                    c_stats, ap_stats = await fetch_tel(online_ap_ips)
                    if c_stats is not None:
                        self._cluster_stats = c_stats
                    if ap_stats:
                        self._ap_stats_by_ip.update(ap_stats)
                    self._last_telemetry_fetch = now
                except ArubaAuthError:
                    self._last_telemetry_fetch = now
                except ArubaClientError as exc:
                    self._last_telemetry_fetch = now
                    _LOGGER.debug(
                        "Auxiliary telemetry stats refresh skipped for %s: %s",
                        self.site_name,
                        exc,
                    )
            else:
                self._last_telemetry_fetch = now

        if (
            self._last_interface_fetch is None
            or (now - self._last_interface_fetch).total_seconds()
            >= DEFAULT_INTERFACE_REFRESH_SECONDS
        ):
            fetch_if = getattr(
                self.client, "async_fetch_interface_and_wlan_details", None
            )
            if callable(fetch_if):
                try:
                    if_map, ssid_cfgs = await fetch_if(
                        online_ap_ips, preferred_ports=preferred_ports
                    )
                    if if_map:
                        self._interface_by_ip.update(if_map)
                    if ssid_cfgs:
                        self._ssid_configs = ssid_cfgs
                    self._last_interface_fetch = now
                except ArubaAuthError:
                    self._last_interface_fetch = now
                except ArubaClientError as exc:
                    self._last_interface_fetch = now
                    _LOGGER.debug(
                        "Auxiliary interface/WLAN refresh skipped for %s: %s",
                        self.site_name,
                        exc,
                    )
            else:
                self._last_interface_fetch = now
            get_led = getattr(self.client, "get_led_quiet_mode", None)
            if callable(get_led) and (led_val := get_led()) is not None:
                self._led_quiet_mode = led_val

        online_ap_targets = {
            ap.name: ap.ip_address.rstrip("*").strip()
            for ap in snapshot.access_points
            if ap.online and ap.name and ap.ip_address
        }
        if (
            self._last_client_traffic_fetch is None
            or (now - self._last_client_traffic_fetch).total_seconds()
            >= DEFAULT_CLIENT_TRAFFIC_REFRESH_SECONDS
        ):
            fetch_traffic = getattr(self.client, "async_fetch_client_traffic", None)
            if callable(fetch_traffic) and online_ap_targets:
                try:
                    per_ap_samples, failed_aps = await fetch_traffic(online_ap_targets)
                    if per_ap_samples:
                        self._client_traffic, self._client_traffic_counters = (
                            compute_client_traffic(
                                per_ap_samples,
                                self._client_traffic_counters,
                                now_monotonic=time.monotonic(),
                                collected_at=now,
                                failed_aps=failed_aps,
                            )
                        )
                    self._last_client_traffic_fetch = now
                except ArubaAuthError:
                    self._last_client_traffic_fetch = now
                except ArubaClientError as exc:
                    self._last_client_traffic_fetch = now
                    _LOGGER.debug(
                        "Auxiliary client traffic refresh skipped for %s: %s",
                        self.site_name,
                        exc,
                    )
            elif not callable(fetch_traffic):
                self._last_client_traffic_fetch = now

        snapshot = enrich_snapshot_with_telemetry(
            snapshot,
            cluster_stats=self._cluster_stats,
            ap_stats_by_ip=self._ap_stats_by_ip,
            interface_by_ip=self._interface_by_ip,
            ssid_configs=self._ssid_configs,
            led_quiet_mode=self._led_quiet_mode,
            client_traffic=self._client_traffic,
        )

        if missing_ids:
            self._checked_missing_aps.update(missing_ids)
            allowed_macs = {
                normalize_mac(m)
                for m in (self._firmware_info.allowed_ap_macs if self._firmware_info else ())
                if m
            }
            dev_reg = dr.async_get(self.hass)
            entry_id = self.config_entry.entry_id
            for sid in missing_ids:
                meta = self.known_aps.get(sid)
                if not meta:
                    continue
                ap_mac = normalize_mac(meta.get("mac", ""))
                ap_dev = dev_reg.async_get_device_by_identifier(
                    (DOMAIN, f"ap_{entry_id}_{sid}"), entry_id
                )
                if allowed_macs and ap_mac and ap_mac not in allowed_macs:
                    # Removed from cluster AP Allowlist -> prune device and cached metadata
                    self.known_aps.pop(sid, None)
                    self._checked_missing_aps.discard(sid)
                    ir.async_delete_issue(
                        self.hass, DOMAIN, f"ap_uplink_degraded_{entry_id}_{sid}"
                    )
                    self._active_uplink_issue_ids.discard(
                        f"ap_uplink_degraded_{entry_id}_{sid}"
                    )
                    old_ip = meta.get("ip_address", "")
                    if old_ip in self.known_cluster_ips:
                        self.known_cluster_ips.remove(old_ip)
                    if ap_dev is not None:
                        dev_reg.async_remove_device(ap_dev.id)
                    clients_updated = True
                    continue
                if ap_dev is None and self.data is not None:
                    # User explicitly removed offline AP device in Home Assistant UI
                    self.known_aps.pop(sid, None)
                    self._checked_missing_aps.discard(sid)
                    ir.async_delete_issue(
                        self.hass, DOMAIN, f"ap_uplink_degraded_{entry_id}_{sid}"
                    )
                    self._active_uplink_issue_ids.discard(
                        f"ap_uplink_degraded_{entry_id}_{sid}"
                    )
                    clients_updated = True
                    continue
                snapshot.access_points.append(
                    AccessPoint(
                        name=meta.get("name") or sid,
                        ip_address=meta.get("ip_address", ""),
                        serial=meta.get("serial") or sid,
                        model=meta.get("model", ""),
                        clients=0,
                        is_conductor=False,
                        online=False,
                        mac=ap_mac or None,
                        ap_class=meta.get("ap_class") or None,
                        primary_firmware=meta.get("sw_version") or None,
                        sw_version=meta.get("sw_version") or None,
                    )
                )

        for ap in snapshot.access_points:
            if not ap.online:
                self._ap_led_blinking.pop(ap.stable_id, None)
                continue
            self._checked_missing_aps.discard(ap.stable_id)
            ap_meta = {
                "name": ap.name,
                "ip_address": ap.ip_address,
                "serial": ap.serial,
                "mac": normalize_mac(ap.mac) if ap.mac else "",
                "model": ap.model,
                "ap_class": ap.ap_class or "",
                "sw_version": ap.primary_firmware or ap.sw_version or "",
            }
            if self.known_aps.get(ap.stable_id) != ap_meta:
                self.known_aps[ap.stable_id] = ap_meta
                clients_updated = True

        self._sync_device_registry_metadata(snapshot)
        self._sync_uplink_repairs(snapshot)

        for ssid in snapshot.all_ssids:
            self.discovered_ssids.add(ssid)

        get_peers = getattr(self.client, "get_known_peer_ips", None)
        if callable(get_peers):
            for peer_ip in get_peers():
                if peer_ip and peer_ip not in self.known_cluster_ips:
                    self.known_cluster_ips.append(peer_ip)
                    clients_updated = True
        prev_conductor = self._last_conductor_name
        curr_conductor = snapshot.master_ap_name or None
        if (
            self.data is not None
            and prev_conductor
            and curr_conductor
            and prev_conductor != curr_conductor
        ):
            self.hass.bus.async_fire(
                EVENT_CONDUCTOR_CHANGED,
                {
                    "site_name": self.site_name,
                    "from_ap": prev_conductor,
                    "to_ap": curr_conductor,
                },
            )
        if curr_conductor:
            self._last_conductor_name = curr_conductor

        for client in snapshot.clients:
            norm = normalize_mac(client.mac)
            prev_client = self.known_clients.get(norm)
            is_brand_new = (
                self.data is not None
                and prev_client is None
                and norm not in self.last_seen
                and evaluate_client(client, self.filter_config) != ClientDecision.IGNORE
            )
            if is_brand_new:
                self.hass.bus.async_fire(
                    EVENT_NEW_CLIENT,
                    {
                        "mac": norm,
                        "name": client.name,
                        "site_name": self.site_name,
                        "access_point": client.access_point or None,
                        "essid": client.essid or None,
                        "ip_address": client.ip_address or None,
                        "os": client.os or None,
                        "band": client.band or None,
                    },
                )
            if (
                self.data is not None
                and prev_client is not None
                and prev_client.access_point
                and client.access_point
                and prev_client.access_point != client.access_point
                and prev_client.access_point != "--"
                and client.access_point != "--"
                and evaluate_client(client, self.filter_config) != ClientDecision.IGNORE
            ):
                ent_id = er.async_get(self.hass).async_get_entity_id(
                    "device_tracker", DOMAIN, f"{self.config_entry.entry_id}_{norm}"
                )
                self.hass.bus.async_fire(
                    EVENT_CLIENT_ROAMED,
                    {
                        "entity_id": ent_id,
                        "mac": norm,
                        "name": client.name,
                        "site_name": self.site_name,
                        "from_ap": prev_client.access_point,
                        "to_ap": client.access_point,
                        "essid": client.essid or None,
                        "band": client.band or None,
                        "signal": client.signal,
                        "ip_address": client.ip_address or None,
                    },
                )
            self.last_seen[norm] = now
            self.known_clients[norm] = client
            if client.essid and client.essid != "--":
                self.last_known_essid[norm] = client.essid
            clients_updated = True
        if clients_updated:
            self.schedule_store_save()

        # Automatic periodic stale-client registry cleanup when configured (after runtime_data is ready)
        if (
            self.auto_purge_stale_days > 0
            and getattr(self.config_entry, "runtime_data", None) is not None
            and (
                self._last_auto_purge is None
                or (now - self._last_auto_purge) >= timedelta(hours=6)
            )
        ):
            self._last_auto_purge = now
            from .services import async_purge_stale_clients_for_entry  # noqa: PLC0415

            try:
                purged, _ = await async_purge_stale_clients_for_entry(
                    self.hass,
                    self.config_entry,
                    stale_days=self.auto_purge_stale_days,
                    skip_person_bound=True,
                    dry_run=False,
                )
                if purged:
                    _LOGGER.info(
                        "Auto-purged %d stale client(s) older than %d day(s) for '%s'",
                        len(purged),
                        self.auto_purge_stale_days,
                        self.site_name,
                    )
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("Automatic stale client purge skipped: %s", exc)

        return snapshot

    async def async_refresh_firmware_now(self) -> None:
        """Force an immediate firmware & image-check refresh outside normal 30-min cadence."""
        self._last_firmware_fetch = None
        await self.async_refresh()

    async def async_refresh_wlan_details_now(self) -> None:
        """Force an immediate WLAN & interface security refresh (e.g. after password rotation)."""
        self._last_interface_fetch = None
        await self.async_refresh()

    @callback
    def _sync_uplink_repairs(self, snapshot: ClusterSnapshot) -> None:
        """Create or auto-clear Repairs warnings for degraded Ethernet AP uplinks."""
        entry_id = self.config_entry.entry_id
        current_degraded: set[str] = set()
        refresh_fn = getattr(ir, "async_refresh_issues", None)
        refresh_ctx = (
            refresh_fn(
                self.hass,
                DOMAIN,
                issue_id_pattern=f"ap_uplink_degraded_{entry_id}_",
                config_entry_id=entry_id,
            )
            if callable(refresh_fn)
            else nullcontext()
        )

        with refresh_ctx:
            for ap in snapshot.access_points:
                issue_id = f"ap_uplink_degraded_{entry_id}_{ap.stable_id}"
                is_degraded = False
                if ap.online and ap.uplink_line_up is not False:
                    if (
                        ap.uplink_speed_mbps is not None
                        and 0 < ap.uplink_speed_mbps < DEGRADED_UPLINK_THRESHOLD_MBPS
                    ):
                        is_degraded = True
                    elif (ap.uplink_duplex or "").strip().lower() == "half":
                        is_degraded = True

                if is_degraded:
                    current_degraded.add(issue_id)
                    uplink_issue_kwargs: dict[str, Any] = {}
                    if callable(refresh_fn):
                        uplink_issue_kwargs["config_entry_id"] = entry_id
                    ir.async_create_issue(
                        self.hass,
                        DOMAIN,
                        issue_id,
                        is_fixable=False,
                        is_persistent=False,
                        severity=ir.IssueSeverity.WARNING,
                        translation_key="ap_uplink_degraded",
                        translation_placeholders={
                            "ap_name": ap.name,
                            "site_name": self.site_name,
                            "port": ap.uplink_port or "eth0",
                            "speed": (
                                f"{ap.uplink_speed_mbps} Mbit/s"
                                if ap.uplink_speed_mbps is not None
                                else "unknown"
                            ),
                            "duplex": ap.uplink_duplex or "unknown",
                        },
                        **uplink_issue_kwargs,
                    )
                elif not callable(refresh_fn):
                    ir.async_delete_issue(self.hass, DOMAIN, issue_id)

        if not callable(refresh_fn):
            for stale_id in self._active_uplink_issue_ids - current_degraded:
                ir.async_delete_issue(self.hass, DOMAIN, stale_id)
        self._active_uplink_issue_ids = current_degraded

    @callback
    def _sync_device_registry_metadata(self, snapshot: ClusterSnapshot) -> None:
        """Update Hub and AP DeviceEntry hardware/firmware fields only when values change."""
        dev_reg = dr.async_get(self.hass)
        entry_id = self.config_entry.entry_id

        hub_device = dev_reg.async_get_device_by_identifier(
            (DOMAIN, f"hub_{entry_id}"), entry_id
        )
        hub_sw = (
            (snapshot.firmware_info.primary_version if snapshot.firmware_info else None)
            or snapshot.summary.version
        )
        if hub_device is not None and hub_sw and getattr(hub_device, "sw_version", None) != hub_sw:
            dev_reg.async_update_device(hub_device.id, sw_version=hub_sw)

        for ap in snapshot.access_points:
            ap_dev = dev_reg.async_get_device_by_identifier(
                (DOMAIN, f"ap_{entry_id}_{ap.stable_id}"), entry_id
            )
            if ap_dev is None:
                continue
            updates: dict[str, Any] = {}
            target_sw = ap.primary_firmware or ap.sw_version
            if target_sw and getattr(ap_dev, "sw_version", None) != target_sw:
                updates["sw_version"] = target_sw
            target_hw = ap.ap_class or None
            if target_hw and getattr(ap_dev, "hw_version", None) != target_hw:
                updates["hw_version"] = target_hw
            target_serial = ap.serial if ap.serial and ap.serial not in ("-", "--") else None
            if target_serial and getattr(ap_dev, "serial_number", None) != target_serial:
                updates["serial_number"] = target_serial
            if updates:
                dev_reg.async_update_device(ap_dev.id, **updates)
