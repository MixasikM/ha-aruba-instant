# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Tests for guest presence occupancy binary sensor and MAC exclusion service."""
from __future__ import annotations

from datetime import timedelta
import types
from typing import Any

import pytest

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.aruba_instant.binary_sensor import (
    ArubaClusterGuestsPresentBinarySensor,
    async_setup_entry as async_setup_binary_sensor,
)
from custom_components.aruba_instant.config_flow import ArubaOptionsFlow
from custom_components.aruba_instant.const import (
    CONF_CONSIDER_HOME,
    CONF_GUEST_PRESENCE_EXCLUDED_MACS,
    CONF_SITE_NAME,
    CONF_TOPOLOGY_MODE,
    DOMAIN,
    SERVICE_EXCLUDE_GUEST_PRESENCE_MAC,
    TOPOLOGY_CLUSTER,
)
from custom_components.aruba_instant.coordinator import ArubaDataUpdateCoordinator
from custom_components.aruba_instant.engine.models import (
    AccessPoint,
    ClusterSnapshot,
    ClusterSummary,
    WirelessClient,
    WirelessNetwork,
    is_randomized_mac,
    is_valid_mac,
)
from custom_components.aruba_instant.services import async_register_services


def _make_entry(hass: HomeAssistant, options: dict[str, Any] | None = None) -> ConfigEntry:
    entry = ConfigEntry(
        entry_id="entry_guests_1",
        title="Aruba TestSite",
        data={
            CONF_SITE_NAME: "TestSite",
            CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER,
            "nodes": [{"host": "192.0.2.10", "username": "admin", "password": "secret"}],
        },
        options=dict(options or {}),
    )
    hass.config_entries._entries.append(entry)
    return entry


def _make_client(
    mac: str,
    name: str,
    essid: str,
    *,
    ip: str = "192.0.2.50",
    signal: int = 32,
) -> WirelessClient:
    return WirelessClient(
        mac=mac,
        ip_address=ip,
        name=name,
        os="iOS",
        essid=essid,
        access_point="AP-Lobby",
        channel="36",
        phy_type="ac",
        role="guest",
        ipv6_address=None,
        signal=signal,
        speed_mbps=433,
        band="5 GHz",
    )


def test_mac_validation_and_randomized_mac_detection() -> None:
    """Validate strict MAC checking and IEEE 802 locally administered unicast detection."""
    assert is_valid_mac("aa:bb:cc:11:22:33") is True
    assert is_valid_mac("AA-BB-CC-11-22-33") is True
    assert is_valid_mac("aabbcc112233") is True
    assert is_valid_mac("not-a-mac") is False
    assert is_valid_mac("aa:bb:cc:11:22") is False

    # 0x02 = locally administered unicast (randomized); 0x00 = OUI; 0x03 = multicast
    assert is_randomized_mac("02:00:00:11:22:33") is True
    assert is_randomized_mac("a6:11:22:33:44:55") is True
    assert is_randomized_mac("00:11:22:33:44:55") is False
    assert is_randomized_mac("03:00:00:11:22:33") is False
    assert is_randomized_mac("invalid") is False

    guest = _make_client("02:00:00:11:22:33", "Guest-Phone", "Guest WiFi")
    assert guest.randomized_mac is True
    laptop = _make_client("00:11:22:33:44:55", "Work-Laptop", "CorpWiFi")
    assert laptop.randomized_mac is False


async def test_guests_present_skipped_without_guest_ssid() -> None:
    """Do not create guests_present binary sensor when no guest SSID exists."""
    hass = HomeAssistant()
    entry = _make_entry(hass)

    class _NoGuestClient:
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
            )

        async def async_close(self) -> None:
            return None

    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=_NoGuestClient(),  # type: ignore[arg-type]
        site_name="TestSite",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    await coord.async_config_entry_first_refresh()
    entry.runtime_data = types.SimpleNamespace(
        coordinator=coord,
        site_name="TestSite",
        cluster_device_id="hub_dev_1",
        infrastructure_subentry_id="infra_sub",
    )

    added: list[Any] = []
    await async_setup_binary_sensor(hass, entry, lambda ents, **_kw: added.extend(ents))  # type: ignore[arg-type]
    assert not any(isinstance(e, ArubaClusterGuestsPresentBinarySensor) for e in added)


