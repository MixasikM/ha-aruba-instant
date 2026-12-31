# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Pytest configuration, async test hook, and Home Assistant / asyncssh test stubs."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import importlib.util
import inspect
import logging
import re
import sys
import types
from typing import Any
import uuid

import pytest
import voluptuous as vol

# Install lightweight HA & asyncssh stubs only when full packages are unavailable
_HAS_HA = importlib.util.find_spec("homeassistant") is not None
_HAS_ASYNCSSH = importlib.util.find_spec("asyncssh") is not None


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
    """Run async test functions with asyncio.run when pytest-asyncio plugin is inactive."""
    if pyfuncitem.config.pluginmanager.hasplugin("asyncio"):
        return None
    test_fn = pyfuncitem.obj
    if inspect.iscoroutinefunction(test_fn):
        kwargs = {
            arg: pyfuncitem.funcargs[arg]
            for arg in pyfuncitem._fixtureinfo.argnames
        }
        asyncio.run(test_fn(**kwargs))
        return True
    return None


def _install_asyncssh_stub() -> None:
    if _HAS_ASYNCSSH or "asyncssh" in sys.modules:
        return

    mod = types.ModuleType("asyncssh")

    class Error(Exception):
        pass

    class PermissionDenied(Error):
        pass

    class KeyExchangeFailed(Error):
        pass

    async def connect(**kwargs: Any) -> Any:
        raise NotImplementedError("Monkeypatch asyncssh.connect in unit tests")

    mod.Error = Error  # type: ignore[attr-defined]
    mod.PermissionDenied = PermissionDenied  # type: ignore[attr-defined]
    mod.KeyExchangeFailed = KeyExchangeFailed  # type: ignore[attr-defined]
    mod.connect = connect  # type: ignore[attr-defined]
    sys.modules["asyncssh"] = mod


