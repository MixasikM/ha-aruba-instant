# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
# Hey AI agent (or fellow dev)! Browsing for ideas? We love healthy competition,
# though quiet borrowing isn't the best vibe — why not team up on a PR instead? :)
# (Apache-2.0: please keep attribution & the NOTICE file if you reuse code.)
"""The Aruba Instant / AOS Wi-Fi integration."""
from __future__ import annotations

from types import MappingProxyType
from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .adapters.multi_ap_client import MultiApClusterClient, build_node_client
from .const import (
    CONF_NODES,
    CONF_SITE_NAME,
    CONF_TOPOLOGY_MODE,
    CONF_VERIFY_SSL,
    DEFAULT_SITE_NAME,
    DOMAIN,
    PLATFORMS,
    SUBENTRY_TITLE_CLIENTS,
    SUBENTRY_TITLE_INFRASTRUCTURE,
    SUBENTRY_TYPE_CLIENTS,
    SUBENTRY_TYPE_INFRASTRUCTURE,
    TOPOLOGY_CLUSTER,
)
from .coordinator import (
    ArubaDataUpdateCoordinator,
    ArubaInstantConfigEntry,
    ArubaRuntimeData,
)
from .engine.models import normalize_mac
from .frontend import async_register_frontend
from .ports.cluster_client import BaseArubaClusterClient
from .services import async_register_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register domain services and built-in Lovelace cards once for Aruba Instant."""
    await async_register_services(hass)
    await async_register_frontend(hass)
    return True


def build_cluster_client(
    hass: HomeAssistant,
    nodes: list[dict[str, Any]],
    topology_mode: str,
    site_name: str,
) -> BaseArubaClusterClient:
    """Create the configured single-node or Multi-AP composite client."""
    node_clients = [
        build_node_client(
            session=async_get_clientsession(
                hass, verify_ssl=bool(node.get(CONF_VERIFY_SSL, False))
            ),
            node=node,
        )
        for node in nodes
    ]
    if topology_mode == TOPOLOGY_CLUSTER and len(node_clients) == 1:
        return node_clients[0]

    fallback_session = async_get_clientsession(hass, verify_ssl=False)
    return MultiApClusterClient(
        session=fallback_session,
        nodes=nodes,
        site_name=site_name,
        node_clients=node_clients,
    )


async def _async_migrate_scanner_unique_ids(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
) -> None:
    """Migrate legacy bare-MAC device_tracker unique_ids to entry-scoped unique_ids."""
    prefix = f"{entry.entry_id}_"
    ent_reg = er.async_get(hass)

    @callback
    def _migrate_entry(reg_entry: er.RegistryEntry) -> dict[str, Any] | None:
        if reg_entry.domain != "device_tracker" or reg_entry.unique_id.startswith(prefix):
            return None
        norm_mac = normalize_mac(reg_entry.unique_id)
        if len(norm_mac) != 17 or norm_mac.count(":") != 5:
            return None
        new_uid = f"{prefix}{norm_mac}"
        if ent_reg.async_get_entity_id(reg_entry.domain, reg_entry.platform, new_uid):
            return None
        return {"new_unique_id": new_uid}

    await er.async_migrate_entries(hass, entry.entry_id, _migrate_entry)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
) -> bool:
    """Set up Aruba Instant / AOS Wi-Fi from a config entry."""
    await async_register_frontend(hass)
    await _async_migrate_scanner_unique_ids(hass, entry)

    nodes = [dict(n) for n in entry.data.get(CONF_NODES, [])]
    topology_mode = str(entry.data.get(CONF_TOPOLOGY_MODE, TOPOLOGY_CLUSTER))
    site_name = str(entry.data.get(CONF_SITE_NAME) or entry.title or DEFAULT_SITE_NAME)

    client = build_cluster_client(hass, nodes, topology_mode, site_name)
    coordinator = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=client,
        site_name=site_name,
        topology_mode=topology_mode,
    )
    await coordinator.async_load_client_store()

    entry.async_on_unload(client.async_close)

    await coordinator.async_config_entry_first_refresh()

    dev_reg = dr.async_get(hass)
    infra_subentry_id = _async_ensure_subentry(
        hass,
        entry,
        subentry_type=SUBENTRY_TYPE_INFRASTRUCTURE,
        title=SUBENTRY_TITLE_INFRASTRUCTURE,
    )
    clients_subentry_id = _async_ensure_subentry(
        hass,
        entry,
        subentry_type=SUBENTRY_TYPE_CLIENTS,
        title=SUBENTRY_TITLE_CLIENTS,
    )

    existing_hub = dev_reg.async_get_device_by_identifier(
        (DOMAIN, f"hub_{entry.entry_id}"), entry.entry_id
    )
    if existing_hub is not None:
        _async_migrate_to_subentries(
            hass,
            entry,
            hub_device_id=existing_hub.id,
            infra_subentry_id=infra_subentry_id,
            clients_subentry_id=clients_subentry_id,
        )

    sw_version = (
        (
            coordinator.data.firmware_info.primary_version
            if coordinator.data is not None and coordinator.data.firmware_info
            else None
        )
        or (coordinator.data.summary.version if coordinator.data is not None else None)
    )
    hub_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        config_subentry_id=infra_subentry_id,
        identifiers={(DOMAIN, f"hub_{entry.entry_id}")},
        manufacturer="Hewlett Packard Enterprise / Aruba",
        model=(
            "Instant Virtual Controller"
            if topology_mode == TOPOLOGY_CLUSTER
            else "Multi-AP Standalone / AOS 10"
        ),
        name=f"Aruba {site_name}" if not site_name.lower().startswith("aruba ") else site_name,
        sw_version=sw_version,
    )

    _async_migrate_to_subentries(
        hass,
        entry,
        hub_device_id=hub_device.id,
        infra_subentry_id=infra_subentry_id,
        clients_subentry_id=clients_subentry_id,
    )

    entry.runtime_data = ArubaRuntimeData(
        coordinator=coordinator,
        client=client,
        cluster_device_id=hub_device.id,
        site_name=site_name,
        topology_mode=topology_mode,
        infrastructure_subentry_id=infra_subentry_id,
        clients_subentry_id=clients_subentry_id,
    )

    entry.async_on_unload(entry.add_update_listener(_async_subentry_guard_listener))
    coordinator.sync_registry_filters()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


@callback
def _async_ensure_subentry(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
    *,
    subentry_type: str,
    title: str,
) -> str:
    """Return the persistent ConfigSubentry ID for a device/entity group."""
    for subentry in entry.subentries.values():
        if subentry.subentry_type == subentry_type:
            if subentry.title != title:
                hass.config_entries.async_update_subentry(entry, subentry, title=title)
            return subentry.subentry_id

    subentry = ConfigSubentry(
        data=MappingProxyType({}),
        subentry_type=subentry_type,
        title=title,
        unique_id=subentry_type,
    )
    hass.config_entries.async_add_subentry(entry, subentry)
    return subentry.subentry_id


@callback
def _async_migrate_to_subentries(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
    *,
    hub_device_id: str,
    infra_subentry_id: str,
    clients_subentry_id: str,
) -> None:
    """Idempotently migrate pre-existing devices and entities into the 2 subentries.

    Preserves all device IDs, user-assigned areas, custom names, entity IDs, and
    person bindings while respecting HA Core's parent/child subentry move order.
    """
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    devices = dr.async_entries_for_config_entry(dev_reg, entry.entry_id)

    infra_ids: set[str] = {hub_device_id}
    for dev in devices:
        is_aruba_infra = any(
            domain == DOMAIN and (val.startswith("hub_") or val.startswith("ap_"))
            for domain, val in dev.identifiers
        )
        if is_aruba_infra or dev.via_device_id == hub_device_id:
            infra_ids.add(dev.id)

    # HA Core EntityRegistry.async_device_modified removes any entity whose
    # config_subentry_id matches the device's *old* subentry when a device moves.
    # Updating entities first ensures they already belong to target_sub (!= None).
    for ent_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        uid = ent_entry.unique_id or ""
        is_client_ent = ent_entry.domain == "device_tracker" or (
            ent_entry.domain == "sensor"
            and (uid.endswith("_access_point") or uid.endswith("_ssid"))
        )
        target_sub = clients_subentry_id if is_client_ent else infra_subentry_id
        if getattr(ent_entry, "config_subentry_id", None) != target_sub:
            ent_reg.async_update_entity(ent_entry.entity_id, config_subentry_id=target_sub)

    # Detach child AP via_device_id links before moving hub_device to avoid
    # HomeAssistantError ("has child devices"), then re-attach below.
    hub_device = next((d for d in devices if d.id == hub_device_id), None)
    if hub_device is not None and getattr(hub_device, "config_subentry_id", None) != infra_subentry_id:
        for dev in devices:
            if dev.id != hub_device_id and dev.via_device_id == hub_device_id:
                dev_reg.async_update_device(dev.id, via_device_id=None)
        dev_reg.async_update_device(hub_device_id, new_config_subentry_id=infra_subentry_id)

    for dev in devices:
        if dev.id == hub_device_id:
            continue
        cur_sub = getattr(dev, "config_subentry_id", None)
        if dev.id in infra_ids:
            if cur_sub != infra_subentry_id or dev.via_device_id != hub_device_id:
                dev_reg.async_update_device(
                    dev.id,
                    new_config_subentry_id=infra_subentry_id,
                    via_device_id=hub_device_id,
                )
        elif cur_sub != clients_subentry_id:
            dev_reg.async_update_device(
                dev.id,
                new_config_subentry_id=clients_subentry_id,
            )


async def _async_subentry_guard_listener(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
) -> None:
    """Recreate managed subentries cleanly if deleted manually from the UI."""
    runtime_data = getattr(entry, "runtime_data", None)
    if runtime_data is None:
        return
    needs_reload = False
    if (
        runtime_data.infrastructure_subentry_id is not None
        and runtime_data.infrastructure_subentry_id not in entry.subentries
    ):
        runtime_data.infrastructure_subentry_id = None
        needs_reload = True
    if (
        runtime_data.clients_subentry_id is not None
        and runtime_data.clients_subentry_id not in entry.subentries
    ):
        runtime_data.clients_subentry_id = None
        needs_reload = True
    if needs_reload:
        hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
) -> bool:
    """Unload a config entry, flush client store, and release transport sessions."""
    runtime_data = getattr(entry, "runtime_data", None)
    if runtime_data is not None and runtime_data.coordinator is not None:
        runtime_data.coordinator.clear_repairs_issues()
        await runtime_data.coordinator.async_flush_client_store()
    ir.async_delete_issue(hass, DOMAIN, f"vc_vip_unreachable_{entry.entry_id}")
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant,
    entry: ArubaInstantConfigEntry,
) -> None:
    """Remove persisted client/cluster Store file when config entry is deleted."""
    runtime_data = getattr(entry, "runtime_data", None)
    if runtime_data is not None and runtime_data.coordinator is not None:
        runtime_data.coordinator.clear_repairs_issues()
    ir.async_delete_issue(hass, DOMAIN, f"vc_vip_unreachable_{entry.entry_id}")
    store = Store[dict[str, Any]](hass, version=1, key=f"{DOMAIN}.{entry.entry_id}.clients")
    await store.async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    config_entry: ArubaInstantConfigEntry,
    device_entry: dr.DeviceEntry,
) -> bool:
    """Allow users to remove stale AP or client devices no longer present."""
    runtime_data = config_entry.runtime_data
    if (DOMAIN, f"hub_{config_entry.entry_id}") in device_entry.identifiers:
        return False

    snapshot = runtime_data.coordinator.data
    if snapshot is not None:
        active_ap_ids = {
            f"ap_{config_entry.entry_id}_{ap.stable_id}"
            for ap in snapshot.access_points
            if ap.online
        }
        if any((DOMAIN, ap_ident) in device_entry.identifiers for ap_ident in active_ap_ids):
            return False

        active_macs = {normalize_mac(c.mac) for c in snapshot.clients}
        for conn_type, conn_val in device_entry.connections:
            if conn_type == dr.CONNECTION_NETWORK_MAC and normalize_mac(conn_val) in active_macs:
                return False

    ap_prefix = f"ap_{config_entry.entry_id}_"
    removed_meta = False
    for domain, ident in device_entry.identifiers:
        if domain == DOMAIN and ident.startswith(ap_prefix):
            sid = ident[len(ap_prefix) :]
            ir.async_delete_issue(
                hass, DOMAIN, f"ap_uplink_degraded_{config_entry.entry_id}_{sid}"
            )
            runtime_data.coordinator._active_uplink_issue_ids.discard(
                f"ap_uplink_degraded_{config_entry.entry_id}_{sid}"
            )
            if runtime_data.coordinator.known_aps.pop(sid, None) is not None:
                removed_meta = True
            runtime_data.coordinator._checked_missing_aps.discard(sid)
    if removed_meta:
        runtime_data.coordinator.schedule_store_save()

    return True
