# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Tests for optional automatic stale-client cleanup (`auto_purge_stale_days`)."""
from __future__ import annotations

from datetime import timedelta
import types

from custom_components.aruba_instant.config_flow import ArubaOptionsFlow
from custom_components.aruba_instant.const import (
    CONF_AUTO_PURGE_STALE_DAYS,
    CONF_SITE_NAME,
    CONF_TOPOLOGY_MODE,
    DEFAULT_AUTO_PURGE_STALE_DAYS,
    DOMAIN,
    TOPOLOGY_CLUSTER,
)
from custom_components.aruba_instant.coordinator import ArubaDataUpdateCoordinator
from custom_components.aruba_instant.engine.models import (
    AccessPoint,
    ClusterSnapshot,
    ClusterSummary,
    WirelessClient,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util


class _StaticClient:
    def __init__(self, snapshot: ClusterSnapshot) -> None:
        self._snapshot = snapshot

    async def async_fetch_snapshot(self) -> ClusterSnapshot:
        return self._snapshot

    async def async_close(self) -> None:
        return None


def _base_snapshot() -> ClusterSnapshot:
    return ClusterSnapshot(
        summary=ClusterSummary(name="TestSite", vc_ip="192.0.2.10"),
        access_points=[
            AccessPoint(
                name="AP-Lobby",
                ip_address="192.0.2.11",
                mac="aa:bb:cc:00:00:01",
                serial="CNTEST0001",
                model="325",
                online=True,
            )
        ],
        clients=[
            WirelessClient(
                name="Active-Phone",
                ip_address="192.0.2.50",
                mac="aa:bb:cc:11:22:01",
                os="iOS",
                essid="CorpWiFi",
                access_point="AP-Lobby",
                channel="36",
                band="5GHz",
                phy_type="802.11ax",
                signal=40,
                speed_mbps=400,
                role="authenticated",
                ipv6_address="",
            )
        ],
    )


async def test_auto_purge_disabled_by_default_and_throttled_when_enabled() -> None:
    """Verify auto_purge_stale_days=0 is a no-op and enabled cleanup protects person.* trackers."""
    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="autopurge_entry",
        title="TestSite",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "TestSite"},
        options={},
    )
    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=_StaticClient(_base_snapshot()),  # type: ignore[arg-type]
        site_name="TestSite",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    entry.runtime_data = types.SimpleNamespace(coordinator=coord)

    assert coord.auto_purge_stale_days == DEFAULT_AUTO_PURGE_STALE_DAYS == 0

    stale_mac = "aa:bb:cc:99:88:01"
    person_mac = "aa:bb:cc:99:88:02"
    old_seen = dt_util.utcnow() - timedelta(days=45)
    coord.last_seen[stale_mac] = old_seen
    coord.last_seen[person_mac] = old_seen
    coord.last_known_essid[stale_mac] = "CorpWiFi"
    coord.last_known_essid[person_mac] = "CorpWiFi"

    dev_reg = dr.async_get(hass)
    stale_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, stale_mac)},
        name="Stale-Guest",
    )
    person_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, person_mac)},
        name="Alex-Old-Phone",
    )

    ent_reg = er.async_get(hass)
    ent_reg.entities.items["device_tracker.aruba_stale_guest"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_stale_guest",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{stale_mac}",
        config_entry_id=entry.entry_id,
        device_id=stale_dev.id,
    )
    ent_reg.entities.items["sensor.aruba_stale_guest_access_point"] = er.RegistryEntry(
        entity_id="sensor.aruba_stale_guest_access_point",
        domain="sensor",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{stale_mac}_access_point",
        config_entry_id=entry.entry_id,
        device_id=stale_dev.id,
    )
    ent_reg.entities.items["sensor.aruba_stale_guest_ssid"] = er.RegistryEntry(
        entity_id="sensor.aruba_stale_guest_ssid",
        domain="sensor",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{stale_mac}_ssid",
        config_entry_id=entry.entry_id,
        device_id=stale_dev.id,
    )
    ent_reg.entities.items["device_tracker.aruba_alex_old_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_alex_old_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{person_mac}",
        config_entry_id=entry.entry_id,
        device_id=person_dev.id,
    )
    hass.states.async_set(
        "person.alex",
        "home",
        {"device_trackers": ["device_tracker.aruba_alex_old_phone"]},
    )

    # With default 0, refresh does not purge stale entities
    await coord.async_config_entry_first_refresh()
    assert "device_tracker.aruba_stale_guest" in ent_reg.entities.items
    assert "device_tracker.aruba_alex_old_phone" in ent_reg.entities.items

    # Enable auto-purge (30 days) -> removes stale non-person tracker + roaming sensors, keeps person-bound
    entry.options[CONF_AUTO_PURGE_STALE_DAYS] = 30
    assert coord.auto_purge_stale_days == 30
    await coord.async_refresh()

    assert "device_tracker.aruba_stale_guest" not in ent_reg.entities.items
    assert "sensor.aruba_stale_guest_access_point" not in ent_reg.entities.items
    assert "sensor.aruba_stale_guest_ssid" not in ent_reg.entities.items
    assert stale_mac not in coord.last_seen
    assert "device_tracker.aruba_alex_old_phone" in ent_reg.entities.items

    # 6-hour throttle prevents immediate re-run on newly added stale entry
    stale_mac2 = "aa:bb:cc:99:88:03"
    coord.last_seen[stale_mac2] = old_seen
    ent_reg.entities.items["device_tracker.aruba_second_guest"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_second_guest",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_{stale_mac2}",
        config_entry_id=entry.entry_id,
    )
    await coord.async_refresh()
    assert "device_tracker.aruba_second_guest" in ent_reg.entities.items

    # Once 6 hours have elapsed, next refresh purges it
    coord._last_auto_purge = dt_util.utcnow() - timedelta(hours=7)
    await coord.async_refresh()
    assert "device_tracker.aruba_second_guest" not in ent_reg.entities.items


async def test_options_flow_persists_auto_purge_stale_days() -> None:
    """Verify OptionsFlowWithReload persists auto_purge_stale_days."""
    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="opts_autopurge",
        title="TestSite",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "TestSite"},
        options={},
    )
    flow = ArubaOptionsFlow()
    flow.hass = hass
    flow._test_config_entry = entry

    res = await flow.async_step_init({CONF_AUTO_PURGE_STALE_DAYS: 45})
    assert res["type"] == "create_entry"
    assert res["data"][CONF_AUTO_PURGE_STALE_DAYS] == 45
