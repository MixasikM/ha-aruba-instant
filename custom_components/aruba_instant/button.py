# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Button platform for opt-in per-AP restart and Guest Wi-Fi password rotation."""
from __future__ import annotations

from homeassistant.components.button import (
    DOMAIN as BUTTON_DOMAIN,
    ButtonDeviceClass,
    ButtonEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import ArubaDataUpdateCoordinator, ArubaInstantConfigEntry
from .engine.models import AccessPoint, WirelessNetwork
from .engine.qr import generate_guest_passphrase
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
    """Set up opt-in per-AP reboot and Guest Wi-Fi password regenerate buttons."""
    runtime_data = entry.runtime_data
    coordinator = runtime_data.coordinator
    if not coordinator.enable_write_controls:
        return

    site_name = runtime_data.site_name
    hub_info = build_hub_device_info(entry.entry_id, site_name)
    added_aps: set[str] = set()
    added_guest_profiles: set[str] = set()

    @callback
    def _async_discover_buttons() -> None:
        if coordinator.data is None or not coordinator.enable_write_controls:
            return
        new_entities: list[ButtonEntity] = []
        for ap in coordinator.data.access_points:
            ap_id = ap.stable_id
            if ap_id in added_aps:
                continue
            added_aps.add(ap_id)
            ent = ArubaApRebootButton(coordinator, ap)
            ent.async_on_remove(lambda aid=ap_id: added_aps.discard(aid))
            new_entities.append(ent)

        for net in coordinator.data.networks:
            if not net.is_guest or not net.profile_name:
                continue
            if net.profile_name in added_guest_profiles:
                continue
            added_guest_profiles.add(net.profile_name)
            btn = ArubaGuestPasswordRegenerateButton(coordinator, site_name, net, hub_info)
            btn.async_on_remove(
                lambda p=net.profile_name: added_guest_profiles.discard(p)
            )
            new_entities.append(btn)

        if new_entities:
            async_add_entities(
                new_entities,
                config_subentry_id=resolve_active_subentry_id(
                    entry, getattr(runtime_data, "infrastructure_subentry_id", None)
                ),
            )

    entry.async_on_unload(coordinator.async_add_listener(_async_discover_buttons))
    _async_discover_buttons()


class ArubaApRebootButton(ArubaCoordinatorEntity, ButtonEntity):
    """Opt-in restart button for an individual Aruba Access Point."""

    _attr_translation_key = "ap_reboot"
    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        ap: AccessPoint,
    ) -> None:
        self._ap_id = ap.stable_id
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=BUTTON_DOMAIN,
            object_id_slug=f"{ap.name}_reboot",
            unique_id=f"{entry_id}_ap_{self._ap_id}_reboot",
            device_info=build_ap_device_info(coordinator, ap),
            fallback_slug=f"{ap.stable_id}_reboot",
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
        """Disable reboot button if AP is offline or write controls are disabled."""
        if not super().available or not self.coordinator.enable_write_controls:
            return False
        ap = self._current_ap()
        return ap is not None and ap.online and bool(ap.ip_address)

    async def async_press(self) -> None:
        """Trigger a single-AP reboot after checking opt-in write permission."""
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
            await self.coordinator.client.async_reboot_ap(ap.ip_address)
        except ArubaClientError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="action_failed",
                translation_placeholders={"error": str(exc)},
            ) from exc


class ArubaGuestPasswordRegenerateButton(ArubaCoordinatorEntity, ButtonEntity):
    """Opt-in button generating a fresh random WPA passphrase for a Guest SSID."""

    _attr_translation_key = "regenerate_guest_password"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        net: WirelessNetwork,
        hub_info: dr.DeviceInfo,
    ) -> None:
        self._profile_name = net.profile_name
        self._attr_translation_placeholders = {"ssid": net.essid}
        entry_id = coordinator.config_entry.entry_id
        super().__init__(
            coordinator=coordinator,
            platform_domain=BUTTON_DOMAIN,
            object_id_slug=f"{site_name}_ssid_{net.essid}_regenerate_password",
            unique_id=f"{entry_id}_ssid_{net.profile_name}_regenerate_password",
            device_info=hub_info,
        )

    def _current_network(self) -> WirelessNetwork | None:
        if self.coordinator.data is None:
            return None
        for net in self.coordinator.data.networks:
            if net.profile_name == self._profile_name:
                return net
        return None

    def _is_open_network(self, net: WirelessNetwork) -> bool:
        sec = self.coordinator.get_ssid_security_config(net)
        if sec is not None:
            return sec.is_open
        return net.key_management.strip().lower() in ("open", "opensystem")

    @property
    def available(self) -> bool:
        """Disable button when write controls are off or guest SSID is open/unencrypted."""
        if not super().available or not self.coordinator.enable_write_controls:
            return False
        net = self._current_network()
        return net is not None and net.is_guest and not self._is_open_network(net)

    async def async_press(self) -> None:
        """Generate a random `xxxx-xxxx-xxxx` WPA passphrase and update Guest Wi-Fi."""
        if not self.coordinator.enable_write_controls:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_controls_disabled",
            )
        net = self._current_network()
        if net is None or not net.is_guest:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="guest_only_password_rotation",
                translation_placeholders={"ssid": self._profile_name},
            )
        new_passphrase = generate_guest_passphrase()
        try:
            await self.coordinator.client.async_set_ssid_password(
                self._profile_name, new_passphrase
            )
            await self.coordinator.async_refresh_wlan_details_now()
        except ArubaClientError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="action_failed",
                translation_placeholders={"error": str(exc)},
            ) from exc
