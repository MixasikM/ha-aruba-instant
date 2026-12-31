# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Tests for clean-room per-client traffic parser, adapters, and SSID aggregation."""
from __future__ import annotations

from datetime import datetime, timezone
import types
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.aruba_instant.adapters.multi_ap_client import (
    AutoTransportClient,
    MultiApClusterClient,
)
from custom_components.aruba_instant.adapters.rest_client import ArubaRestClient
from custom_components.aruba_instant.adapters.ssh_client import ArubaSshClient
from custom_components.aruba_instant.const import (
    CONF_SITE_NAME,
    CONF_TOPOLOGY_MODE,
    TOPOLOGY_CLUSTER,
)
from custom_components.aruba_instant.coordinator import ArubaDataUpdateCoordinator
from custom_components.aruba_instant.engine.client_traffic import (
    CLIENT_TABLE_COMMAND,
    aggregate_ssid_traffic_kbps,
    compute_client_traffic,
    parse_client_table,
)
from custom_components.aruba_instant.engine.models import (
    AccessPoint,
    ClusterSnapshot,
    ClusterSummary,
    WirelessClient,
    WirelessNetwork,
)
from custom_components.aruba_instant.ports.cluster_client import (
    ArubaAuthError,
    ArubaConnectionError,
    ArubaRestApiDisabledError,
)
from custom_components.aruba_instant.sensor import (
    ArubaSsidClientsSensor,
    async_setup_entry as async_setup_sensor,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

CLI_TABLE_T1 = """Client Table
------------
MAC                ESSID     BSSID              HT_State  Tx_Pkts  Tx_Retries  Tx_Rate  Rx_Rate  Client health (C/R)  Tx_Bytes  Rx_Bytes
---                -----     -----              --------  -------  ----------  -------  -------  -------------------  --------  --------
aa:bb:cc:11:22:33  CorpWiFi  aa:bb:cc:00:00:01  VHT       100      10          72       65       95/88                10000     20000
aa:bb:cc:44:55:66  Guest WiFi  aa:bb:cc:00:00:02  HE      500      50          400      350      100/90               50000     60000
"""

CLI_TABLE_T2 = """Client Table
------------
MAC                ESSID     BSSID              HT_State  Tx_Pkts  Tx_Retries  Tx_Rate  Rx_Rate  Client health (C/R)  Tx_Bytes  Rx_Bytes
---                -----     -----              --------  -------  ----------  -------  -------  -------------------  --------  --------
aa:bb:cc:11:22:33  CorpWiFi  aa:bb:cc:00:00:01  VHT       200      15          144      130      95/88                110000    70000
aa:bb:cc:44:55:66  Guest WiFi  aa:bb:cc:00:00:02  HE      100      5           400      350      100/90               10000     10000
"""


def _sample_client(mac: str, name: str, essid: str) -> WirelessClient:
    return WirelessClient(
        mac=mac,
        ip_address="192.0.2.50",
        name=name,
        os="iOS",
        essid=essid,
        access_point="AP-Lobby",
        channel="36",
        phy_type="ax",
        role="authenticated",
        ipv6_address=None,
        signal=38,
        speed_mbps=400,
        band="5 GHz",
    )


def test_parse_client_table_and_compute_deltas() -> None:
    """Parse real Aruba client-table output and compute positive/reset byte deltas."""
    assert parse_client_table("") == []
    assert parse_client_table("unrelated text") == []

    t1 = parse_client_table(CLI_TABLE_T1)
    assert len(t1) == 2
    assert t1[0].mac == "aa:bb:cc:11:22:33"
    assert t1[0].tx_bytes == 10000
    assert t1[0].rx_bytes == 20000
    assert t1[0].tx_rate_mbps == 72
    assert t1[0].rx_rate_mbps == 65
    assert t1[1].mac == "aa:bb:cc:44:55:66"
    assert t1[1].essid == "Guest WiFi"

    # First poll establishes baseline counters with None kbps
    snap1, counters1 = compute_client_traffic(
        {"AP-Lobby": t1},
        None,
        now_monotonic=100.0,
        collected_at=datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc),
    )
    assert snap1.clients_by_mac["aa:bb:cc:11:22:33"].tx_kbps is None
    assert snap1.clients_by_mac["aa:bb:cc:11:22:33"].rx_kbps is None

    # Second poll 100s later: +100000 TX bytes -> 8.0 kbps, +50000 RX bytes -> 4.0 kbps
    # Second client counters dropped (reset) -> yields None instead of negative kbps
    t2 = parse_client_table(CLI_TABLE_T2)
    snap2, _counters2 = compute_client_traffic(
        {"AP-Lobby": t2},
        counters1,
        now_monotonic=200.0,
        failed_aps=["AP-Office"],
    )
    c1 = snap2.clients_by_mac["aa:bb:cc:11:22:33"]
    c2 = snap2.clients_by_mac["aa:bb:cc:44:55:66"]
    assert c1.tx_kbps == 8.0
    assert c1.rx_kbps == 4.0
    assert c1.tx_rate_mbps == 144
    assert c1.rx_rate_mbps == 130
    assert c2.tx_kbps is None
    assert c2.rx_kbps is None
    assert snap2.failed_aps == ("AP-Office",)

    # Non-positive dt returns None rates
    snap_same_t, _ = compute_client_traffic(
        {"AP-Lobby": t2}, counters1, now_monotonic=100.0
    )
    assert snap_same_t.clients_by_mac["aa:bb:cc:11:22:33"].tx_kbps is None

    # SSID aggregation sums matching connected clients
    clients = [
        _sample_client("aa:bb:cc:11:22:33", "Alice-Phone", "CorpWiFi"),
        _sample_client("aa:bb:cc:44:55:66", "Guest-Phone", "Guest WiFi"),
    ]
    assert aggregate_ssid_traffic_kbps(snap2, clients, "CorpWiFi") == (4.0, 8.0)
    assert aggregate_ssid_traffic_kbps(snap2, clients, "Guest WiFi") == (0.0, 0.0)