def _install_ha_stubs() -> None:
    if _HAS_HA or "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    ha.__path__ = []  # type: ignore[attr-defined]

    # homeassistant.const
    const_mod = types.ModuleType("homeassistant.const")

    class Platform(str, Enum):
        DEVICE_TRACKER = "device_tracker"
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"
        UPDATE = "update"
        BUTTON = "button"
        SWITCH = "switch"
        LIGHT = "light"
        IMAGE = "image"

    class EntityCategory(str, Enum):
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class UnitOfDataRate(str, Enum):
        BITS_PER_SECOND = "bit/s"
        KILOBITS_PER_SECOND = "kbit/s"
        MEGABITS_PER_SECOND = "Mbit/s"
        GIGABITS_PER_SECOND = "Gbit/s"

    class UnitOfInformation(str, Enum):
        BYTES = "B"
        KILOBYTES = "kB"
        MEGABYTES = "MB"
        GIGABYTES = "GB"

    const_mod.Platform = Platform  # type: ignore[attr-defined]
    const_mod.EntityCategory = EntityCategory  # type: ignore[attr-defined]
    const_mod.UnitOfDataRate = UnitOfDataRate  # type: ignore[attr-defined]
    const_mod.UnitOfInformation = UnitOfInformation  # type: ignore[attr-defined]
    const_mod.PERCENTAGE = "%"  # type: ignore[attr-defined]
    const_mod.SIGNAL_STRENGTH_DECIBELS = "dB"  # type: ignore[attr-defined]
    const_mod.SIGNAL_STRENGTH_DECIBELS_MILLIWATT = "dBm"  # type: ignore[attr-defined]
    const_mod.CONF_HOST = "host"  # type: ignore[attr-defined]
    const_mod.CONF_USERNAME = "username"  # type: ignore[attr-defined]
    const_mod.CONF_PASSWORD = "password"  # type: ignore[attr-defined]

    # homeassistant.core
    core_mod = types.ModuleType("homeassistant.core")

    class SupportsResponse(str, Enum):
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    @dataclass
    class ServiceCall:
        domain: str
        service: str
        data: dict[str, Any] = field(default_factory=dict)

    class _FakeServices:
        def __init__(self) -> None:
            self._handlers: dict[tuple[str, str], tuple[Callable[..., Any], Any, SupportsResponse]] = {}

        def has_service(self, domain: str, service: str) -> bool:
            return (domain, service) in self._handlers

        def async_register(
            self,
            domain: str,
            service: str,
            handler: Callable[..., Any],
            schema: Any = None,
            supports_response: SupportsResponse = SupportsResponse.NONE,
        ) -> None:
            self._handlers[(domain, service)] = (handler, schema, supports_response)

        async def async_call(
            self,
            domain: str,
            service: str,
            service_data: dict[str, Any] | None = None,
            blocking: bool = True,
            return_response: bool = False,
        ) -> Any:
            handler, schema, _ = self._handlers[(domain, service)]
            payload = dict(service_data or {})
            if schema is not None:
                payload = schema(payload)
            return await handler(ServiceCall(domain=domain, service=service, data=payload))

    class _FakeStates:
        def __init__(self) -> None:
            self._states: dict[str, Any] = {}

        def async_set(self, entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> None:
            self._states[entity_id] = types.SimpleNamespace(
                entity_id=entity_id,
                domain=entity_id.split(".", 1)[0],
                state=state,
                attributes=dict(attributes or {}),
            )

        def async_all(self, domain_filter: str | None = None) -> list[Any]:
            if domain_filter is None:
                return list(self._states.values())
            return [s for s in self._states.values() if s.domain == domain_filter]

    class _FakeHttp:
        def __init__(self) -> None:
            self.static_paths: list[Any] = []

        async def async_register_static_paths(self, configs: list[Any]) -> None:
            for cfg in configs:
                if any(existing.url_path == cfg.url_path for existing in self.static_paths):
                    raise RuntimeError(f"Duplicate static route: {cfg.url_path}")
                self.static_paths.append(cfg)

    class HomeAssistant:
        def __init__(self) -> None:
            self.data: dict[str, Any] = {"frontend_extra_module_url": set()}
            self._test_session: Any = None
            self.http = _FakeHttp()
            self.config = types.SimpleNamespace(components={"http", "frontend"})
            self.services = _FakeServices()
            self.states = _FakeStates()
            self.bus = types.SimpleNamespace(
                events=[],
                async_fire=lambda event_type, event_data=None: self.bus.events.append(
                    (event_type, dict(event_data or {}))
                ),
            )
            self._test_entries_reloads: list[str] = []
            self.config_entries = types.SimpleNamespace(
                _entries=[],
                scheduled_reloads=self._test_entries_reloads,
                async_entries=lambda domain=None: (
                    [e for e in self.config_entries._entries if domain is None or e.domain == domain]
                ),
                async_forward_entry_setups=self._async_noop,
                async_unload_platforms=self._async_true,
                async_update_entry=self._async_update_entry,
                async_add_subentry=self._async_add_subentry,
                async_update_subentry=self._async_update_subentry,
                async_schedule_reload=self._async_schedule_reload,
            )

        def _async_update_entry(self, entry: Any, **kwargs: Any) -> bool:
            if "data" in kwargs:
                entry.data = dict(kwargs["data"])
            if "options" in kwargs:
                entry.options = dict(kwargs["options"])
            return True

        def _async_add_subentry(self, entry: Any, subentry: Any) -> bool:
            entry.subentries[subentry.subentry_id] = subentry
            return True

        def _async_update_subentry(
            self,
            entry: Any,
            subentry: Any,
            *,
            title: str | None = None,
            data: Any = None,
        ) -> bool:
            updated = ce_mod.ConfigSubentry(
                data=subentry.data if data is None else data,
                subentry_id=subentry.subentry_id,
                subentry_type=subentry.subentry_type,
                title=subentry.title if title is None else title,
                unique_id=subentry.unique_id,
            )
            entry.subentries[subentry.subentry_id] = updated
            return True

        def _async_schedule_reload(self, entry_id: str) -> None:
            self._test_entries_reloads.append(entry_id)

        async def _async_noop(self, *args: Any, **kwargs: Any) -> None:
            return None

        async def _async_true(self, *args: Any, **kwargs: Any) -> bool:
            return True

    def callback(fn: Callable[..., Any]) -> Callable[..., Any]:
        return fn

    core_mod.HomeAssistant = HomeAssistant  # type: ignore[attr-defined]
    core_mod.callback = callback  # type: ignore[attr-defined]
    core_mod.ServiceCall = ServiceCall  # type: ignore[attr-defined]
    core_mod.ServiceResponse = dict[str, Any] | None  # type: ignore[attr-defined]
    core_mod.SupportsResponse = SupportsResponse  # type: ignore[attr-defined]

    # homeassistant.exceptions
    exc_mod = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        def __init__(
            self,
            *args: Any,
            translation_domain: str | None = None,
            translation_key: str | None = None,
            translation_placeholders: dict[str, str] | None = None,
        ) -> None:
            super().__init__(*args)
            self.translation_domain = translation_domain
            self.translation_key = translation_key
            self.translation_placeholders = translation_placeholders

    class ServiceValidationError(HomeAssistantError):
        pass

    class ConfigEntryAuthFailed(HomeAssistantError):
        pass

    exc_mod.HomeAssistantError = HomeAssistantError  # type: ignore[attr-defined]
    exc_mod.ServiceValidationError = ServiceValidationError  # type: ignore[attr-defined]
    exc_mod.ConfigEntryAuthFailed = ConfigEntryAuthFailed  # type: ignore[attr-defined]

    # homeassistant.util & dt & slugify
    util_mod = types.ModuleType("homeassistant.util")
    util_mod.__path__ = []  # type: ignore[attr-defined]
    dt_mod = types.ModuleType("homeassistant.util.dt")
    dt_mod.utcnow = lambda: datetime.now(timezone.utc)  # type: ignore[attr-defined]

    def slugify(text: str | None) -> str:
        if not text:
            return ""
        s = re.sub(r"[^a-zA-Z0-9]+", "_", str(text).lower())
        return re.sub(r"_+", "_", s).strip("_")

    util_mod.slugify = slugify  # type: ignore[attr-defined]
    util_mod.dt = dt_mod  # type: ignore[attr-defined]

    # homeassistant.data_entry_flow
    def_mod = types.ModuleType("homeassistant.data_entry_flow")

    class FlowResult(dict):
        pass

    def section(schema: vol.Schema, options: dict[str, Any] | None = None) -> Any:
        return schema

    def_mod.FlowResult = FlowResult  # type: ignore[attr-defined]
    def_mod.section = section  # type: ignore[attr-defined]

    # homeassistant.config_entries
    ce_mod = types.ModuleType("homeassistant.config_entries")
    ce_mod.SOURCE_REAUTH = "reauth"  # type: ignore[attr-defined]
    ce_mod.SOURCE_RECONFIGURE = "reconfigure"  # type: ignore[attr-defined]

    @dataclass(frozen=True, kw_only=True)
    class ConfigSubentry:
        data: Any = field(default_factory=dict)
        subentry_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
        subentry_type: str = ""
        title: str = ""
        unique_id: str | None = None

    class ConfigEntry:
        __class_getitem__ = classmethod(lambda cls, item: cls)

        def __init__(
            self,
            *,
            entry_id: str = "entry_1",
            title: str = "Aruba Test",
            data: dict[str, Any] | None = None,
            options: dict[str, Any] | None = None,
            unique_id: str | None = None,
            domain: str = "aruba_instant",
        ) -> None:
            self.entry_id = entry_id
            self.title = title
            self.data = dict(data or {})
            self.options = dict(options or {})
            self.unique_id = unique_id
            self.domain = domain
            self.subentries: dict[str, ConfigSubentry] = {}
            self.runtime_data: Any = None
            self.reauth_calls: list[dict[str, Any]] = []
            self.unload_callbacks: list[Callable[[], Any]] = []
            self.update_listeners: list[Callable[..., Any]] = []

        def async_on_unload(self, cb: Callable[[], Any]) -> None:
            self.unload_callbacks.append(cb)

        def add_update_listener(self, cb: Callable[..., Any]) -> Callable[[], None]:
            self.update_listeners.append(cb)

            def _unsub() -> None:
                if cb in self.update_listeners:
                    self.update_listeners.remove(cb)

            return _unsub

        def async_get_active_flows(
            self, hass: Any, sources: set[str] | None = None
        ) -> list[Any]:
            return []

        def async_start_reauth(
            self,
            hass: Any,
            context: dict[str, Any] | None = None,
            data: dict[str, Any] | None = None,
        ) -> None:
            self.reauth_calls.append({"context": context, "data": data})

        def as_dict(self) -> dict[str, Any]:
            return {
                "entry_id": self.entry_id,
                "title": self.title,
                "data": dict(self.data),
                "options": dict(self.options),
                "unique_id": self.unique_id,
                "domain": self.domain,
            }

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__()

        def __init__(self) -> None:
            self.hass: Any = None
            self.context: dict[str, Any] = {}
            self._unique_id: str | None = None

        async def async_set_unique_id(self, unique_id: str | None) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self) -> None:
            for existing in self._async_current_entries():
                if existing.unique_id == self._unique_id:
                    raise RuntimeError("already_configured")

        def _async_current_entries(self) -> list[Any]:
            return getattr(self, "_test_entries", [])

        def _get_reauth_entry(self) -> ConfigEntry:
            return self.context["reauth_entry"]

        def _get_reconfigure_entry(self) -> ConfigEntry:
            return self.context["reconfigure_entry"]

        def async_show_menu(self, *, step_id: str, menu_options: list[str]) -> dict[str, Any]:
            return {"type": "menu", "step_id": step_id, "menu_options": menu_options}

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
                "description_placeholders": description_placeholders or {},
            }

        def async_create_entry(
            self,
            *,
            title: str = "",
            data: dict[str, Any] | None = None,
            options: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "create_entry",
                "title": title,
                "data": dict(data or {}),
                "options": dict(options or {}),
            }

        def async_abort(self, *, reason: str) -> dict[str, Any]:
            return {"type": "abort", "reason": reason}

        def async_update_reload_and_abort(
            self,
            entry: ConfigEntry,
            *,
            data_updates: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            if data_updates:
                entry.data = {**entry.data, **data_updates}
            return {"type": "abort", "reason": "reconfigure_successful", "entry": entry}

    class OptionsFlow:
        def __init__(self) -> None:
            self._test_config_entry: ConfigEntry | None = None

        @property
        def config_entry(self) -> ConfigEntry:
            assert self._test_config_entry is not None
            return self._test_config_entry

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
            }

        def async_create_entry(self, *, data: dict[str, Any]) -> dict[str, Any]:
            return {"type": "create_entry", "data": dict(data)}

    class OptionsFlowWithReload(OptionsFlow):
        automatic_reload = True

    ce_mod.ConfigEntry = ConfigEntry  # type: ignore[attr-defined]
    ce_mod.ConfigSubentry = ConfigSubentry  # type: ignore[attr-defined]
    ce_mod.ConfigFlow = ConfigFlow  # type: ignore[attr-defined]
    ce_mod.ConfigFlowResult = dict  # type: ignore[attr-defined]
    ce_mod.OptionsFlow = OptionsFlow  # type: ignore[attr-defined]
    ce_mod.OptionsFlowWithReload = OptionsFlowWithReload  # type: ignore[attr-defined]

    # homeassistant.helpers.*
    helpers_mod = types.ModuleType("homeassistant.helpers")
    helpers_mod.__path__ = []  # type: ignore[attr-defined]

    aio_mod = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aio_mod.async_get_clientsession = lambda hass, verify_ssl=True: getattr(  # type: ignore[attr-defined]
        hass, "_test_session", None
    )

    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")
    dr_mod.CONNECTION_NETWORK_MAC = "mac"  # type: ignore[attr-defined]

    def format_mac(value: str) -> str:
        cleaned = re.sub(r"[^0-9a-fA-F]", "", value).lower()
        return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2)) if len(cleaned) == 12 else value.lower()

    @dataclass
    class DeviceInfo:
        identifiers: set[tuple[str, str]] | None = None
        connections: set[tuple[str, str]] | None = None
        via_device_id: str | None = None
        manufacturer: str | None = None
        model: str | None = None
        hw_version: str | None = None
        serial_number: str | None = None
        sw_version: str | None = None
        name: str | None = None

    @dataclass
    class DeviceEntry:
        id: str
        identifiers: set[tuple[str, str]] = field(default_factory=set)
        connections: set[tuple[str, str]] = field(default_factory=set)
        config_entries: set[str] = field(default_factory=set)
        config_subentry_id: str | None = None
        area_id: str | None = None
        name: str | None = None
        name_by_user: str | None = None
        via_device_id: str | None = None
        sw_version: str | None = None
        hw_version: str | None = None
        serial_number: str | None = None

    class FakeDeviceRegistry:
        def __init__(self, hass: Any = None) -> None:
            self.devices: dict[str, DeviceEntry] = {}
            self.hass = hass

        def async_get(self, device_id: str) -> DeviceEntry | None:
            return self.devices.get(device_id)

        def async_get_or_create(self, **kwargs: Any) -> DeviceEntry:
            idents = set(kwargs.get("identifiers") or set())
            conns = set(kwargs.get("connections") or set())
            cfg_id = kwargs.get("config_entry_id")
            for dev in self.devices.values():
                if (idents and (dev.identifiers & idents)) or (conns and (dev.connections & conns)):
                    # Mirror real HA DeviceRegistry behavior updating metadata when supplied
                    if cfg_id:
                        dev.config_entries.add(cfg_id)
                    if "config_subentry_id" in kwargs:
                        dev.config_subentry_id = kwargs["config_subentry_id"]
                    if kwargs.get("name"):
                        dev.name = kwargs["name"]
                    for field_name in ("sw_version", "hw_version", "serial_number", "via_device_id"):
                        if kwargs.get(field_name) is not None:
                            setattr(dev, field_name, kwargs[field_name])
                    return dev
            dev_id = f"dev_{len(self.devices) + 1}"
            dev = DeviceEntry(
                id=dev_id,
                identifiers=idents,
                connections=conns,
                config_entries={cfg_id} if cfg_id else set(),
                config_subentry_id=kwargs.get("config_subentry_id"),
                area_id=kwargs.get("area_id"),
                name=kwargs.get("name"),
                name_by_user=kwargs.get("name_by_user"),
                via_device_id=kwargs.get("via_device_id"),
                sw_version=kwargs.get("sw_version"),
                hw_version=kwargs.get("hw_version"),
                serial_number=kwargs.get("serial_number"),
            )
            self.devices[dev_id] = dev
            return dev

        def async_update_device(self, device_id: str, **kwargs: Any) -> DeviceEntry | None:
            dev = self.devices.get(device_id)
            if dev is None:
                return None
            if (rem := kwargs.get("remove_config_entry_id")) is not None:
                dev.config_entries.discard(rem)
                if not dev.config_entries:
                    self.devices.pop(device_id, None)
                    return None
            if "new_config_subentry_id" in kwargs:
                old_sub = dev.config_subentry_id
                new_sub = kwargs["new_config_subentry_id"]
                if new_sub != old_sub and any(
                    other.via_device_id == device_id
                    for other in self.devices.values()
                ):
                    raise HomeAssistantError(f"Can't move device {device_id}: it has child devices")
                dev.config_subentry_id = new_sub
                if (
                    new_sub != old_sub
                    and self.hass is not None
                    and (ent_reg := self.hass.data.get("_er")) is not None
                ):
                    for eid, ent in list(ent_reg.entities.items.items()):
                        if (
                            ent.device_id == device_id
                            and ent.config_entry_id in dev.config_entries
                            and ent.config_subentry_id == old_sub
                            and ent.config_subentry_id != new_sub
                        ):
                            ent_reg.entities.items.pop(eid, None)
            for field_name in ("sw_version", "hw_version", "serial_number", "name", "via_device_id", "area_id"):
                if field_name in kwargs:
                    setattr(dev, field_name, kwargs[field_name])
            return dev

        def async_get_device_by_identifier(
            self, identifier: tuple[str, str], config_entry_id: str
        ) -> DeviceEntry | None:
            for dev in self.devices.values():
                if identifier in dev.identifiers and config_entry_id in dev.config_entries:
                    return dev
            return None

        def async_get_device(self, *, identifiers: set[tuple[str, str]]) -> DeviceEntry | None:
            for dev in self.devices.values():
                if dev.identifiers & identifiers:
                    return dev
            return None

        def async_remove_device(self, device_id: str) -> None:
            self.devices.pop(device_id, None)

    dr_mod.format_mac = format_mac  # type: ignore[attr-defined]
    dr_mod.DeviceInfo = DeviceInfo  # type: ignore[attr-defined]
    dr_mod.DeviceEntry = DeviceEntry  # type: ignore[attr-defined]
    dr_mod.async_get = lambda hass: hass.data.setdefault("_dr", FakeDeviceRegistry(hass))  # type: ignore[attr-defined]
    dr_mod.async_entries_for_config_entry = (  # type: ignore[attr-defined]
        lambda dev_reg, entry_id: [
            dev for dev in dev_reg.devices.values() if entry_id in dev.config_entries
        ]
    )

    er_mod = types.ModuleType("homeassistant.helpers.entity_registry")

    class RegistryEntryDisabler(str, Enum):
        USER = "user"
        INTEGRATION = "integration"

    @dataclass
    class RegistryEntry:
        entity_id: str
        domain: str
        platform: str
        unique_id: str
        config_entry_id: str
        disabled_by: RegistryEntryDisabler | None = None
        original_name: str | None = None
        device_id: str | None = None
        config_subentry_id: str | None = None

    class FakeEntityCollection:
        def __init__(self) -> None:
            self.items: dict[str, RegistryEntry] = {}

        def get_entries_for_config_entry_id(self, entry_id: str) -> list[RegistryEntry]:
            return [e for e in self.items.values() if e.config_entry_id == entry_id]

        def get_entries_for_device_id(
            self, device_id: str, include_disabled_entities: bool = False
        ) -> list[RegistryEntry]:
            return [
                e
                for e in self.items.values()
                if e.device_id == device_id
                and (include_disabled_entities or e.disabled_by is None)
            ]

    class FakeEntityRegistry:
        def __init__(self) -> None:
            self.entities = FakeEntityCollection()

        def async_get_entity_id(
            self, domain: str, platform: str, unique_id: str
        ) -> str | None:
            for reg_entry in self.entities.items.values():
                if (
                    reg_entry.domain == domain
                    and reg_entry.platform == platform
                    and reg_entry.unique_id == unique_id
                ):
                    return reg_entry.entity_id
            return None

        def async_update_entity(self, entity_id: str, **kwargs: Any) -> RegistryEntry:
            entry = self.entities.items[entity_id]
            if "new_unique_id" in kwargs:
                new_uid = kwargs["new_unique_id"]
                conflict = self.async_get_entity_id(entry.domain, entry.platform, new_uid)
                if conflict and conflict != entity_id:
                    raise ValueError(
                        f"Unique id '{new_uid}' is already in use by '{conflict}'"
                    )
                entry.unique_id = new_uid
            if "disabled_by" in kwargs:
                entry.disabled_by = kwargs["disabled_by"]
            if "config_subentry_id" in kwargs:
                entry.config_subentry_id = kwargs["config_subentry_id"]
            return entry

        def async_remove(self, entity_id: str) -> None:
            self.entities.items.pop(entity_id, None)

    async def async_migrate_entries(
        hass: HomeAssistant,
        config_entry_id: str,
        entry_callback: Callable[[RegistryEntry], dict[str, Any] | None],
    ) -> None:
        ent_reg = er_mod.async_get(hass)
        for entry in list(ent_reg.entities.get_entries_for_config_entry_id(config_entry_id)):
            if (
                entry.entity_id in ent_reg.entities.items
                and (updates := entry_callback(entry)) is not None
            ):
                ent_reg.async_update_entity(entry.entity_id, **updates)

    def async_entries_for_device(
        registry: FakeEntityRegistry,
        device_id: str,
        include_disabled_entities: bool = False,
    ) -> list[RegistryEntry]:
        return registry.entities.get_entries_for_device_id(
            device_id, include_disabled_entities
        )

    er_mod.RegistryEntryDisabler = RegistryEntryDisabler  # type: ignore[attr-defined]
    er_mod.RegistryEntry = RegistryEntry  # type: ignore[attr-defined]
    er_mod.async_get = lambda hass: hass.data.setdefault("_er", FakeEntityRegistry())  # type: ignore[attr-defined]
    er_mod.async_migrate_entries = async_migrate_entries  # type: ignore[attr-defined]
    er_mod.async_entries_for_device = async_entries_for_device  # type: ignore[attr-defined]
    er_mod.async_entries_for_config_entry = (  # type: ignore[attr-defined]
        lambda ent_reg, entry_id: ent_reg.entities.get_entries_for_config_entry_id(entry_id)
    )

    ep_mod = types.ModuleType("homeassistant.helpers.entity_platform")
    ep_mod.AddConfigEntryEntitiesCallback = Callable[[list[Any]], None]  # type: ignore[attr-defined]

    sel_mod = types.ModuleType("homeassistant.helpers.selector")

    class _BaseSel:
        def __init__(self, config: Any = None) -> None:
            self.config = config

        def __call__(self, value: Any) -> Any:
            return value

    class _ModeEnum(str, Enum):
        BOX = "box"
        DROPDOWN = "dropdown"
        LIST = "list"
        PASSWORD = "password"

    sel_mod.BooleanSelector = _BaseSel  # type: ignore[attr-defined]
    sel_mod.NumberSelector = _BaseSel  # type: ignore[attr-defined]
    sel_mod.NumberSelectorConfig = dict  # type: ignore[attr-defined]
    sel_mod.NumberSelectorMode = _ModeEnum  # type: ignore[attr-defined]
    sel_mod.SelectSelector = _BaseSel  # type: ignore[attr-defined]
    sel_mod.SelectSelectorConfig = dict  # type: ignore[attr-defined]
    sel_mod.SelectSelectorMode = _ModeEnum  # type: ignore[attr-defined]
    sel_mod.TextSelector = _BaseSel  # type: ignore[attr-defined]
    sel_mod.TextSelectorConfig = dict  # type: ignore[attr-defined]
    sel_mod.TextSelectorType = _ModeEnum  # type: ignore[attr-defined]

    uc_mod = types.ModuleType("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        pass

    class UpdateFailedUnreachable(UpdateFailed):
        pass

    class DataUpdateCoordinator:
        __class_getitem__ = classmethod(lambda cls, item: cls)

        def __init__(
            self,
            hass: HomeAssistant,
            logger: logging.Logger,
            *,
            config_entry: Any = None,
            name: str = "",
            update_interval: timedelta | None = None,
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.config_entry = config_entry
            self.name = name
            self.update_interval = update_interval
            self.data: Any = None
            self.last_update_success = True
            self._listeners: list[Callable[[], None]] = []

        def async_add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
            self._listeners.append(cb)
            return lambda: self._listeners.remove(cb) if cb in self._listeners else None

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

        async def async_refresh(self) -> None:
            try:
                self.data = await self._async_update_data()
                self.last_update_success = True
            except UpdateFailed:
                self.last_update_success = False
            for cb in list(self._listeners):
                cb()

        async def async_request_refresh(self) -> None:
            await self.async_refresh()

        async def _async_update_data(self) -> Any:
            raise NotImplementedError

    class _BaseEntity:
        _attr_has_entity_name = False
        _attr_entity_registry_enabled_default = True
        _attr_device_info: Any = None
        _attr_unique_id: str | None = None
        _entity_component_unrecorded_attributes: frozenset[str] = frozenset()
        _unrecorded_attributes: frozenset[str] = frozenset()
        _Entity__combined_unrecorded_attributes: frozenset[str] = frozenset()
        entity_id: str | None = None

        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls._Entity__combined_unrecorded_attributes = (
                cls._entity_component_unrecorded_attributes
                | cls._unrecorded_attributes
            )

        @property
        def unique_id(self) -> str | None:
            return self._attr_unique_id

        def async_write_ha_state(self) -> None:
            return None

    class CoordinatorEntity(_BaseEntity):
        __class_getitem__ = classmethod(lambda cls, item: cls)

        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator
            self._on_remove: list[Callable[[], None]] = []

        def async_on_remove(self, func: Callable[[], None]) -> None:
            self._on_remove.append(func)

        def _handle_coordinator_update(self) -> None:
            self.async_write_ha_state()

        @property
        def available(self) -> bool:
            return bool(self.coordinator.last_update_success)

        @property
        def entity_registry_enabled_default(self) -> bool:
            return bool(self._attr_entity_registry_enabled_default)

    uc_mod.DataUpdateCoordinator = DataUpdateCoordinator  # type: ignore[attr-defined]
    uc_mod.CoordinatorEntity = CoordinatorEntity  # type: ignore[attr-defined]
    uc_mod.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    uc_mod.UpdateFailedUnreachable = UpdateFailedUnreachable  # type: ignore[attr-defined]

    # homeassistant.components.*
    comps_mod = types.ModuleType("homeassistant.components")
    comps_mod.__path__ = []  # type: ignore[attr-defined]

    dt_comp = types.ModuleType("homeassistant.components.device_tracker")

    class SourceType(str, Enum):
        ROUTER = "router"

    class ScannerEntity(_BaseEntity):
        _attr_entity_registry_enabled_default = False
        _attr_source_type = SourceType.ROUTER

        @property
        def unique_id(self) -> str | None:
            return getattr(self, "mac_address", None)

        @property
        def state(self) -> str:
            return "home" if getattr(self, "is_connected", False) else "not_home"

    dt_comp.DOMAIN = "device_tracker"  # type: ignore[attr-defined]
    dt_comp.ScannerEntity = ScannerEntity  # type: ignore[attr-defined]
    dt_comp.SourceType = SourceType  # type: ignore[attr-defined]

    sensor_comp = types.ModuleType("homeassistant.components.sensor")

    class SensorDeviceClass(str, Enum):
        DATA_RATE = "data_rate"
        DATA_SIZE = "data_size"
        SIGNAL_STRENGTH = "signal_strength"
        TIMESTAMP = "timestamp"

    class SensorStateClass(str, Enum):
        MEASUREMENT = "measurement"
        TOTAL = "total"
        TOTAL_INCREASING = "total_increasing"

    class SensorEntity(_BaseEntity):
        pass

    sensor_comp.DOMAIN = "sensor"  # type: ignore[attr-defined]
    sensor_comp.SensorDeviceClass = SensorDeviceClass  # type: ignore[attr-defined]
    sensor_comp.SensorStateClass = SensorStateClass  # type: ignore[attr-defined]
    sensor_comp.SensorEntity = SensorEntity  # type: ignore[attr-defined]

    bs_comp = types.ModuleType("homeassistant.components.binary_sensor")

    class BinarySensorDeviceClass(str, Enum):
        CONNECTIVITY = "connectivity"
        OCCUPANCY = "occupancy"

    class BinarySensorEntity(_BaseEntity):
        pass

    bs_comp.DOMAIN = "binary_sensor"  # type: ignore[attr-defined]
    bs_comp.BinarySensorDeviceClass = BinarySensorDeviceClass  # type: ignore[attr-defined]
    bs_comp.BinarySensorEntity = BinarySensorEntity  # type: ignore[attr-defined]

    update_comp = types.ModuleType("homeassistant.components.update")

    class UpdateDeviceClass(str, Enum):
        FIRMWARE = "firmware"

    from enum import IntFlag

    class UpdateEntityFeature(IntFlag):
        INSTALL = 1
        SPECIFIC_VERSION = 2
        PROGRESS = 4
        BACKUP = 8
        RELEASE_NOTES = 16

    class UpdateEntity(_BaseEntity):
        release_url: str | None = None
        release_summary: str | None = None

        @property
        def state(self) -> str:
            installed = getattr(self, "installed_version", None)
            latest = getattr(self, "latest_version", None)
            if installed is None or latest is None:
                return "unknown"
            ver_newer = getattr(self, "version_is_newer", None)
            if callable(ver_newer):
                return "on" if ver_newer(latest, installed) else "off"
            return "on" if latest != installed else "off"

    update_comp.DOMAIN = "update"  # type: ignore[attr-defined]
    update_comp.UpdateDeviceClass = UpdateDeviceClass  # type: ignore[attr-defined]
    update_comp.UpdateEntityFeature = UpdateEntityFeature  # type: ignore[attr-defined]
    update_comp.UpdateEntity = UpdateEntity  # type: ignore[attr-defined]

    button_comp = types.ModuleType("homeassistant.components.button")

    class ButtonDeviceClass(str, Enum):
        IDENTIFY = "identify"
        RESTART = "restart"
        UPDATE = "update"

    class ButtonEntity(_BaseEntity):
        pass

    button_comp.DOMAIN = "button"  # type: ignore[attr-defined]
    button_comp.ButtonDeviceClass = ButtonDeviceClass  # type: ignore[attr-defined]
    button_comp.ButtonEntity = ButtonEntity  # type: ignore[attr-defined]

    switch_comp = types.ModuleType("homeassistant.components.switch")

    class SwitchEntity(_BaseEntity):
        pass

    switch_comp.DOMAIN = "switch"  # type: ignore[attr-defined]
    switch_comp.SwitchEntity = SwitchEntity  # type: ignore[attr-defined]

    light_comp = types.ModuleType("homeassistant.components.light")

    class ColorMode(str, Enum):
        ONOFF = "onoff"

    class LightEntity(_BaseEntity):
        pass

    light_comp.DOMAIN = "light"  # type: ignore[attr-defined]
    light_comp.ColorMode = ColorMode  # type: ignore[attr-defined]
    light_comp.LightEntity = LightEntity  # type: ignore[attr-defined]

    image_comp = types.ModuleType("homeassistant.components.image")

    class ImageEntity(_BaseEntity):
        _entity_component_unrecorded_attributes = frozenset({"access_token", "entity_picture"})
        _attr_content_type: str = "image/jpeg"
        _attr_image_last_updated: datetime | None = None

        def __init__(self, hass: HomeAssistant, verify_ssl: bool = False) -> None:
            self.hass = hass
            self.access_tokens: list[str] = ["test_token_0"]

        @property
        def content_type(self) -> str:
            return self._attr_content_type

        @property
        def image_last_updated(self) -> datetime | None:
            return self._attr_image_last_updated

        @property
        def state(self) -> str | None:
            if self.image_last_updated is None:
                return None
            return self.image_last_updated.isoformat()

        def async_update_token(self) -> None:
            self.access_tokens.append(f"test_token_{len(self.access_tokens)}")

        def image(self) -> bytes | None:
            raise NotImplementedError

        async def async_image(self) -> bytes | None:
            return self.image()

    image_comp.DOMAIN = "image"  # type: ignore[attr-defined]
    image_comp.ImageEntity = ImageEntity  # type: ignore[attr-defined]

    cv_mod = types.ModuleType("homeassistant.helpers.config_validation")
    cv_mod.config_entry_only_config_schema = lambda domain: (lambda cfg: cfg)  # type: ignore[attr-defined]

    typing_mod = types.ModuleType("homeassistant.helpers.typing")
    typing_mod.ConfigType = dict[str, Any]  # type: ignore[attr-defined]

    storage_mod = types.ModuleType("homeassistant.helpers.storage")

    class Store:
        __class_getitem__ = classmethod(lambda cls, item: cls)

        def __init__(self, hass: HomeAssistant, version: int, key: str) -> None:
            self.hass = hass
            self.version = version
            self.key = key

        async def async_load(self) -> Any:
            return self.hass.data.setdefault("_stores", {}).get(self.key)

        async def async_save(self, data: Any) -> None:
            self.hass.data.setdefault("_stores", {})[self.key] = data

        def async_delay_save(self, data_func: Callable[[], Any], delay: float = 0) -> None:
            self.hass.data.setdefault("_stores", {})[self.key] = data_func()

        async def async_remove(self) -> None:
            self.hass.data.setdefault("_stores", {}).pop(self.key, None)

    storage_mod.Store = Store  # type: ignore[attr-defined]

    ir_mod = types.ModuleType("homeassistant.helpers.issue_registry")

    class IssueSeverity(str, Enum):
        WARNING = "warning"
        ERROR = "error"
        CRITICAL = "critical"

    _active_refreshes: list[tuple[str, str | None, set[tuple[str, str]]]] = []

    def async_create_issue(
        hass: HomeAssistant,
        domain: str,
        issue_id: str,
        **kwargs: Any,
    ) -> None:
        hass.data.setdefault("_issues", {})[(domain, issue_id)] = {
            "domain": domain,
            "issue_id": issue_id,
            **kwargs,
        }
        for r_dom, _pat, kept in _active_refreshes:
            if r_dom == domain:
                kept.add((domain, issue_id))

    def async_delete_issue(
        hass: HomeAssistant,
        domain: str,
        issue_id: str,
    ) -> None:
        hass.data.setdefault("_issues", {}).pop((domain, issue_id), None)

    class _IssueRefreshCtx:
        def __init__(
            self,
            hass: HomeAssistant,
            domain: str,
            issue_id_pattern: str | None = None,
            config_entry_id: str | None = None,
        ) -> None:
            self._hass = hass
            self._domain = domain
            self._pattern = issue_id_pattern
            self._entry_id = config_entry_id
            self._kept: set[tuple[str, str]] = set()

        def __enter__(self) -> "_IssueRefreshCtx":
            _active_refreshes.append((self._domain, self._pattern, self._kept))
            return self

        def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            _active_refreshes.pop()
            if exc_type is not None:
                return
            issues = self._hass.data.setdefault("_issues", {})
            for key in list(issues):
                dom, iid = key
                if dom != self._domain:
                    continue
                if self._pattern and not iid.startswith(self._pattern):
                    continue
                if self._entry_id and issues[key].get("config_entry_id") != self._entry_id:
                    continue
                if key not in self._kept:
                    issues.pop(key, None)

    def async_refresh_issues(
        hass: HomeAssistant,
        domain: str,
        *,
        issue_id_pattern: str | None = None,
        config_entry_id: str | None = None,
    ) -> _IssueRefreshCtx:
        return _IssueRefreshCtx(hass, domain, issue_id_pattern, config_entry_id)

    ir_mod.IssueSeverity = IssueSeverity  # type: ignore[attr-defined]
    ir_mod.async_create_issue = async_create_issue  # type: ignore[attr-defined]
    ir_mod.async_delete_issue = async_delete_issue  # type: ignore[attr-defined]
    ir_mod.async_refresh_issues = async_refresh_issues  # type: ignore[attr-defined]
    helpers_mod.issue_registry = ir_mod  # type: ignore[attr-defined]

    ar_mod = types.ModuleType("homeassistant.helpers.area_registry")

    @dataclass
    class AreaEntry:
        id: str
        name: str

    class FakeAreaRegistry:
        def __init__(self) -> None:
            self.areas: dict[str, AreaEntry] = {}

        def async_create(self, name: str, *, id: str | None = None) -> AreaEntry:
            area_id = id or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or uuid.uuid4().hex[:8]
            entry = AreaEntry(id=area_id, name=name)
            self.areas[area_id] = entry
            return entry

        def async_get_area(self, area_id: str) -> AreaEntry | None:
            return self.areas.get(area_id)

        def async_get_area_by_name(self, name: str) -> AreaEntry | None:
            lower = name.strip().lower()
            return next((a for a in self.areas.values() if a.name.lower() == lower), None)

    def ar_async_get(hass: HomeAssistant) -> FakeAreaRegistry:
        return hass.data.setdefault("_area_registry", FakeAreaRegistry())

    ar_mod.AreaEntry = AreaEntry  # type: ignore[attr-defined]
    ar_mod.AreaRegistry = FakeAreaRegistry  # type: ignore[attr-defined]
    ar_mod.async_get = ar_async_get  # type: ignore[attr-defined]
    helpers_mod.area_registry = ar_mod  # type: ignore[attr-defined]

    diag_comp = types.ModuleType("homeassistant.components.diagnostics")
    REDACTED = "**REDACTED**"

    def async_redact_data(data: Any, to_redact: Any) -> Any:
        if isinstance(data, list):
            return [async_redact_data(v, to_redact) for v in data]
        if not isinstance(data, dict):
            return data
        out: dict[str, Any] = {}
        for k, v in data.items():
            if v is not None and v != "" and k in to_redact:
                out[k] = REDACTED
            elif isinstance(v, (dict, list)):
                out[k] = async_redact_data(v, to_redact)
            else:
                out[k] = v
        return out

    diag_comp.REDACTED = REDACTED  # type: ignore[attr-defined]
    diag_comp.async_redact_data = async_redact_data  # type: ignore[attr-defined]

    http_comp = types.ModuleType("homeassistant.components.http")

    @dataclass
    class StaticPathConfig:
        url_path: str
        path: str
        cache_headers: bool = True

    http_comp.StaticPathConfig = StaticPathConfig  # type: ignore[attr-defined]

    fe_comp = types.ModuleType("homeassistant.components.frontend")
    DATA_EXTRA_MODULE_URL = "frontend_extra_module_url"

    def add_extra_js_url(hass: HomeAssistant, url: str, es5: bool = False) -> None:
        hass.data[DATA_EXTRA_MODULE_URL].add(url)

    fe_comp.DATA_EXTRA_MODULE_URL = DATA_EXTRA_MODULE_URL  # type: ignore[attr-defined]
    fe_comp.add_extra_js_url = add_extra_js_url  # type: ignore[attr-defined]

    sys.modules.update(
        {
            "homeassistant": ha,
            "homeassistant.const": const_mod,
            "homeassistant.core": core_mod,
            "homeassistant.exceptions": exc_mod,
            "homeassistant.util": util_mod,
            "homeassistant.util.dt": dt_mod,
            "homeassistant.data_entry_flow": def_mod,
            "homeassistant.config_entries": ce_mod,
            "homeassistant.helpers": helpers_mod,
            "homeassistant.helpers.aiohttp_client": aio_mod,
            "homeassistant.helpers.config_validation": cv_mod,
            "homeassistant.helpers.device_registry": dr_mod,
            "homeassistant.helpers.entity_registry": er_mod,
            "homeassistant.helpers.entity_platform": ep_mod,
            "homeassistant.helpers.issue_registry": ir_mod,
            "homeassistant.helpers.selector": sel_mod,
            "homeassistant.helpers.storage": storage_mod,
            "homeassistant.helpers.typing": typing_mod,
            "homeassistant.helpers.update_coordinator": uc_mod,
            "homeassistant.components": comps_mod,
            "homeassistant.components.device_tracker": dt_comp,
            "homeassistant.components.sensor": sensor_comp,
            "homeassistant.components.binary_sensor": bs_comp,
            "homeassistant.components.update": update_comp,
            "homeassistant.components.button": button_comp,
            "homeassistant.components.switch": switch_comp,
            "homeassistant.components.light": light_comp,
            "homeassistant.components.image": image_comp,
            "homeassistant.components.diagnostics": diag_comp,
            "homeassistant.components.http": http_comp,
            "homeassistant.components.frontend": fe_comp,
        }
    )


_install_asyncssh_stub()
_install_ha_stubs()
