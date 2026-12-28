# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Tests for HA Event Bus monitoring events (roaming, new client, conductor failover)."""
from __future__ import annotations

from custom_components.aruba_instant.const import (
    CONF_EXCLUDE_MACS,
    CONF_SITE_NAME,
    CONF_TOPOLOGY_MODE,
    DOMAIN,
    EVENT_CLIENT_ROAMED,
    EVENT_CONDUCTOR_CHANGED,
    EVENT_NEW_CLIENT,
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
from homeassistant.helpers import entity_registry as er


class _SeqClient:
    def __init__(self, snapshots: list[ClusterSnapshot]) -> None:
        self._snapshots = list(snapshots)

    async def async_fetch_snapshot(self) -> ClusterSnapshot:
        return self._snapshots.pop(0)

    async def async_close(self) -> None:
        return None


def _snap(
    *,
    conductor: str = "AP-Lobby",
    clients: list[WirelessClient] | None = None,
) -> ClusterSnapshot:
    return ClusterSnapshot(
        summary=ClusterSummary(name="TestSite", vc_ip="192.0.2.10"),
        master_ap_name=conductor,
        access_points=[
            AccessPoint(
                name="AP-Lobby",
                ip_address="192.0.2.11",
                mac="aa:bb:cc:00:00:01",
                serial="CNTEST0001",
                model="325",
                online=True,
            ),
            AccessPoint(
                name="AP-Office",
                ip_address="192.0.2.12",
                mac="aa:bb:cc:00:00:02",
                serial="CNTEST0002",
                model="325",
                online=True,
            ),
        ],
        clients=clients or [],
    )


def _client(mac: str, name: str, ap: str, signal: int = 35) -> WirelessClient:
    return WirelessClient(
        name=name,
        ip_address="192.0.2.50",
        mac=mac,
        os="iOS",
        essid="CorpWiFi",
        access_point=ap,
        channel="36",
        band="5GHz",
        phy_type="802.11ax",
        signal=signal,
        speed_mbps=400,
        role="authenticated",
        ipv6_address="",
    )


async def test_monitoring_events_roaming_new_client_and_conductor_failover() -> None:
    """Verify first-poll suppression, roaming, new-client filtering, and conductor failover."""
    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="events_entry",
        title="TestSite",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "TestSite"},
        options={CONF_EXCLUDE_MACS: "aa:bb:cc:11:22:99"},
    )
    er.async_get(hass).entities.items["device_tracker.aruba_alex_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_alex_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="events_entry_aa:bb:cc:11:22:01",
        config_entry_id=entry.entry_id,
    )

    s1 = _snap(
        conductor="AP-Lobby",
        clients=[_client("aa:bb:cc:11:22:01", "Alex-Phone", "AP-Lobby", 38)],
    )
    s2 = _snap(
        conductor="AP-Office",
        clients=[
            _client("aa:bb:cc:11:22:01", "Alex-Phone", "AP-Office", 44),
            _client("aa:bb:cc:11:22:02", "Guest-Laptop", "AP-Lobby", 31),
            _client("aa:bb:cc:11:22:99", "Ignored-Device", "AP-Lobby", 29),
        ],
    )
    s3 = _snap(
        conductor="AP-Office",
        clients=[
            _client("aa:bb:cc:11:22:01", "Alex-Phone", "AP-Office", 45),
            _client("aa:bb:cc:11:22:02", "Guest-Laptop", "AP-Lobby", 32),
        ],
    )

    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=_SeqClient([s1, s2, s3]),  # type: ignore[arg-type]
        site_name="TestSite",
        topology_mode=TOPOLOGY_CLUSTER,
    )

    # First poll never fires events
    await coord.async_config_entry_first_refresh()
    assert hass.bus.events == []

    # Second poll fires conductor_changed, new_client (non-ignored only), and client_roamed
    await coord.async_refresh()
    by_type = {ev_type: data for ev_type, data in hass.bus.events}

    assert EVENT_CONDUCTOR_CHANGED in by_type
    assert by_type[EVENT_CONDUCTOR_CHANGED] == {
        "site_name": "TestSite",
        "from_ap": "AP-Lobby",
        "to_ap": "AP-Office",
    }

    new_events = [d for t, d in hass.bus.events if t == EVENT_NEW_CLIENT]
    assert len(new_events) == 1
    assert new_events[0]["mac"] == "aa:bb:cc:11:22:02"
    assert new_events[0]["name"] == "Guest-Laptop"
    assert set(new_events[0]) == {
        "mac",
        "name",
        "site_name",
        "access_point",
        "essid",
        "ip_address",
        "os",
        "band",
    }

    roam_events = [d for t, d in hass.bus.events if t == EVENT_CLIENT_ROAMED]
    assert len(roam_events) == 1
    assert roam_events[0]["entity_id"] == "device_tracker.aruba_alex_phone"
    assert roam_events[0]["from_ap"] == "AP-Lobby"
    assert roam_events[0]["to_ap"] == "AP-Office"

    # Third poll with no changes fires nothing new
    hass.bus.events.clear()
    await coord.async_refresh()
    assert hass.bus.events == []
