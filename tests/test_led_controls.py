# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Tests for cluster status LEDs light entity."""
from __future__ import annotations

import types
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.aruba_instant.adapters.multi_ap_client import (
    AutoTransportClient,
    MultiApClusterClient,
    build_node_client,
)
from custom_components.aruba_instant.adapters.rest_client import ArubaRestClient
from custom_components.aruba_instant.adapters.ssh_client import ArubaSshClient
from custom_components.aruba_instant.const import (
    CONF_ENABLE_WRITE_CONTROLS,
    CONF_SITE_NAME,
    CONF_TOPOLOGY_MODE,
    DOMAIN,
    TOPOLOGY_CLUSTER,
)
from custom_components.aruba_instant.coordinator import ArubaDataUpdateCoordinator
from custom_components.aruba_instant.engine.models import (
    AccessPoint,
    ClusterSnapshot,
    ClusterSummary,
    merge_snapshots,
)
from custom_components.aruba_instant.engine.parsers import parse_led_quiet_mode
from custom_components.aruba_instant.light import (
    ArubaClusterStatusLedsLight,
    async_setup_entry as async_setup_light,
)
from custom_components.aruba_instant.ports.cluster_client import ArubaConnectionError
from custom_components.aruba_instant.switch import (
    ArubaApLedBlinkSwitch,
    async_setup_entry as async_setup_switch,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util


def test_parse_led_quiet_mode_and_merge_snapshots() -> None:
    """Verify parse_led_quiet_mode and merge_snapshots aggregation."""
    assert parse_led_quiet_mode("") is None
    assert parse_led_quiet_mode("% Parse error") is None
    assert parse_led_quiet_mode("hostname AP-Lobby\n  led-off\n") is False
    assert parse_led_quiet_mode("hostname AP-Lobby\nled-off\n") is True
    assert parse_led_quiet_mode("hostname AP-Lobby\nled-operating-mode quiet\n") is True

    s_on = ClusterSnapshot(summary=ClusterSummary(name="Site"), led_quiet_mode=False)
    s_quiet = ClusterSnapshot(summary=ClusterSummary(name="Site"), led_quiet_mode=True)
    merged = merge_snapshots(
        [({"host": "192.0.2.1"}, s_on), ({"host": "192.0.2.2"}, s_quiet)],
        site_name="Site",
        fetched_at=dt_util.utcnow(),
    )
    assert merged.led_quiet_mode is True


async def test_ssh_rest_auto_and_multi_ap_led_quiet_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify LED quiet mode commands across SSH, REST, Auto, and Multi-AP adapters."""
    ssh = ArubaSshClient("192.0.2.10", "admin", "secret")
    ran: list[list[str]] = []

    async def _fake_priv(cmds: list[str], **_kwargs: Any) -> list[str]:
        ran.append(list(cmds))
        return [""]

    monkeypatch.setattr(ssh, "_run_privileged_commands", _fake_priv)
    await ssh.async_set_led_quiet_mode(True)
    await ssh.async_set_led_quiet_mode(False)
    assert ran[0] == ["configure terminal", "led-off", "end", "commit apply", "write memory"]
    assert ran[1] == ["configure terminal", "no led-off", "end", "commit apply", "write memory"]
    assert ssh.get_led_quiet_mode() is False

    # REST delegates to SSH
    rest = ArubaRestClient(object(), "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    delegate = ArubaSshClient("192.0.2.10", "admin", "secret")
    delegate.async_set_led_quiet_mode = AsyncMock()  # type: ignore[method-assign]
    monkeypatch.setattr(rest, "_build_cli_ssh_delegate", lambda: delegate)
    await rest.async_set_led_quiet_mode(True)
    delegate.async_set_led_quiet_mode.assert_awaited_once_with(True)
    assert rest.get_led_quiet_mode() is True

    # AutoTransport syncs both clients
    auto = AutoTransportClient(rest, ssh)
    await auto.async_set_led_quiet_mode(False)
    assert auto.get_led_quiet_mode() is False

    # Multi-AP gathers across all nodes
    n1 = ArubaSshClient("192.0.2.11", "admin", "secret")
    n2 = ArubaSshClient("192.0.2.12", "admin", "secret")
    n1.async_set_led_quiet_mode = AsyncMock()  # type: ignore[method-assign]
    n2.async_set_led_quiet_mode = AsyncMock()  # type: ignore[method-assign]
    n1._last_led_quiet_mode = False
    n2._last_led_quiet_mode = True
    multi = MultiApClusterClient(
        object(),  # type: ignore[arg-type]
        [{"host": "192.0.2.11"}, {"host": "192.0.2.12"}],
        "Site",
        node_clients=[n1, n2],
    )
    assert multi.get_led_quiet_mode() is True
    await multi.async_set_led_quiet_mode(False)
    n1.async_set_led_quiet_mode.assert_awaited_once_with(False)
    n2.async_set_led_quiet_mode.assert_awaited_once_with(False)


async def test_cluster_status_leds_light_setup_toggle_and_legacy_cleanup() -> None:
    """Verify light entity setup, toggle, optimistic state, legacy switch cleanup, and registry sync."""
    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="led_entry",
        title="TestSite",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "TestSite"},
        options={CONF_ENABLE_WRITE_CONTROLS: True},
    )
    ent_reg = er.async_get(hass)
    ent_reg.entities.items["switch.aruba_testsite_led_quiet_mode"] = er.RegistryEntry(
        entity_id="switch.aruba_testsite_led_quiet_mode",
        domain=Platform.SWITCH,
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_led_quiet_mode",
        config_entry_id=entry.entry_id,
    )

    class _FakeClient:
        def __init__(self) -> None:
            self.calls: list[bool] = []

        async def async_fetch_snapshot(self) -> ClusterSnapshot:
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
                led_quiet_mode=False,
            )

        async def async_set_led_quiet_mode(self, enabled: bool) -> None:
            self.calls.append(enabled)

        def get_led_quiet_mode(self) -> bool | None:
            return False

        async def async_close(self) -> None:
            return None

    client = _FakeClient()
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
    await async_setup_light(hass, entry, lambda ents, **_kw: added.extend(ents))  # type: ignore[arg-type]
    assert "switch.aruba_testsite_led_quiet_mode" not in ent_reg.entities.items
    assert len(added) == 1
    light = added[0]
    assert isinstance(light, ArubaClusterStatusLedsLight)
    assert light.entity_id == "light.aruba_testsite_status_leds"
    assert light.is_on is True

    await light.async_turn_off()
    assert client.calls == [True]
    assert light.is_on is False

    await light.async_turn_on()
    assert client.calls == [True, False]
    assert light.is_on is True

    # Disabling write controls blocks calls and disables registry entity
    ent_reg.entities.items[light.entity_id] = er.RegistryEntry(
        entity_id=light.entity_id,
        domain=Platform.LIGHT,
        platform=DOMAIN,
        unique_id=light.unique_id,
        config_entry_id=entry.entry_id,
    )
    entry.options[CONF_ENABLE_WRITE_CONTROLS] = False
    coord.sync_registry_filters()
    assert ent_reg.entities.items[light.entity_id].disabled_by == er.RegistryEntryDisabler.INTEGRATION

    with pytest.raises(HomeAssistantError):
        await light.async_turn_off()


async def test_ssh_rest_auto_and_multi_ap_led_blink(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify per-AP LED blink commands, IP validation, and transport delegation."""
    ssh = ArubaSshClient("192.0.2.10", "admin", "secret")
    calls: list[tuple[list[str], str | None]] = []

    async def _fake_priv(cmds: list[str], *, target_host: str | None = None) -> list[str]:
        calls.append((list(cmds), target_host))
        return [""]

    monkeypatch.setattr(ssh, "_run_privileged_commands", _fake_priv)
    await ssh.async_set_ap_led_blink("192.0.2.12", True)
    await ssh.async_set_ap_led_blink("192.0.2.12", False)
    assert calls == [
        (["ap-leds blink"], "192.0.2.12"),
        (["ap-leds normal"], "192.0.2.12"),
    ]

    with pytest.raises(ArubaConnectionError):
        await ssh.async_set_ap_led_blink("192.0.2.12; reload", True)

    rest = ArubaRestClient(object(), "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    delegate = ArubaSshClient("192.0.2.10", "admin", "secret")
    delegate.async_set_ap_led_blink = AsyncMock()  # type: ignore[method-assign]
    monkeypatch.setattr(rest, "_build_cli_ssh_delegate", lambda: delegate)
    await rest.async_set_ap_led_blink("192.0.2.12", True)
    delegate.async_set_ap_led_blink.assert_awaited_once_with("192.0.2.12", True)

    auto = AutoTransportClient(rest, ssh)
    await auto.async_set_ap_led_blink("192.0.2.12", False)
    assert calls[-1] == (["ap-leds normal"], "192.0.2.12")

    n1 = ArubaSshClient("192.0.2.11", "admin", "secret")
    n2 = ArubaSshClient("192.0.2.12", "admin", "secret")
    n2.async_set_ap_led_blink = AsyncMock()  # type: ignore[method-assign]
    multi = MultiApClusterClient(
        object(),  # type: ignore[arg-type]
        [{"host": "192.0.2.11"}, {"host": "192.0.2.12"}],
        "Site",
        node_clients=[n1, n2],
    )
    await multi.async_set_ap_led_blink("192.0.2.12", True)
    n2.async_set_ap_led_blink.assert_awaited_once_with("192.0.2.12", True)


async def test_ap_led_blink_switch_setup_toggle_and_offline_reset() -> None:
    """Verify ArubaApLedBlinkSwitch availability, toggle, offline reset, and registry sync."""
    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="blink_entry",
        title="TestSite",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "TestSite"},
        options={CONF_ENABLE_WRITE_CONTROLS: True},
    )

    class _FakeBlinkClient:
        def __init__(self) -> None:
            self.online = True
            self.calls: list[tuple[str, bool]] = []

        async def async_fetch_snapshot(self) -> ClusterSnapshot:
            return ClusterSnapshot(
                summary=ClusterSummary(name="TestSite", vc_ip="192.0.2.10"),
                access_points=[
                    AccessPoint(
                        name="AP-Lobby",
                        ip_address="192.0.2.11",
                        mac="aa:bb:cc:00:00:01",
                        serial="CNTEST0001",
                        model="325",
                        online=self.online,
                    )
                ],
            )

        async def async_set_ap_led_blink(self, ap_ip: str, blinking: bool) -> None:
            self.calls.append((ap_ip, blinking))

        async def async_close(self) -> None:
            return None

    client = _FakeBlinkClient()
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
    await async_setup_switch(hass, entry, lambda ents, **_kw: added.extend(ents))  # type: ignore[arg-type]
    blink_sw = next(e for e in added if isinstance(e, ArubaApLedBlinkSwitch))
    assert blink_sw.entity_id == "switch.aruba_ap_lobby_led_blink"
    assert blink_sw.available is True
    assert blink_sw.is_on is False

    await blink_sw.async_turn_on()
    assert client.calls == [("192.0.2.11", True)]
    assert blink_sw.is_on is True

    # Offline AP clears tracked blink state and makes switch unavailable
    client.online = False
    await coord.async_refresh()
    assert blink_sw.is_on is False
    assert blink_sw.available is False

    # Disabling write controls disables switch in entity registry and blocks writes
    ent_reg = er.async_get(hass)
    ent_reg.entities.items[blink_sw.entity_id] = er.RegistryEntry(
        entity_id=blink_sw.entity_id,
        domain=Platform.SWITCH,
        platform=DOMAIN,
        unique_id=blink_sw.unique_id,
        config_entry_id=entry.entry_id,
    )
    entry.options[CONF_ENABLE_WRITE_CONTROLS] = False
    coord.sync_registry_filters()
    assert ent_reg.entities.items[blink_sw.entity_id].disabled_by == er.RegistryEntryDisabler.INTEGRATION

    with pytest.raises(HomeAssistantError):
        await blink_sw.async_turn_on()


def test_rest_client_forwards_ssh_port_and_legacy_ssh_to_delegate() -> None:
    """REST-only nodes forward configured ssh_port and legacy_ssh to the CLI SSH delegate."""
    session = types.SimpleNamespace()
    client = build_node_client(
        session,  # type: ignore[arg-type]
        {
            "host": "192.0.2.10",
            "username": "admin",
            "password": "secret",
            "transport": "rest",
            "ssh_port": 2222,
            "legacy_ssh": True,
        },
    )
    assert isinstance(client, ArubaRestClient)
    delegate = client._build_cli_ssh_delegate()
    assert isinstance(delegate, ArubaSshClient)
    assert delegate.port == 2222
    assert delegate.legacy_ssh is True