async def test_adapters_fetch_client_traffic_and_auth_propagation() -> None:
    """REST, SSH, Auto, and Multi-AP adapters fetch only client-table and propagate auth errors."""
    rest = ArubaRestClient(
        session=types.SimpleNamespace(),  # type: ignore[arg-type]
        host="192.0.2.10",
        username="admin",
        password="secret",
    )
    rest._sid = "sid-1"
    rest._show_cmd = AsyncMock(return_value=CLI_TABLE_T1)  # type: ignore[method-assign]
    per_ap, failed = await rest.async_fetch_client_traffic({"AP-Lobby": "192.0.2.11"})
    assert failed == []
    assert len(per_ap["AP-Lobby"]) == 2
    rest._show_cmd.assert_awaited_once_with(
        CLIENT_TABLE_COMMAND, iap_ip_override="192.0.2.11"
    )

    ssh = ArubaSshClient(host="192.0.2.11", username="admin", password="secret")
    ssh._local_ap_ip = "192.0.2.11"
    ssh._run_pty_commands = AsyncMock(return_value={CLIENT_TABLE_COMMAND: CLI_TABLE_T1})  # type: ignore[method-assign]
    ssh_res, ssh_failed = await ssh.async_fetch_client_traffic({"AP-Lobby": "192.0.2.11"})
    assert ssh_failed == []
    assert len(ssh_res["AP-Lobby"]) == 2
    ssh._run_pty_commands.assert_awaited_once_with([CLIENT_TABLE_COMMAND])

    # AutoTransport falls back to SSH on REST disabled, but never swallows ArubaAuthError
    rest.async_fetch_client_traffic = AsyncMock(side_effect=ArubaRestApiDisabledError("disabled"))  # type: ignore[method-assign]
    auto = AutoTransportClient(rest_client=rest, ssh_client=ssh)
    auto_res, auto_failed = await auto.async_fetch_client_traffic({"AP-Lobby": "192.0.2.11"})
    assert auto_failed == []
    assert len(auto_res["AP-Lobby"]) == 2

    rest.async_fetch_client_traffic = AsyncMock(side_effect=ArubaAuthError("bad creds"))  # type: ignore[method-assign]
    with pytest.raises(ArubaAuthError):
        await auto.async_fetch_client_traffic({"AP-Lobby": "192.0.2.11"})

    # Multi-AP routes per-node batches and merges partial failures
    node1 = types.SimpleNamespace(
        async_fetch_client_traffic=AsyncMock(return_value=({"AP-Lobby": parse_client_table(CLI_TABLE_T1)}, [])),
        async_close=AsyncMock(),
    )
    node2 = types.SimpleNamespace(
        async_fetch_client_traffic=AsyncMock(side_effect=ArubaConnectionError("timeout")),
        async_close=AsyncMock(),
    )
    multi = MultiApClusterClient(
        session=types.SimpleNamespace(),  # type: ignore[arg-type]
        nodes=[
            {"host": "192.0.2.11", "username": "admin", "password": "pw"},
            {"host": "192.0.2.12", "username": "admin", "password": "pw"},
        ],
        site_name="TestSite",
        node_clients=[node1, node2],  # type: ignore[list-item]
    )
    m_res, m_failed = await multi.async_fetch_client_traffic(
        {"AP-Lobby": "192.0.2.11", "AP-Office": "192.0.2.12"}
    )
    assert "AP-Lobby" in m_res
    assert m_failed == ["AP-Office"]


