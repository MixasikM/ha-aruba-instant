# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Sensor platform for Aruba Instant cluster, per-AP radios, and roaming context."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    CLIENT_ALL_SENSOR_SUFFIXES,
    CLIENT_CORE_SENSOR_SUFFIXES,
    CLIENT_RADIO_SENSOR_SUFFIXES,
    NOISE_FLOOR_DRIFT_TOLERANCE_DB,
    TOPOLOGY_CLUSTER,
    UPTIME_BOOT_DRIFT_TOLERANCE_SECONDS,
)
from .coordinator import ArubaDataUpdateCoordinator, ArubaInstantConfigEntry
from .engine.filters import ClientDecision, evaluate_client
from .engine.models import (
    AccessPoint,
    WirelessClient,
    normalize_mac,
    parse_client_sensor_unique_id,
)
from .entity import (
    ArubaCoordinatorEntity,
    build_ap_device_info,
    build_hub_device_info,
    resolve_active_subentry_id,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Aruba cluster/site, AP, and optional client roaming sensors."""
    runtime_data = entry.runtime_data
    coordinator = runtime_data.coordinator
    site_name = runtime_data.site_name
    topology_mode = runtime_data.topology_mode
    hub_info = build_hub_device_info(entry.entry_id, site_name)

    static_entities: list[SensorEntity] = [
        ArubaClusterTotalClientsSensor(coordinator, site_name, hub_info),
        ArubaClusterThroughputInSensor(coordinator, site_name, hub_info),
        ArubaClusterThroughputOutSensor(coordinator, site_name, hub_info),
    ]
    if topology_mode == TOPOLOGY_CLUSTER:
        static_entities.extend(
            [
                ArubaClusterMasterApSensor(coordinator, site_name, hub_info),
                ArubaClusterFirmwareSensor(coordinator, site_name, hub_info),
            ]
        )
    async_add_entities(
        static_entities,
        config_subentry_id=resolve_active_subentry_id(
            entry, getattr(runtime_data, "infrastructure_subentry_id", None)
        ),
    )

    added_ssids: set[str] = set()
    added_ap_keys: set[str] = set()
    added_roaming_keys: set[tuple[str, str]] = set()

    # Restore each client diagnostic sensor independently using DeviceEntry name (not translated entity name)
    registry = er.async_get(hass)
    dev_registry = dr.async_get(hass)
    restored_roaming: list[SensorEntity] = []
    for reg_entry in registry.entities.get_entries_for_config_entry_id(entry.entry_id):
        if reg_entry.domain != SENSOR_DOMAIN:
            continue
        parsed_cs = parse_client_sensor_unique_id(
            entry.entry_id, reg_entry.unique_id, CLIENT_ALL_SENSOR_SUFFIXES
        )
        if parsed_cs is None:
            continue
        mac, sensor_kind = parsed_cs
        key = (mac, sensor_kind)
        if key in added_roaming_keys:
            continue
        device_id = getattr(reg_entry, "device_id", None)
        dev_entry = dev_registry.async_get(device_id) if device_id else None
        device_name = (
            (getattr(dev_entry, "name_by_user", None) or dev_entry.name)
            if dev_entry is not None
            else None
        )
        coordinator.restore_client(mac, device_name)
        client = coordinator.get_client(mac)
        if client is not None:
            added_roaming_keys.add(key)
            enabled = reg_entry.disabled_by is None
            cls = _CLIENT_SENSOR_CLASSES[sensor_kind]
            ent = cls(coordinator, client, enabled)
            ent.async_on_remove(lambda k=key: added_roaming_keys.discard(k))
            restored_roaming.append(ent)
    if restored_roaming:
        async_add_entities(
            restored_roaming,
            config_subentry_id=resolve_active_subentry_id(
                entry, getattr(runtime_data, "clients_subentry_id", None)
            ),
        )

    @callback
    def _async_discover_dynamic_sensors() -> None:
        """Add sensors for newly discovered SSIDs, APs, radios, and optional roaming clients."""
        snapshot = coordinator.data
        if snapshot is None:
            return
        new_infra_entities: list[SensorEntity] = []
        new_client_entities: list[SensorEntity] = []

        # 1. Per-SSID client count sensors
        for ssid in snapshot.all_ssids:
            if ssid in added_ssids:
                continue
            added_ssids.add(ssid)
            ent = ArubaSsidClientsSensor(coordinator, site_name, ssid, hub_info)
            ent.async_on_remove(lambda s=ssid: added_ssids.discard(s))
            new_infra_entities.append(ent)

        # 2. Per-AP telemetry sensors
        for ap in snapshot.access_points:
            ap_key = ap.stable_id
            ap_info = build_ap_device_info(coordinator, ap)
            base_sensors: list[tuple[str, type[SensorEntity]]] = [
                ("clients", ArubaApClientsSensor),
                ("5ghz_util", ArubaAp5GhzUtilSensor),
                ("24ghz_util", ArubaAp24GhzUtilSensor),
                ("5ghz_channel", ArubaAp5GhzChannelSensor),
                ("24ghz_channel", ArubaAp24GhzChannelSensor),
                ("5ghz_tx_power", ArubaAp5GhzTxPowerSensor),
                ("24ghz_tx_power", ArubaAp24GhzTxPowerSensor),
                ("5ghz_noise_floor", ArubaAp5GhzNoiseFloorSensor),
                ("24ghz_noise_floor", ArubaAp24GhzNoiseFloorSensor),
                ("cpu_utilization", ArubaApCpuUtilizationSensor),
                ("memory_free", ArubaApMemoryFreeSensor),
                ("throughput_in", ArubaApThroughputInSensor),
                ("throughput_out", ArubaApThroughputOutSensor),
                ("uplink_speed", ArubaApUplinkSpeedSensor),
                ("rx_total", ArubaApRxTotalSensor),
                ("tx_total", ArubaApTxTotalSensor),
                ("interfering_aps", ArubaApInterferingApsSensor),
                ("ip_address", ArubaApIpAddressSensor),
                ("firmware", ArubaApFirmwareSensor),
                ("uptime", ArubaApUptimeSensor),
            ]
            for metric_key, cls in base_sensors:
                uid_key = f"{ap_key}:{metric_key}"
                if uid_key not in added_ap_keys:
                    added_ap_keys.add(uid_key)
                    ent = cls(coordinator, ap, ap_info)  # type: ignore[call-arg]
                    ent.async_on_remove(lambda k=uid_key: added_ap_keys.discard(k))
                    new_infra_entities.append(ent)

            if (
                ap.radio_6ghz_channel
                or ap.radio_6ghz_utilization is not None
                or ap.radio_6ghz_power_dbm is not None
                or ap.radio_6ghz_noise_dbm is not None
            ):
                for metric_key_6g, cls_6g in (
                    ("6ghz_util", ArubaAp6GhzUtilSensor),
                    ("6ghz_channel", ArubaAp6GhzChannelSensor),
                    ("6ghz_tx_power", ArubaAp6GhzTxPowerSensor),
                    ("6ghz_noise_floor", ArubaAp6GhzNoiseFloorSensor),
                ):
                    uid_6g = f"{ap_key}:{metric_key_6g}"
                    if uid_6g not in added_ap_keys:
                        added_ap_keys.add(uid_6g)
                        ent_6g = cls_6g(coordinator, ap, ap_info)  # type: ignore[call-arg]
                        ent_6g.async_on_remove(lambda k=uid_6g: added_ap_keys.discard(k))
                        new_infra_entities.append(ent_6g)

        # 3. Per-client diagnostic sensors (5 lightweight core enabled by default, 5 radio/traffic opt-in)
        cfg = coordinator.filter_config
        radio_default_enabled = coordinator.enable_roaming_sensors
        has_ap_area = coordinator.has_any_ap_area()
        for client in snapshot.clients:
            mac = normalize_mac(client.mac)
            decision = evaluate_client(client, cfg)
            if decision == ClientDecision.IGNORE:
                continue
            track_enabled = decision == ClientDecision.TRACK_ENABLED
            for sensor_kind in CLIENT_CORE_SENSOR_SUFFIXES:
                rkey = (mac, sensor_kind)
                if rkey not in added_roaming_keys:
                    cls = _CLIENT_SENSOR_CLASSES[sensor_kind]
                    added_roaming_keys.add(rkey)
                    core_enabled = track_enabled and (
                        has_ap_area if sensor_kind == "area" else True
                    )
                    r_ent = cls(coordinator, client, core_enabled)
                    r_ent.async_on_remove(lambda k=rkey: added_roaming_keys.discard(k))
                    new_client_entities.append(r_ent)
            for sensor_kind in CLIENT_RADIO_SENSOR_SUFFIXES:
                rkey = (mac, sensor_kind)
                if rkey not in added_roaming_keys:
                    cls = _CLIENT_SENSOR_CLASSES[sensor_kind]
                    added_roaming_keys.add(rkey)
                    r_ent = cls(coordinator, client, track_enabled and radio_default_enabled)
                    r_ent.async_on_remove(lambda k=rkey: added_roaming_keys.discard(k))
                    new_client_entities.append(r_ent)

        if new_infra_entities:
            async_add_entities(
                new_infra_entities,
                config_subentry_id=resolve_active_subentry_id(
                    entry, getattr(runtime_data, "infrastructure_subentry_id", None)
                ),
            )
        if new_client_entities:
            async_add_entities(
                new_client_entities,
                config_subentry_id=resolve_active_subentry_id(
                    entry, getattr(runtime_data, "clients_subentry_id", None)
                ),
            )

    entry.async_on_unload(coordinator.async_add_listener(_async_discover_dynamic_sensors))
    _async_discover_dynamic_sensors()


class ArubaClusterTotalClientsSensor(ArubaCoordinatorEntity, SensorEntity):
    """Total connected clients across the cluster or Multi-AP site."""

    _attr_translation_key = "total_clients"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        hub_info: dr.DeviceInfo,
    ) -> None:
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{site_name}_total_clients",
            unique_id=f"{entry_id}_total_clients",
            device_info=hub_info,
        )

    @property
    def native_value(self) -> int | None:
        if self.coordinator.data is None:
            return None
        return len(self.coordinator.data.clients)


class ArubaClusterThroughputInSensor(ArubaCoordinatorEntity, SensorEntity):
    """Cluster/site aggregate inbound Wi-Fi throughput (`Mbit/s`)."""

    _attr_translation_key = "cluster_throughput_in"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"throughput_bps", "frames_fps"})

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        hub_info: dr.DeviceInfo,
    ) -> None:
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{site_name}_throughput_in",
            unique_id=f"{entry_id}_throughput_in",
            device_info=hub_info,
        )

    @property
    def native_value(self) -> float | None:
        cs = self.coordinator.data.cluster_stats if self.coordinator.data else None
        if cs is None or cs.throughput_in_bps is None:
            return None
        return round(cs.throughput_in_bps / 1_000_000, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        cs = self.coordinator.data.cluster_stats if self.coordinator.data else None
        if cs is None or cs.throughput_in_bps is None:
            return {}
        return {
            "throughput_bps": cs.throughput_in_bps,
            "frames_fps": cs.frames_in_fps,
        }


class ArubaClusterThroughputOutSensor(ArubaCoordinatorEntity, SensorEntity):
    """Cluster/site aggregate outbound Wi-Fi throughput (`Mbit/s`)."""

    _attr_translation_key = "cluster_throughput_out"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"throughput_bps", "frames_fps"})

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        hub_info: dr.DeviceInfo,
    ) -> None:
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{site_name}_throughput_out",
            unique_id=f"{entry_id}_throughput_out",
            device_info=hub_info,
        )

    @property
    def native_value(self) -> float | None:
        cs = self.coordinator.data.cluster_stats if self.coordinator.data else None
        if cs is None or cs.throughput_out_bps is None:
            return None
        return round(cs.throughput_out_bps / 1_000_000, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        cs = self.coordinator.data.cluster_stats if self.coordinator.data else None
        if cs is None or cs.throughput_out_bps is None:
            return {}
        return {
            "throughput_bps": cs.throughput_out_bps,
            "frames_fps": cs.frames_out_fps,
        }


class ArubaClusterMasterApSensor(ArubaCoordinatorEntity, SensorEntity):
    """Current Conductor / Master AP name in Virtual Controller cluster mode."""

    _attr_translation_key = "master_ap"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        hub_info: dr.DeviceInfo,
    ) -> None:
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{site_name}_master_ap",
            unique_id=f"{entry_id}_master_ap",
            device_info=hub_info,
        )

    @property
    def native_value(self) -> str | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.master_ap_name


class ArubaClusterFirmwareSensor(ArubaCoordinatorEntity, SensorEntity):
    """Active firmware version and partition/DRT details for the Virtual Controller cluster."""

    _attr_translation_key = "cluster_firmware"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        hub_info: dr.DeviceInfo,
    ) -> None:
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{site_name}_firmware",
            unique_id=f"{entry_id}_firmware",
            device_info=hub_info,
        )

    @property
    def native_value(self) -> str | None:
        snap = self.coordinator.data
        if snap is None:
            return None
        if snap.firmware_info and snap.firmware_info.primary_version:
            return snap.firmware_info.primary_version
        return snap.summary.version

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snap = self.coordinator.data
        if snap is None or snap.firmware_info is None:
            return {}
        fw = snap.firmware_info
        chk = snap.firmware_check
        return {
            "backup_firmware": fw.backup_version,
            "primary_build_time": fw.primary_build_time,
            "backup_build_time": fw.backup_build_time,
            "image_classes": list(fw.image_classes) if fw.image_classes else None,
            "model_version": fw.model_version_line,
            "last_reboot_cause": fw.last_reboot_cause,
            "upgrade_in_progress": fw.upgrade_in_progress,
            "drt_version": chk.new_drt_version if chk else None,
        }


class ArubaSsidClientsSensor(ArubaCoordinatorEntity, SensorEntity):
    """Active client count for a specific discovered SSID."""

    _attr_translation_key = "ssid_clients"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"rx_kbps", "tx_kbps", "total_mbps"})

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        ssid: str,
        hub_info: dr.DeviceInfo,
    ) -> None:
        self._ssid = ssid
        self._attr_translation_placeholders = {"ssid": ssid}
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{site_name}_ssid_{ssid}_clients",
            unique_id=f"{entry_id}_ssid_{ssid}_clients",
            device_info=hub_info,
        )

    @property
    def native_value(self) -> int | None:
        if self.coordinator.data is None:
            return None
        for net in self.coordinator.data.networks:
            if net.essid == self._ssid:
                return net.clients
        return sum(1 for c in self.coordinator.data.clients if c.essid == self._ssid)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rx_kbps, tx_kbps = self.coordinator.get_ssid_traffic_kbps(self._ssid)
        total_mbps = round((rx_kbps + tx_kbps) / 1000.0, 2)
        return {
            "ssid": self._ssid,
            "rx_kbps": rx_kbps,
            "tx_kbps": tx_kbps,
            "total_mbps": total_mbps,
        }


class _BaseArubaApSensor(ArubaCoordinatorEntity, SensorEntity):
    """Base entity for per-AP telemetry sensors."""

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
        metric_slug: str,
        uid_suffix: str,
    ) -> None:
        self._ap_id = ap.stable_id
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{ap.name}_{metric_slug}",
            unique_id=f"{entry_id}_ap_{self._ap_id}_{uid_suffix}",
            device_info=ap_info,
            fallback_slug=f"{ap.stable_id}_{metric_slug}",
        )

    def _current_ap(self) -> AccessPoint | None:
        if self.coordinator.data is None:
            return None
        for ap in self.coordinator.data.access_points:
            if ap.stable_id == self._ap_id:
                return ap
        return None

    @property
    def available(self) -> bool:
        """Mark AP telemetry unavailable when the AP itself is offline."""
        if not super().available:
            return False
        ap = self._current_ap()
        return ap is not None and ap.online


class ArubaApClientsSensor(_BaseArubaApSensor):
    """Connected clients count on a physical Access Point."""

    _attr_translation_key = "ap_clients"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "clients", "clients")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.clients if ap is not None else None


class ArubaAp5GhzUtilSensor(_BaseArubaApSensor):
    """5 GHz channel utilization percentage on a physical Access Point."""

    _attr_translation_key = "utilization_5ghz"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "5ghz_utilization", "5ghz_util")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.radio_5ghz_utilization if ap is not None else None


class ArubaAp24GhzUtilSensor(_BaseArubaApSensor):
    """2.4 GHz channel utilization percentage on a physical Access Point."""

    _attr_translation_key = "utilization_2_4ghz"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "2_4ghz_utilization", "24ghz_util")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.radio_2_4ghz_utilization if ap is not None else None


class ArubaAp6GhzUtilSensor(_BaseArubaApSensor):
    """6 GHz channel utilization percentage on Wi-Fi 6E/7 Access Points."""

    _attr_translation_key = "utilization_6ghz"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "6ghz_utilization", "6ghz_util")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.radio_6ghz_utilization if ap is not None else None


class ArubaAp5GhzChannelSensor(_BaseArubaApSensor):
    """5 GHz radio channel sensor on a physical Access Point (recorded for ARM history)."""

    _attr_translation_key = "channel_5ghz"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "5ghz_channel", "5ghz_channel")

    @property
    def native_value(self) -> str | None:
        ap = self._current_ap()
        if ap is None or not ap.radio_5ghz_channel or ap.radio_5ghz_channel == "--":
            return None
        return ap.radio_5ghz_channel


class ArubaAp24GhzChannelSensor(_BaseArubaApSensor):
    """2.4 GHz radio channel sensor on a physical Access Point (recorded for ARM history)."""

    _attr_translation_key = "channel_2_4ghz"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "2_4ghz_channel", "24ghz_channel")

    @property
    def native_value(self) -> str | None:
        ap = self._current_ap()
        if ap is None or not ap.radio_2_4ghz_channel or ap.radio_2_4ghz_channel == "--":
            return None
        return ap.radio_2_4ghz_channel


class ArubaAp6GhzChannelSensor(_BaseArubaApSensor):
    """6 GHz radio channel sensor on Wi-Fi 6E/7 Access Points (recorded for ARM history)."""

    _attr_translation_key = "channel_6ghz"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "6ghz_channel", "6ghz_channel")

    @property
    def native_value(self) -> str | None:
        ap = self._current_ap()
        if ap is None or not ap.radio_6ghz_channel or ap.radio_6ghz_channel == "--":
            return None
        return ap.radio_6ghz_channel


class ArubaAp5GhzTxPowerSensor(_BaseArubaApSensor):
    """5 GHz radio transmit power (`dBm`, Tier 2 state-change only)."""

    _attr_translation_key = "tx_power_5ghz"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "5ghz_tx_power", "5ghz_tx_power")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.radio_5ghz_power_dbm if ap is not None else None


class ArubaAp24GhzTxPowerSensor(_BaseArubaApSensor):
    """2.4 GHz radio transmit power (`dBm`, Tier 2 state-change only)."""

    _attr_translation_key = "tx_power_2_4ghz"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "2_4ghz_tx_power", "24ghz_tx_power")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.radio_2_4ghz_power_dbm if ap is not None else None


class ArubaAp6GhzTxPowerSensor(_BaseArubaApSensor):
    """6 GHz radio transmit power (`dBm`, Tier 2 state-change only)."""

    _attr_translation_key = "tx_power_6ghz"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "6ghz_tx_power", "6ghz_tx_power")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.radio_6ghz_power_dbm if ap is not None else None


class _BaseArubaApNoiseFloorSensor(_BaseArubaApSensor):
    """Base noise-floor sensor with 2 dB deadband suppression to prevent 15s Recorder churn."""

    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
        metric_slug: str,
        uid_suffix: str,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, metric_slug, uid_suffix)
        self._cached_noise_dbm: int | None = None

    def _filtered_noise(self, raw_val: int | None) -> int | None:
        if raw_val is None:
            return None
        if (
            self._cached_noise_dbm is None
            or abs(raw_val - self._cached_noise_dbm) >= NOISE_FLOOR_DRIFT_TOLERANCE_DB
        ):
            self._cached_noise_dbm = raw_val
        return self._cached_noise_dbm


class ArubaAp5GhzNoiseFloorSensor(_BaseArubaApNoiseFloorSensor):
    """5 GHz radio noise floor (`dBm`, 2 dB deadband)."""

    _attr_translation_key = "noise_floor_5ghz"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "5ghz_noise_floor", "5ghz_noise_floor")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return self._filtered_noise(ap.radio_5ghz_noise_dbm if ap is not None else None)


class ArubaAp24GhzNoiseFloorSensor(_BaseArubaApNoiseFloorSensor):
    """2.4 GHz radio noise floor (`dBm`, 2 dB deadband)."""

    _attr_translation_key = "noise_floor_2_4ghz"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "2_4ghz_noise_floor", "24ghz_noise_floor")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return self._filtered_noise(ap.radio_2_4ghz_noise_dbm if ap is not None else None)


class ArubaAp6GhzNoiseFloorSensor(_BaseArubaApNoiseFloorSensor):
    """6 GHz radio noise floor (`dBm`, 2 dB deadband)."""

    _attr_translation_key = "noise_floor_6ghz"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "6ghz_noise_floor", "6ghz_noise_floor")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return self._filtered_noise(ap.radio_6ghz_noise_dbm if ap is not None else None)


class ArubaApCpuUtilizationSensor(_BaseArubaApSensor):
    """Access Point CPU utilization percentage (`%`, Tier 1 statistics)."""

    _attr_translation_key = "ap_cpu_utilization"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "cpu_utilization", "cpu_utilization")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.cpu_utilization if ap is not None else None


class ArubaApMemoryFreeSensor(_BaseArubaApSensor):
    """Access Point free RAM (`MB`, Tier 1 statistics)."""

    _attr_translation_key = "ap_memory_free"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.MEGABYTES
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "memory_free", "memory_free")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.memory_free_mb if ap is not None else None


class ArubaApThroughputInSensor(_BaseArubaApSensor):
    """Per-AP inbound wireless throughput (`Mbit/s`, Tier 1 statistics)."""

    _attr_translation_key = "ap_throughput_in"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"throughput_bps"})

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "throughput_in", "throughput_in")

    @property
    def native_value(self) -> float | None:
        ap = self._current_ap()
        if ap is None or ap.throughput_in_bps is None:
            return None
        return round(ap.throughput_in_bps / 1_000_000, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ap = self._current_ap()
        if ap is None or ap.throughput_in_bps is None:
            return {}
        return {"throughput_bps": ap.throughput_in_bps}


class ArubaApThroughputOutSensor(_BaseArubaApSensor):
    """Per-AP outbound wireless throughput (`Mbit/s`, Tier 1 statistics)."""

    _attr_translation_key = "ap_throughput_out"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({"throughput_bps"})

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "throughput_out", "throughput_out")

    @property
    def native_value(self) -> float | None:
        ap = self._current_ap()
        if ap is None or ap.throughput_out_bps is None:
            return None
        return round(ap.throughput_out_bps / 1_000_000, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ap = self._current_ap()
        if ap is None or ap.throughput_out_bps is None:
            return {}
        return {"throughput_bps": ap.throughput_out_bps}


class ArubaApUplinkSpeedSensor(_BaseArubaApSensor):
    """AP Ethernet uplink negotiated speed (`Mbit/s`, Tier 2 state-change + Tier 3 live attrs)."""

    _attr_translation_key = "ap_uplink_speed"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"uplink_port", "duplex", "rx_crc_errors"})

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "uplink_speed", "uplink_speed")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.uplink_speed_mbps if ap is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ap = self._current_ap()
        if ap is None or ap.uplink_speed_mbps is None:
            return {}
        return {
            "uplink_port": ap.uplink_port,
            "duplex": ap.uplink_duplex,
            "rx_crc_errors": ap.rx_crc_errors,
        }


class ArubaApRxTotalSensor(_BaseArubaApSensor):
    """Total received Ethernet traffic on the AP uplink (`GB`, Tier 1 `TOTAL_INCREASING`)."""

    _attr_translation_key = "ap_rx_total"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.GIGABYTES
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 2

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "rx_total", "rx_total")

    @property
    def native_value(self) -> float | None:
        ap = self._current_ap()
        if ap is None or ap.rx_bytes is None:
            return None
        return round(ap.rx_bytes / 1_000_000_000, 2)


class ArubaApTxTotalSensor(_BaseArubaApSensor):
    """Total transmitted Ethernet traffic on the AP uplink (`GB`, Tier 1 `TOTAL_INCREASING`)."""

    _attr_translation_key = "ap_tx_total"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.GIGABYTES
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 2

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "tx_total", "tx_total")

    @property
    def native_value(self) -> float | None:
        ap = self._current_ap()
        if ap is None or ap.tx_bytes is None:
            return None
        return round(ap.tx_bytes / 1_000_000_000, 2)


class ArubaApInterferingApsSensor(_BaseArubaApSensor):
    """Neighboring interfering AP count detected by ARM (Tier 2 state-change only)."""

    _attr_translation_key = "ap_interfering_aps"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "interfering_aps", "interfering_aps")

    @property
    def native_value(self) -> int | None:
        ap = self._current_ap()
        return ap.interfering_aps if ap is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ap = self._current_ap()
        if ap is None or ap.rogue_aps is None:
            return {}
        return {"rogue_aps": ap.rogue_aps}


class ArubaApIpAddressSensor(_BaseArubaApSensor):
    """Management IPv4/IPv6 address sensor on a physical Access Point."""

    _attr_translation_key = "ap_ip_address"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "ip_address", "ip_address")

    @property
    def available(self) -> bool:
        """Retain the last known AP IP address even while the AP itself is offline."""
        return super(_BaseArubaApSensor, self).available and self.native_value is not None

    @property
    def native_value(self) -> str | None:
        ap = self._current_ap()
        if ap is None or not ap.ip_address or ap.ip_address in ("-", "--"):
            return None
        return ap.ip_address


class ArubaApFirmwareSensor(_BaseArubaApSensor):
    """Per-AP active firmware, backup partition, AP image class, serial, and MAC diagnostics."""

    _attr_translation_key = "ap_firmware"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "firmware", "firmware")

    @property
    def native_value(self) -> str | None:
        ap = self._current_ap()
        if ap is None:
            return None
        return ap.primary_firmware or ap.sw_version

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ap = self._current_ap()
        if ap is None:
            return {}
        return {
            "backup_firmware": ap.backup_firmware,
            "ap_class": ap.ap_class,
            "upgrade_status": ap.upgrade_status,
            "upgrade_error": ap.upgrade_error,
            "serial_number": ap.serial if ap.serial and ap.serial not in ("-", "--") else None,
            "mac_address": dr.format_mac(ap.mac) if ap.mac else None,
        }


class ArubaApUptimeSensor(_BaseArubaApSensor):
    """Last-boot timestamp sensor with 120s jitter suppression to prevent Recorder bloat."""

    _attr_translation_key = "uptime"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
        ap_info: dr.DeviceInfo,
    ) -> None:
        super().__init__(coordinator, ap, ap_info, "uptime", "uptime")
        self._cached_boot_dt: datetime | None = None

    @property
    def native_value(self) -> datetime | None:
        ap = self._current_ap()
        if ap is None or ap.uptime_seconds is None:
            return None
        ref_now = (
            self.coordinator.data.fetched_at
            if self.coordinator.data and self.coordinator.data.fetched_at
            else dt_util.utcnow()
        )
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=timezone.utc)
        computed_boot = ref_now - timedelta(seconds=ap.uptime_seconds)
        if (
            self._cached_boot_dt is None
            or abs((computed_boot - self._cached_boot_dt).total_seconds())
            > UPTIME_BOOT_DRIFT_TOLERANCE_SECONDS
        ):
            self._cached_boot_dt = computed_boot
        return self._cached_boot_dt

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ap = self._current_ap()
        if ap is None or not ap.last_reboot_cause:
            return {}
        return {"last_reboot_cause": ap.last_reboot_cause}


class _BaseClientRoamingSensor(ArubaCoordinatorEntity, SensorEntity):
    """Optional diagnostic sensor tracking a client's active AP or SSID."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
        metric_slug: str,
    ) -> None:
        self._mac = normalize_mac(client.mac)
        formatted_mac = dr.format_mac(self._mac)
        display_name = client.name.strip() or formatted_mac
        entry_id = coordinator.config_entry.entry_id
        device_info = dr.DeviceInfo(
            connections={(dr.CONNECTION_NETWORK_MAC, formatted_mac)},
            name=display_name,
        )
        super().__init__(
            coordinator=coordinator,
            platform_domain=SENSOR_DOMAIN,
            object_id_slug=f"{display_name}_{metric_slug}",
            unique_id=f"{entry_id}_{self._mac}_{metric_slug}",
            device_info=device_info,
            fallback_slug=f"{formatted_mac}_{metric_slug}",
        )
        self._attr_entity_registry_enabled_default = enabled_default


class ArubaClientAccessPointSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's current Access Point."""

    _attr_translation_key = "client_access_point"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "access_point")

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        client = self.coordinator.get_client(self._mac)
        return client.access_point or None if client is not None else None


class ArubaClientSsidSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's current ESSID."""

    _attr_translation_key = "client_ssid"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "ssid")

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        client = self.coordinator.get_client(self._mac)
        return client.essid or None if client is not None else None


class ArubaClientAreaSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the live HA Area of the hosting Access Point."""

    _attr_translation_key = "client_area"
    _attr_icon = "mdi:map-marker-radius"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "area")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.get_client_ap_area(self._mac)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        area_name, area_id = self.coordinator.get_client_ap_area_info(self._mac)
        if area_name is None:
            return {}
        client = self.coordinator.get_client(self._mac)
        return {
            "area_id": area_id,
            "access_point": client.access_point or None if client is not None else None,
        }


class ArubaClientIpAddressSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's current IPv4/IPv6 address."""

    _attr_translation_key = "client_ip_address"
    _attr_icon = "mdi:ip-network"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "ip_address")

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        client = self.coordinator.get_client(self._mac)
        if client is None or client.ip_address in ("", "0.0.0.0", "--"):
            return None
        return client.ip_address

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.is_client_connected(self._mac):
            return {}
        client = self.coordinator.get_client(self._mac)
        if client is None or not client.ipv6_address:
            return {}
        return {"ipv6": client.ipv6_address}


class ArubaClientOsSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's fingerprinted OS."""

    _attr_translation_key = "client_os"
    _attr_icon = "mdi:devices"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "os")

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        client = self.coordinator.get_client(self._mac)
        if client is None:
            return None
        os_name = client.os.strip()
        return os_name if os_name not in ("", "-", "--") else None


class ArubaClientSignalSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's Wi-Fi signal-to-noise ratio (SNR in dB)."""

    _attr_translation_key = "client_signal"
    _attr_icon = "mdi:wifi-strength-3"
    _attr_native_unit_of_measurement = "dB"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "signal")

    @property
    def native_value(self) -> int | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        client = self.coordinator.get_client(self._mac)
        return client.signal if client is not None else None


class ArubaClientSpeedSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's current Wi-Fi PHY link speed."""

    _attr_translation_key = "client_speed"
    _attr_icon = "mdi:speedometer"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "speed")

    @property
    def native_value(self) -> int | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        client = self.coordinator.get_client(self._mac)
        return client.speed_mbps if client is not None else None


class ArubaClientBandChannelSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's active Wi-Fi band, channel, and PHY."""

    _attr_translation_key = "client_band_channel"
    _attr_icon = "mdi:radio-tower"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "band_channel")

    def _clean_radio_parts(self) -> tuple[str | None, str | None, str | None]:
        client = self.coordinator.get_client(self._mac)
        if client is None:
            return (None, None, None)
        band = (client.band or "").strip()
        ch = (client.channel or "").strip()
        phy = (client.phy_type or "").strip()
        return (
            band if band not in ("", "-", "--") else None,
            ch if ch not in ("", "-", "--") else None,
            phy if phy not in ("", "-", "--") else None,
        )

    @property
    def native_value(self) -> str | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        band, ch, _phy = self._clean_radio_parts()
        if band and ch:
            return f"{band} · Ch {ch}"
        if band:
            return band
        if ch:
            return f"Ch {ch}"
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.is_client_connected(self._mac):
            return {}
        band, ch, phy = self._clean_radio_parts()
        return {
            "band": band,
            "channel": ch,
            "phy_type": phy,
        }


class ArubaClientRxRateSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's live RX traffic rate in kbit/s."""

    _attr_translation_key = "client_rx_rate"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfDataRate.KILOBITS_PER_SECOND
    _attr_icon = "mdi:download-network-outline"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "rx_rate")

    @property
    def native_value(self) -> float | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        rate = self.coordinator.get_client_traffic(self._mac)
        return rate.rx_kbps if rate is not None else None


class ArubaClientTxRateSensor(_BaseClientRoamingSensor):
    """Diagnostic sensor reporting the client's live TX traffic rate in kbit/s."""

    _attr_translation_key = "client_tx_rate"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfDataRate.KILOBITS_PER_SECOND
    _attr_icon = "mdi:upload-network-outline"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        client: WirelessClient,
        enabled_default: bool,
    ) -> None:
        super().__init__(coordinator, client, enabled_default, "tx_rate")

    @property
    def native_value(self) -> float | None:
        if not self.coordinator.is_client_connected(self._mac):
            return None
        rate = self.coordinator.get_client_traffic(self._mac)
        return rate.tx_kbps if rate is not None else None


_CLIENT_SENSOR_CLASSES: dict[str, type[_BaseClientRoamingSensor]] = {
    "access_point": ArubaClientAccessPointSensor,
    "area": ArubaClientAreaSensor,
    "ssid": ArubaClientSsidSensor,
    "ip_address": ArubaClientIpAddressSensor,
    "os": ArubaClientOsSensor,
    "signal": ArubaClientSignalSensor,
    "speed": ArubaClientSpeedSensor,
    "band_channel": ArubaClientBandChannelSensor,
    "rx_rate": ArubaClientRxRateSensor,
    "tx_rate": ArubaClientTxRateSensor,
}
