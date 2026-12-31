# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Tests for per-client room presence, diagnostic sensors, and traffic tracker attrs."""
from __future__ import annotations

import types
from typing import Any

from custom_components.aruba_instant.const import (
    CLIENT_CORE_SENSOR_SUFFIXES,
    CLIENT_RADIO_SENSOR_SUFFIXES,
    CONF_ENABLE_ROAMING_SENSORS,
    CONF_SITE_NAME,
    CONF_TOPOLOGY_MODE,
    DOMAIN,
    TOPOLOGY_CLUSTER,
)
from custom_components.aruba_instant.coordinator import ArubaDataUpdateCoordinator
from custom_components.aruba_instant.device_tracker import (
    ArubaClientScannerEntity,
    async_setup_entry as async_setup_dt,
)
from custom_components.aruba_instant.engine.client_traffic import parse_client_table
from custom_components.aruba_instant.engine.models import (
    AccessPoint,
    ClusterSnapshot,
    ClusterSummary,
    WirelessClient,
    WirelessNetwork,
)
from custom_components.aruba_instant.sensor import async_setup_entry as async_setup_sensor
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfDataRate
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)

CLI_T1 = """Client Table
------------
MAC                ESSID     BSSID              HT_State  Tx_Pkts  Tx_Retries  Tx_Rate  Rx_Rate  Client health (C/R)  Tx_Bytes  Rx_Bytes
---                -----     -----              --------  -------  ----------  -------  -------  -------------------  --------  --------
02:00:00:11:22:33  CorpWiFi  aa:bb:cc:00:00:01  HE        100      5           574      432      98/92                10000     20000
"""

CLI_T2 = """Client Table
------------
MAC                ESSID     BSSID              HT_State  Tx_Pkts  Tx_Retries  Tx_Rate  Rx_Rate  Client health (C/R)  Tx_Bytes  Rx_Bytes
---                -----     -----              --------  -------  ----------  -------  -------  -------------------  --------  --------
02:00:00:11:22:33  CorpWiFi  aa:bb:cc:00:00:01  HE        200      10          860      720      98/92                60000     120000
"""


