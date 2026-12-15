# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Auto-registration of built-in Aruba Instant Lovelace dashboard cards."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN, FRONTEND_CARDS_URL_PATH, FRONTEND_I18N_URL_PATH

_LOGGER = logging.getLogger(__name__)
_FRONTEND_LOCK_KEY = f"{DOMAIN}_frontend_lock"
_FRONTEND_REGISTERED_KEY = f"{DOMAIN}_frontend_cards_url"
_FRONTEND_EXTRA_JS_KEY = f"{DOMAIN}_frontend_extra_js_registered"
_BUNDLE_PATH = Path(__file__).resolve().parent / "frontend" / "aruba-cards.js"
_I18N_DIR = Path(__file__).resolve().parent / "frontend" / "i18n"


def _compute_bundle_info() -> tuple[Path, str] | None:
    """Verify JS bundle exists and compute a 10-hex-char SHA-256 cache-busting tag."""
    if not _BUNDLE_PATH.is_file():
        return None
    hasher = hashlib.sha256(_BUNDLE_PATH.read_bytes())
    if _I18N_DIR.is_dir():
        for i18n_file in sorted(_I18N_DIR.glob("*.json")):
            hasher.update(i18n_file.name.encode("utf-8"))
            hasher.update(i18n_file.read_bytes())
    return (_BUNDLE_PATH, hasher.hexdigest()[:10])


async def async_register_frontend(hass: HomeAssistant) -> str | None:
    """Register the static JS bundle and Lovelace extra module URL once per HA runtime."""
    existing = hass.data.get(_FRONTEND_REGISTERED_KEY)
    if (
        isinstance(existing, str)
        and existing
        and hass.data.get(_FRONTEND_EXTRA_JS_KEY) is True
    ):
        return existing

    lock: asyncio.Lock = hass.data.setdefault(_FRONTEND_LOCK_KEY, asyncio.Lock())
    async with lock:
        versioned_url = hass.data.get(_FRONTEND_REGISTERED_KEY)
        if not isinstance(versioned_url, str) or not versioned_url:
            http = getattr(hass, "http", None)
            register_paths = getattr(http, "async_register_static_paths", None)
            if http is None or not callable(register_paths):
                return None

            bundle_info = await asyncio.to_thread(_compute_bundle_info)
            if bundle_info is None:
                _LOGGER.warning("Built-in Lovelace bundle missing at %s", _BUNDLE_PATH)
                return None

            js_path, digest = bundle_info
            versioned_url = f"{FRONTEND_CARDS_URL_PATH}?v={digest}"

            static_configs = [
                StaticPathConfig(
                    FRONTEND_CARDS_URL_PATH,
                    str(js_path),
                    cache_headers=True,
                )
            ]
            if _I18N_DIR.is_dir():
                static_configs.append(
                    StaticPathConfig(
                        FRONTEND_I18N_URL_PATH,
                        str(_I18N_DIR),
                        cache_headers=True,
                    )
                )
            await register_paths(static_configs)
            hass.data[_FRONTEND_REGISTERED_KEY] = versioned_url

        if hass.data.get(_FRONTEND_EXTRA_JS_KEY) is not True:
            loaded_components = (
                getattr(getattr(hass, "config", None), "components", ()) or ()
            )
            if DATA_EXTRA_MODULE_URL in hass.data or "frontend" in loaded_components:
                try:
                    add_extra_js_url(hass, versioned_url)
                except KeyError:
                    _LOGGER.debug(
                        "Frontend extra module registry not yet initialized; will retry on entry setup"
                    )
                else:
                    hass.data[_FRONTEND_EXTRA_JS_KEY] = True

        return versioned_url
