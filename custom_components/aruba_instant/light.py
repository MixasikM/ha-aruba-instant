# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Light platform for Aruba cluster status LEDs (normal vs quiet mode)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    DOMAIN as LIGHT_DOMAIN,
    ColorMode,
    LightEntity,
)
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import ArubaDataUpdateCoordinator, ArubaInstantConfigEntry
from .entity import (
    ArubaCoordinatorEntity,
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
    """Set up cluster status LEDs light entity when write controls are enabled."""
    runtime_data = entry.runtime_data
    coordinator = runtime_data.coordinator

    # Clean up legacy switch.aruba_<site>_led_quiet_mode migrated to light.aruba_<site>_status_leds
    ent_reg = er.async_get(hass)
    legacy_eid = ent_reg.async_get_entity_id(
        Platform.SWITCH, DOMAIN, f"{entry.entry_id}_led_quiet_mode"
    )
    if legacy_eid is not None:
        ent_reg.async_remove(legacy_eid)

    if not coordinator.enable_write_controls:
        return

    hub_info = build_hub_device_info(entry.entry_id, runtime_data.site_name)
    added: set[str] = set()

    @callback
    def _async_discover_lights() -> None:
        if coordinator.data is None or not coordinator.enable_write_controls:
            return
        if "status_leds" in added:
            return
        added.add("status_leds")
        light = ArubaClusterStatusLedsLight(
            coordinator, runtime_data.site_name, hub_info
        )
        light.async_on_remove(lambda: added.discard("status_leds"))
        async_add_entities(
            [light],
            config_subentry_id=resolve_active_subentry_id(
                entry, getattr(runtime_data, "infrastructure_subentry_id", None)
            ),
        )

    entry.async_on_unload(coordinator.async_add_listener(_async_discover_lights))
    _async_discover_lights()


class ArubaClusterStatusLedsLight(ArubaCoordinatorEntity, LightEntity):
    """On/Off light entity controlling cluster-wide AP status LEDs (`no led-off` / `led-off`)."""

    _attr_translation_key = "cluster_status_leds"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_color_modes = {ColorMode.ONOFF}
    _attr_color_mode = ColorMode.ONOFF
    _attr_icon = "mdi:led-on"

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        hub_info: DeviceInfo,
    ) -> None:
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=LIGHT_DOMAIN,
            object_id_slug=f"{site_name}_status_leds",
            unique_id=f"{entry_id}_status_leds",
            device_info=hub_info,
            fallback_slug="cluster_status_leds",
        )

    @property
    def is_on(self) -> bool | None:
        """Return True when AP status LEDs are ON (quiet mode is OFF)."""
        if self.coordinator.data is None:
            return None
        quiet = self.coordinator.data.led_quiet_mode
        if quiet is None:
            return None
        return not quiet

    async def _async_set_leds(self, leds_on: bool) -> None:
        if not self.coordinator.enable_write_controls:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_controls_disabled",
            )
        quiet_mode = not leds_on
        try:
            await self.coordinator.client.async_set_led_quiet_mode(quiet_mode)
            self.coordinator.set_led_quiet_mode_optimistic(quiet_mode)
        except ArubaClientError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="action_failed",
                translation_placeholders={"error": str(exc)},
            ) from exc

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn AP status LEDs ON (disable quiet mode)."""
        await self._async_set_leds(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn AP status LEDs OFF (enable quiet mode)."""
        await self._async_set_leds(False)
