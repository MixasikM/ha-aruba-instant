# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Switch platform for opt-in WLAN SSID enable/disable controls."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN, SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import ArubaDataUpdateCoordinator, ArubaInstantConfigEntry
from .engine.models import AccessPoint, WirelessNetwork
from .entity import (
    ArubaCoordinatorEntity,
    build_ap_device_info,
    build_hub_device_info,
    resolve_active_subentry_id,
)
from .ports.cluster_client import ArubaClientError

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up opt-in per-SSID toggle switches when write controls are enabled."""
    runtime_data = entry.runtime_data
    coordinator = runtime_data.coordinator
    if not coordinator.enable_write_controls:
        return

    hub_info = build_hub_device_info(entry.entry_id, runtime_data.site_name)
    added_profiles: set[str] = set()
    added_ap_blink: set[str] = set()

    @callback
    def _async_discover_switches() -> None:
        if coordinator.data is None or not coordinator.enable_write_controls:
            return
        new_entities: list[SwitchEntity] = []
        for net in coordinator.data.networks:
            profile = (net.profile_name or net.essid or "").strip()
            if not profile or profile in added_profiles:
                continue
            added_profiles.add(profile)
            ent = ArubaSsidEnabledSwitch(
                coordinator,
                runtime_data.site_name,
                net,
                hub_info,
            )
            ent.async_on_remove(lambda p=profile: added_profiles.discard(p))
            new_entities.append(ent)
        for ap in coordinator.data.access_points:
            ap_id = ap.stable_id
            if ap_id in added_ap_blink:
                continue
            added_ap_blink.add(ap_id)
            blink_sw = ArubaApLedBlinkSwitch(coordinator, ap)
            blink_sw.async_on_remove(lambda aid=ap_id: added_ap_blink.discard(aid))
            new_entities.append(blink_sw)
        if new_entities:
            async_add_entities(
                new_entities,
                config_subentry_id=resolve_active_subentry_id(
                    entry, getattr(runtime_data, "infrastructure_subentry_id", None)
                ),
            )

    entry.async_on_unload(coordinator.async_add_listener(_async_discover_switches))
    _async_discover_switches()


class ArubaSsidEnabledSwitch(ArubaCoordinatorEntity, SwitchEntity):
    """Opt-in switch toggling broadcast status of a configured Aruba WLAN SSID profile."""

    _attr_translation_key = "ssid_enabled"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        network: WirelessNetwork,
        hub_info: dr.DeviceInfo,
    ) -> None:
        self._profile_name = (network.profile_name or network.essid).strip()
        display_ssid = (network.essid or self._profile_name).strip()
        self._attr_translation_placeholders = {"ssid": display_ssid}
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SWITCH_DOMAIN,
            object_id_slug=f"{site_name}_ssid_{display_ssid}_enabled",
            unique_id=f"{entry_id}_ssid_{self._profile_name}_enabled",
            device_info=hub_info,
            fallback_slug=f"{site_name}_ssid_{self._profile_name}_enabled",
        )

    def _current_network(self) -> WirelessNetwork | None:
        if self.coordinator.data is None:
            return None
        for net in self.coordinator.data.networks:
            if (net.profile_name or net.essid).strip() == self._profile_name:
                return net
        return None

    @property
    def is_on(self) -> bool | None:
        """Return True if the SSID profile is currently enabled."""
        net = self._current_network()
        if net is None:
            return None
        return net.active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose Aruba profile name alongside active status."""
        net = self._current_network()
        if net is None:
            return {}
        return {
            "profile_name": net.profile_name,
            "essid": net.essid or None,
            "network_type": net.network_type or None,
        }

    async def _async_set_state(self, enabled: bool) -> None:
        if not self.coordinator.enable_write_controls:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_controls_disabled",
            )
        try:
            await self.coordinator.client.async_set_ssid_enabled(self._profile_name, enabled)
            await self.coordinator.async_request_refresh()
        except ArubaClientError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="action_failed",
                translation_placeholders={"error": str(exc)},
            ) from exc

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the WLAN SSID profile."""
        await self._async_set_state(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the WLAN SSID profile."""
        await self._async_set_state(False)


class ArubaApLedBlinkSwitch(ArubaCoordinatorEntity, SwitchEntity):
    """Opt-in switch toggling physical identify/blink LED mode on a single AP."""

    _attr_translation_key = "ap_led_blink"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:flashlight"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
    ) -> None:
        self._ap_id = ap.stable_id
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=SWITCH_DOMAIN,
            object_id_slug=f"{ap.name}_led_blink",
            unique_id=f"{entry_id}_ap_{self._ap_id}_led_blink",
            device_info=build_ap_device_info(coordinator, ap),
            fallback_slug=f"{ap.stable_id}_led_blink",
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
        """Available only when write controls are enabled and target AP is online."""
        if not super().available or not self.coordinator.enable_write_controls:
            return False
        ap = self._current_ap()
        return ap is not None and ap.online and bool(ap.ip_address)

    @property
    def is_on(self) -> bool:
        """Return True when physical LED blink mode was toggled on for this AP."""
        return self.coordinator.is_ap_led_blinking(self._ap_id)

    async def _async_set_blink(self, blinking: bool) -> None:
        if not self.coordinator.enable_write_controls:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_controls_disabled",
            )
        ap = self._current_ap()
        if ap is None or not ap.ip_address:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="action_failed",
                translation_placeholders={"error": "Target Access Point is unavailable"},
            )
        try:
            await self.coordinator.client.async_set_ap_led_blink(ap.ip_address, blinking)
            self.coordinator.set_ap_led_blinking(self._ap_id, blinking)
        except ArubaClientError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="action_failed",
                translation_placeholders={"error": str(exc)},
            ) from exc

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start physical LED blinking on this Access Point."""
        await self._async_set_blink(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Restore normal LED mode on this Access Point."""
        await self._async_set_blink(False)