async def test_guests_present_lifecycle_hysteresis_and_exclude_service() -> None:
    """Verify guests_present state, consider_home hysteresis, attributes, and exclude service."""
    hass = HomeAssistant()
    entry = _make_entry(hass, options={CONF_CONSIDER_HOME: 180})

    class _GuestClient:
        def __init__(self) -> None:
            self.clients: list[WirelessClient] = [
                _make_client("00:11:22:33:44:55", "Corp-Laptop", "CorpWiFi"),
            ]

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
                    ),
                    WirelessNetwork(
                        profile_name="GuestWiFi",
                        essid="Guest WiFi",
                        clients=len(
                            [c for c in self.clients if c.essid == "Guest WiFi"]
                        ),
                        network_type="guest",
                        active=True,
                    ),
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
                clients=list(self.clients),
            )

        async def async_close(self) -> None:
            return None

    client = _GuestClient()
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
        cluster_device_id="hub_dev_1",
        infrastructure_subentry_id="infra_sub",
    )

    added: list[Any] = []
    await async_setup_binary_sensor(hass, entry, lambda ents, **_kw: added.extend(ents))  # type: ignore[arg-type]
    guest_bs = next(e for e in added if isinstance(e, ArubaClusterGuestsPresentBinarySensor))
    assert guest_bs.entity_id == "binary_sensor.aruba_testsite_guests_present"
    assert guest_bs._attr_device_class == BinarySensorDeviceClass.OCCUPANCY
    assert {"guest_details", "excluded_guest_details"} <= guest_bs._unrecorded_attributes
    # Non-guest client does not trigger occupancy
    assert guest_bs.is_on is False
    assert guest_bs.extra_state_attributes["guest_count"] == 0

    # Guest connects with randomized MAC
    guest_phone = _make_client("02:00:00:aa:bb:cc", "Visitor-Phone", "Guest WiFi")
    client.clients.append(guest_phone)
    await coord.async_refresh()
    assert guest_bs.is_on is True
    attrs = guest_bs.extra_state_attributes
    assert attrs["guest_count"] == 1
    assert attrs["guest_clients"] == ["Visitor-Phone"]
    assert attrs["guest_details"][0]["randomized_mac"] is True
    assert attrs["excluded_macs_count"] == 0

    # Guest drops from live table -> consider_home hysteresis keeps is_on True
    client.clients = [c for c in client.clients if c.mac != guest_phone.mac]
    await coord.async_refresh()
    assert guest_bs.is_on is True

    # Expire last_seen -> transitions cleanly to False
    coord.last_seen[guest_phone.mac] = dt_util.utcnow() - timedelta(seconds=600)
    assert guest_bs.is_on is False

    # Reconnect guest and test exclude_guest_presence_mac service
    client.clients.append(guest_phone)
    await coord.async_refresh()
    assert guest_bs.is_on is True

    await async_register_services(hass)

    with pytest.raises(ServiceValidationError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXCLUDE_GUEST_PRESENCE_MAC,
            {"config_entry_id": entry.entry_id, "mac": "not-valid"},
        )
    assert exc_info.value.translation_key == "invalid_mac_address"

    await hass.services.async_call(
        DOMAIN,
        SERVICE_EXCLUDE_GUEST_PRESENCE_MAC,
        {"config_entry_id": entry.entry_id, "mac": "02-00-00-AA-BB-CC"},
    )
    assert entry.options[CONF_GUEST_PRESENCE_EXCLUDED_MACS] == "02:00:00:aa:bb:cc"
    assert guest_bs.is_on is False
    attrs_excl = guest_bs.extra_state_attributes
    assert attrs_excl["guest_count"] == 0
    assert attrs_excl["excluded_macs_count"] == 1
    assert attrs_excl["excluded_guest_details"][0]["mac"] == "02:00:00:aa:bb:cc"

    # Remove exclusion -> guest presence turns back on
    await hass.services.async_call(
        DOMAIN,
        SERVICE_EXCLUDE_GUEST_PRESENCE_MAC,
        {"config_entry_id": entry.entry_id, "mac": "02:00:00:aa:bb:cc", "remove": True},
    )
    assert entry.options[CONF_GUEST_PRESENCE_EXCLUDED_MACS] == ""
    assert guest_bs.is_on is True


async def test_options_flow_persists_guest_presence_excluded_macs() -> None:
    """OptionsFlow saves guest_presence_excluded_macs cleanly."""
    hass = HomeAssistant()
    entry = _make_entry(hass)
    entry.runtime_data = types.SimpleNamespace(
        coordinator=types.SimpleNamespace(
            data=ClusterSnapshot(summary=ClusterSummary(name="TestSite")),
            discovered_ssids=set(),
        )
    )
    flow = ArubaOptionsFlow()
    flow.hass = hass
    flow._test_config_entry = entry
    result = await flow.async_step_init()
    assert result["type"] == "form"

    saved = await flow.async_step_init(
        {CONF_GUEST_PRESENCE_EXCLUDED_MACS: "02:00:00:11:22:33"}
    )
    assert saved["type"] == "create_entry"
    assert saved["data"][CONF_GUEST_PRESENCE_EXCLUDED_MACS] == "02:00:00:11:22:33"