async def test_coordinator_and_ssid_sensor_expose_traffic_attrs() -> None:
    """Coordinator refreshes client traffic and SSID sensor exposes unrecorded traffic attributes."""
    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="entry_traffic_1",
        title="Aruba TestSite",
        data={CONF_SITE_NAME: "TestSite", CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER},
        options={},
    )
    hass.config_entries._entries.append(entry)

    class _TrafficClient:
        def __init__(self) -> None:
            self.table = CLI_TABLE_T1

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
                clients=[_sample_client("aa:bb:cc:11:22:33", "Alice-Phone", "CorpWiFi")],
            )

        async def async_fetch_client_traffic(
            self, ap_targets: dict[str, str]
        ) -> tuple[dict[str, list[Any]], list[str]]:
            return ({name: parse_client_table(self.table) for name in ap_targets}, [])

        async def async_close(self) -> None:
            return None

    client = _TrafficClient()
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

    sensors: list[Any] = []
    await async_setup_sensor(hass, entry, lambda ents, **_kw: sensors.extend(ents))  # type: ignore[arg-type]
    ssid_ent = next(e for e in sensors if isinstance(e, ArubaSsidClientsSensor))
    assert {"rx_kbps", "tx_kbps", "total_mbps"} <= ssid_ent._unrecorded_attributes
    assert ssid_ent.extra_state_attributes["rx_kbps"] == 0.0
    assert ssid_ent.extra_state_attributes["tx_kbps"] == 0.0

    # Force next traffic fetch with T2 table after 100s baseline offset
    client.table = CLI_TABLE_T2
    mac = "aa:bb:cc:11:22:33"
    t_prev, tx_prev, rx_prev = coord._client_traffic_counters[mac]
    coord._client_traffic_counters[mac] = (t_prev - 100.0, tx_prev, rx_prev)
    coord._last_client_traffic_fetch = None
    await coord.async_refresh()

    attrs = ssid_ent.extra_state_attributes
    assert attrs["rx_kbps"] > 0.0
    assert attrs["tx_kbps"] > 0.0
    assert attrs["total_mbps"] == round((attrs["rx_kbps"] + attrs["tx_kbps"]) / 1000.0, 2)