async def test_client_sensors_area_auto_enable_and_tracker_traffic_attrs() -> None:
    """Verify all 10 client sensors, HA Area auto-enable, and device_tracker traffic attrs."""
    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="entry_cs_1",
        title="Aruba TestSite",
        data={CONF_SITE_NAME: "TestSite", CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER},
        options={CONF_ENABLE_ROAMING_SENSORS: False},
    )
    hass.config_entries._entries.append(entry)

    class _Client:
        def __init__(self) -> None:
            self.table = CLI_T1

        async def async_fetch_snapshot(self) -> ClusterSnapshot:
            return ClusterSnapshot(
                summary=ClusterSummary(name="TestSite"),
                networks=[
                    WirelessNetwork(
                        profile_name="CorpWiFi",
                        essid="CorpWiFi",
                        clients=1,
                        network_type="employee",
                        active=True,
                    )
                ],
                access_points=[
                    AccessPoint(
                        name="AP-Lobby",
                        ip_address="192.0.2.11",
                        serial="CNTEST0001",
                        model="325",
                        online=True,
                    )
                ],
                clients=[
                    WirelessClient(
                        mac="02:00:00:11:22:33",
                        ip_address="192.0.2.55",
                        name="Alice-Phone",
                        os="iOS",
                        essid="CorpWiFi",
                        access_point="AP-Lobby",
                        channel="36",
                        phy_type="ax",
                        role="authenticated",
                        ipv6_address="2001:db8::55",
                        signal=39,
                        speed_mbps=574,
                        band="5 GHz",
                    )
                ],
            )

        async def async_fetch_client_traffic(
            self, ap_targets: dict[str, str]
        ) -> tuple[dict[str, list[Any]], list[str]]:
            return ({name: parse_client_table(self.table) for name in ap_targets}, [])

        async def async_close(self) -> None:
            return None

    client = _Client()
    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=client,  # type: ignore[arg-type]
        site_name="TestSite",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    await coord.async_config_entry_first_refresh()
    entry.runtime_data = types.SimpleNamespace(
        coordinator=coord,
        site_name="TestSite",
        topology_mode=TOPOLOGY_CLUSTER,
        cluster_device_id="hub_dev_1",
        infrastructure_subentry_id="infra_sub",
        clients_subentry_id="cli_sub",
    )

    # Without HA Area assigned to AP device, `area` sensor defaults to disabled
    sensors_no_area: list[Any] = []
    await async_setup_sensor(hass, entry, lambda ents, **_kw: sensors_no_area.extend(ents))  # type: ignore[arg-type]
    by_uid = {s.unique_id: s for s in sensors_no_area if s.unique_id.startswith(f"{entry.entry_id}_02:00:00:11:22:33_")}
    assert len(by_uid) == len(CLIENT_CORE_SENSOR_SUFFIXES) + len(CLIENT_RADIO_SENSOR_SUFFIXES)
    assert by_uid[f"{entry.entry_id}_02:00:00:11:22:33_area"]._attr_entity_registry_enabled_default is False
    assert by_uid[f"{entry.entry_id}_02:00:00:11:22:33_ip_address"]._attr_entity_registry_enabled_default is True
    assert by_uid[f"{entry.entry_id}_02:00:00:11:22:33_os"]._attr_entity_registry_enabled_default is True
    assert by_uid[f"{entry.entry_id}_02:00:00:11:22:33_rx_rate"]._attr_entity_registry_enabled_default is False
    assert by_uid[f"{entry.entry_id}_02:00:00:11:22:33_tx_rate"]._attr_entity_registry_enabled_default is False

    # Assign HA Area "Lobby" to AP-Lobby device
    area_reg = ar.async_get(hass)
    lobby_area = area_reg.async_create("Lobby")
    dev_reg = dr.async_get(hass)
    ap_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"ap_{entry.entry_id}_CNTEST0001")},
        name="Aruba AP-Lobby",
    )
    ap_dev.area_id = lobby_area.id
    assert coord.has_any_ap_area() is True
    assert coord.get_client_ap_area("02:00:00:11:22:33") == "Lobby"

    # Trigger second traffic poll after 100s offset
    client.table = CLI_T2
    mac = "02:00:00:11:22:33"
    t_prev, tx_prev, rx_prev = coord._client_traffic_counters[mac]
    coord._client_traffic_counters[mac] = (t_prev - 100.0, tx_prev, rx_prev)
    coord._last_client_traffic_fetch = None
    await coord.async_refresh()

    # Check sensor values
    assert by_uid[f"{entry.entry_id}_{mac}_area"].native_value == "Lobby"
    assert by_uid[f"{entry.entry_id}_{mac}_ip_address"].native_value == "192.0.2.55"
    assert by_uid[f"{entry.entry_id}_{mac}_ip_address"].extra_state_attributes == {"ipv6": "2001:db8::55"}
    assert by_uid[f"{entry.entry_id}_{mac}_os"].native_value == "iOS"
    assert by_uid[f"{entry.entry_id}_{mac}_signal"].native_value == 39
    assert by_uid[f"{entry.entry_id}_{mac}_speed"].native_value == 574
    assert by_uid[f"{entry.entry_id}_{mac}_band_channel"].native_value == "5 GHz · Ch 36"
    assert by_uid[f"{entry.entry_id}_{mac}_rx_rate"].native_value == 8.0
    assert by_uid[f"{entry.entry_id}_{mac}_tx_rate"].native_value == 4.0
    assert by_uid[f"{entry.entry_id}_{mac}_rx_rate"]._attr_device_class == SensorDeviceClass.DATA_RATE
    assert by_uid[f"{entry.entry_id}_{mac}_rx_rate"]._attr_native_unit_of_measurement == UnitOfDataRate.KILOBITS_PER_SECOND
    assert by_uid[f"{entry.entry_id}_{mac}_tx_rate"]._attr_device_class == SensorDeviceClass.DATA_RATE
    assert by_uid[f"{entry.entry_id}_{mac}_tx_rate"]._attr_native_unit_of_measurement == UnitOfDataRate.KILOBITS_PER_SECOND

    # Check device_tracker unrecorded traffic attrs, ap_area, randomized_mac
    trackers: list[Any] = []
    await async_setup_dt(hass, entry, lambda ents, **_kw: trackers.extend(ents))  # type: ignore[arg-type]
    tracker = next(e for e in trackers if isinstance(e, ArubaClientScannerEntity))
    assert {"rx_kbps", "tx_kbps", "rx_rate_mbps", "tx_rate_mbps"} <= tracker._unrecorded_attributes
    t_attrs = tracker.extra_state_attributes
    assert t_attrs["ap_area"] == "Lobby"
    assert t_attrs["randomized_mac"] is True
    assert t_attrs["rx_kbps"] == 8.0
    assert t_attrs["tx_kbps"] == 4.0
    assert t_attrs["rx_rate_mbps"] == 720
    assert t_attrs["tx_rate_mbps"] == 860

    # sync_registry_filters enables `area` when AP has HA Area and enables radio sensors when toggled on
    ent_reg = er.async_get(hass)
    area_eid = "sensor.aruba_alice_phone_area"
    rx_eid = "sensor.aruba_alice_phone_rx_rate"
    ent_reg.entities.items[area_eid] = er.RegistryEntry(
        entity_id=area_eid,
        domain="sensor",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{mac}_area",
        config_entry_id=entry.entry_id,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    ent_reg.entities.items[rx_eid] = er.RegistryEntry(
        entity_id=rx_eid,
        domain="sensor",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{mac}_rx_rate",
        config_entry_id=entry.entry_id,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    entry.options[CONF_ENABLE_ROAMING_SENSORS] = True
    coord.sync_registry_filters()
    assert ent_reg.entities.items[area_eid].disabled_by is None
    assert ent_reg.entities.items[rx_eid].disabled_by is None

    # Regression: offline unselected-SSID (CREATE_DISABLED) client with disabled tracker
    # must NOT have its `area` sensor auto-enabled when APs have HA Areas;
    # offline tracked client with enabled tracker DOES get its `area` sensor enabled.
    offline_disabled_mac = "02:00:00:99:00:01"
    offline_enabled_mac = "02:00:00:99:00:02"
    ent_reg.entities.items["device_tracker.aruba_off_iot"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_off_iot",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{offline_disabled_mac}",
        config_entry_id=entry.entry_id,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    ent_reg.entities.items["sensor.aruba_off_iot_area"] = er.RegistryEntry(
        entity_id="sensor.aruba_off_iot_area",
        domain="sensor",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{offline_disabled_mac}_area",
        config_entry_id=entry.entry_id,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    ent_reg.entities.items["device_tracker.aruba_off_corp"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_off_corp",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{offline_enabled_mac}",
        config_entry_id=entry.entry_id,
        disabled_by=None,
    )
    ent_reg.entities.items["sensor.aruba_off_corp_area"] = er.RegistryEntry(
        entity_id="sensor.aruba_off_corp_area",
        domain="sensor",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{offline_enabled_mac}_area",
        config_entry_id=entry.entry_id,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    coord.sync_registry_filters()
    assert ent_reg.entities.items["sensor.aruba_off_iot_area"].disabled_by == er.RegistryEntryDisabler.INTEGRATION
    assert ent_reg.entities.items["sensor.aruba_off_corp_area"].disabled_by is None
