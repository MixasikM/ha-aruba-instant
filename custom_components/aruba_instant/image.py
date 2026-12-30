# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Image platform rendering Wi-Fi QR codes for Guest and opted-in Aruba SSIDs."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from homeassistant.components.image import DOMAIN as IMAGE_DOMAIN, ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import ArubaDataUpdateCoordinator, ArubaInstantConfigEntry
from .engine.models import SsidSecurityConfig, WirelessNetwork
from .engine.qr import render_wifi_qr_png
from .entity import (
    ArubaCoordinatorEntity,
    build_hub_device_info,
    resolve_active_subentry_id,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Wi-Fi QR code image entities for Guest and opted-in SSIDs."""
    runtime_data = entry.runtime_data
    coordinator = runtime_data.coordinator
    site_name = runtime_data.site_name
    hub_info = build_hub_device_info(entry.entry_id, site_name)

    added_profiles: set[str] = set()

    @callback
    def _async_discover_qr_images() -> None:
        snapshot = coordinator.data
        if snapshot is None:
            return
        new_entities: list[ArubaGuestWifiQrImage] = []
        for net in snapshot.networks:
            if not net.profile_name or net.profile_name in added_profiles:
                continue
            added_profiles.add(net.profile_name)
            ent = ArubaGuestWifiQrImage(coordinator, site_name, net, hub_info)
            ent.async_on_remove(lambda p=net.profile_name: added_profiles.discard(p))
            new_entities.append(ent)
        if new_entities:
            async_add_entities(
                new_entities,
                config_subentry_id=resolve_active_subentry_id(
                    entry, getattr(runtime_data, "infrastructure_subentry_id", None)
                ),
            )

    entry.async_on_unload(coordinator.async_add_listener(_async_discover_qr_images))
    _async_discover_qr_images()


class ArubaGuestWifiQrImage(ArubaCoordinatorEntity, ImageEntity):
    """Dynamic Wi-Fi QR code PNG image entity for a Guest (or opted-in) WLAN SSID."""

    _attr_translation_key = "guest_wifi_qr"
    _attr_content_type = "image/png"
    _unrecorded_attributes = frozenset({"password"})

    def __init__(
        self,
        coordinator: ArubaDataUpdateCoordinator,
        site_name: str,
        net: WirelessNetwork,
        hub_info: dr.DeviceInfo,
    ) -> None:
        self._profile_name = net.profile_name
        self._fallback_essid = net.essid
        self._attr_translation_placeholders = {"ssid": net.essid}
        self._attr_entity_registry_enabled_default = (
            coordinator.is_qr_enabled_for_network(net)
        )
        entry_id = coordinator.config_entry.entry_id
        ArubaCoordinatorEntity.__init__(
            self,
            coordinator=coordinator,
            platform_domain=IMAGE_DOMAIN,
            object_id_slug=f"{site_name}_ssid_{net.essid}_qr_code",
            unique_id=f"{entry_id}_ssid_{net.profile_name}_qr",
            device_info=hub_info,
        )
        ImageEntity.__init__(self, coordinator.hass)
        self._last_qr_signature: tuple[str, str, str | None, bool, bool] | None = None
        self._cached_png: bytes | None = None
        self._ensure_signature_synced()

    def _current_network(self) -> WirelessNetwork | None:
        if self.coordinator.data is None:
            return None
        for net in self.coordinator.data.networks:
            if net.profile_name == self._profile_name:
                return net
        return None

    def _current_security(self, net: WirelessNetwork) -> SsidSecurityConfig | None:
        return self.coordinator.get_ssid_security_config(net)

    def _resolve_qr_params(
        self,
    ) -> tuple[str, str, str | None, bool, bool] | None:
        """Return `(essid, auth_type, passphrase, hidden, show_password)` when renderable."""
        net = self._current_network()
        if net is None or not net.active:
            return None
        sec = self._current_security(net)
        show_pw = self.coordinator.show_guest_password
        if sec is not None:
            if not sec.is_open and not sec.passphrase:
                return None
            return (
                sec.essid or net.essid or self._fallback_essid,
                sec.qr_auth_type,
                None if sec.is_open else sec.passphrase,
                sec.hidden,
                show_pw,
            )

        if net.key_management.strip().lower() in ("open", "opensystem"):
            return (
                net.essid or self._fallback_essid,
                "nopass",
                None,
                False,
                show_pw,
            )
        return None

    @callback
    def _ensure_signature_synced(self) -> tuple[str, str, str | None, bool, bool] | None:
        """Invalidate cached PNG and bump `image_last_updated` whenever QR inputs change."""
        params = self._resolve_qr_params()
        if params != self._last_qr_signature:
            self._last_qr_signature = params
            self._cached_png = None
            if params is not None:
                self._attr_image_last_updated = dt_util.utcnow()
        return params

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh QR signature and rotate token on password change before writing HA state."""
        prev_sig = self._last_qr_signature
        new_sig = self._ensure_signature_synced()
        if prev_sig is not None and new_sig != prev_sig:
            self.async_update_token()
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """Report unavailable when SSID broadcast is disabled or PSK is unreadable."""
        if not super().available:
            return False
        return self._resolve_qr_params() is not None

    @property
    def image_last_updated(self) -> datetime | None:
        """Return timestamp of the latest QR code payload update."""
        self._ensure_signature_synced()
        return self._attr_image_last_updated

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose safe WLAN metadata and opt-in unrecorded cleartext guest password."""
        net = self._current_network()
        if net is None:
            return {}
        params = self._resolve_qr_params()
        auth_type = params[1] if params is not None else (net.key_management or "WPA")
        hidden = params[3] if params is not None else False
        attrs: dict[str, Any] = {
            "essid": net.essid,
            "profile_name": net.profile_name,
            "network_type": net.network_type,
            "auth_type": auth_type,
            "hidden": hidden,
            "vlan": net.vlan or None,
        }
        if (
            params is not None
            and self.coordinator.show_guest_password
            and net.active
            and params[2]
        ):
            attrs["password"] = params[2]
        return attrs

    def image(self) -> bytes | None:
        """Synchronously render the current Wi-Fi QR PNG."""
        if not self.available:
            return None
        params = self._ensure_signature_synced()
        if params is None:
            return None
        if self._cached_png is None:
            essid, auth_type, passphrase, hidden, show_pw = params
            self._cached_png = render_wifi_qr_png(
                essid,
                auth_type=auth_type,
                passphrase=passphrase,
                hidden=hidden,
                show_password=show_pw,
            )
        return self._cached_png

    async def async_image(self) -> bytes | None:
        """Render the Wi-Fi QR PNG off the event loop via `asyncio.to_thread`."""
        if not self.available:
            return None
        params = self._ensure_signature_synced()
        if params is None:
            return None
        if self._cached_png is None:
            essid, auth_type, passphrase, hidden, show_pw = params
            png_bytes = await asyncio.to_thread(
                render_wifi_qr_png,
                essid,
                auth_type=auth_type,
                passphrase=passphrase,
                hidden=hidden,
                show_password=show_pw,
            )
            if self._last_qr_signature == params:
                self._cached_png = png_bytes
            return png_bytes
        return self._cached_png
