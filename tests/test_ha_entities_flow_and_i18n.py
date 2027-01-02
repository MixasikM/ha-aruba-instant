# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Tests for HA ConfigFlow/OptionsFlow, entities, diagnostics, HACS/hassfest, i18n, and privacy."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Any

from PIL import Image
import pytest

from custom_components.aruba_instant import (
    async_remove_config_entry_device,
    async_remove_entry,
    async_setup,
    async_setup_entry,
    async_unload_entry,
)
from custom_components.aruba_instant.adapters.rest_client import _redact_sid
from custom_components.aruba_instant.binary_sensor import (
    ArubaApConductorBinarySensor,
    ArubaApOnlineBinarySensor,
    async_setup_entry as async_setup_binary_sensor,
)
from custom_components.aruba_instant.button import (
    ArubaApRebootButton,
    ArubaGuestPasswordRegenerateButton,
    async_setup_entry as async_setup_button,
)
from custom_components.aruba_instant.image import (
    ArubaGuestWifiQrImage,
    async_setup_entry as async_setup_image,
)
from custom_components.aruba_instant.config_flow import (
    ArubaInstantConfigFlow,
    ArubaOptionsFlow,
    _clean_host,
)
from custom_components.aruba_instant.const import (
    CONF_APPLY_TO_ALL_NODES,
    CONF_CONFIRM_ACTION,
    CONF_CONSIDER_HOME,
    CONF_ENABLE_ROAMING_SENSORS,
    CONF_ENABLE_WRITE_CONTROLS,
    CONF_EXCLUDE_MACS,
    CONF_HOSTS,
    CONF_NETWORK_NAME,
    CONF_NODES,
    CONF_QR_SSIDS,
    CONF_SEPARATE_CREDENTIALS,
    CONF_SHOW_GUEST_PASSWORD,
    CONF_SITE_NAME,
    CONF_TARGET_HOST,
    CONF_TOPOLOGY_MODE,
    CONF_TRACK_NEW_CLIENTS,
    CONF_TRACKED_SSIDS,
    CONF_TRANSPORT,
    CONFIRM_ENABLE_REST,
    CONFIRM_USE_SSH_READONLY,
    DOMAIN,
    SERVICE_PURGE_STALE_CLIENTS,
    SERVICE_SET_SSID_PASSWORD,
    TOPOLOGY_CLUSTER,
    TOPOLOGY_MULTI_AP,
    TRANSPORT_AUTO,
    TRANSPORT_REST,
    TRANSPORT_SSH,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from custom_components.aruba_instant.coordinator import ArubaDataUpdateCoordinator
from custom_components.aruba_instant.device_tracker import (
    ArubaClientScannerEntity,
    async_setup_entry as async_setup_dt,
)
from custom_components.aruba_instant.config_flow import (
    _visible_optional,
    _visible_required,
)
from custom_components.aruba_instant.diagnostics import (
    ISSUE_KEYS_TO_REDACT,
    async_get_config_entry_diagnostics,
)
from custom_components.aruba_instant.entity import build_aruba_object_id
from custom_components.aruba_instant.ports.cluster_client import (
    ArubaAuthError,
    ArubaClientError,
    ArubaConnectionError,
    ArubaReadOnlyCliError,
    ArubaRestApiDisabledError,
)
from custom_components.aruba_instant.sensor import (
    ArubaApFirmwareSensor,
    ArubaApUptimeSensor,
    ArubaClientAccessPointSensor,
    ArubaClientSsidSensor,
    ArubaClusterFirmwareSensor,
    ArubaClusterMasterApSensor,
    ArubaSsidClientsSensor,
    async_setup_entry as async_setup_sensor,
)
from custom_components.aruba_instant.switch import (
    ArubaSsidEnabledSwitch,
    async_setup_entry as async_setup_switch,
)
from custom_components.aruba_instant.update import (
    ArubaClusterFirmwareUpdateEntity,
    _build_aruba_release_url,
    async_setup_entry as async_setup_update,
)
from homeassistant.components.update import UpdateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.update_coordinator import (
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util
from tests.fixtures.aruba_8_10_samples import (
    IMAGE_CHECK_ERROR_XML,
    IMAGE_CHECK_SUCCESS_EMPTY_XML,
    IMAGE_CHECK_UPDATE_XML,
    SHOW_APS_OUTPUT,
    SHOW_CLIENTS_OUTPUT,
    SHOW_IMAGE_VERSION_OUTPUT,
    SHOW_NETWORK_OUTPUT,
    SHOW_SUMMARY_OUTPUT,
    SHOW_SUMMARY_STANDALONE_AOS10,
    SHOW_UPGRADE_INFO_OUTPUT,
    SHOW_VERSION_OUTPUT,
)
from custom_components.aruba_instant.engine.parsers import (
    build_firmware_info,
    build_snapshot,
    parse_image_check_xml,
)


def _collect(
    bucket: list[Any], subentry_calls: list[tuple[str | None, int]] | None = None
):
    """Build an async_add_entities callback accepting config_subentry_id."""

    def _add(
        entities: list[Any], *, config_subentry_id: str | None = None, **_kw: Any
    ) -> None:
        bucket.extend(entities)
        if subentry_calls is not None:
            subentry_calls.append((config_subentry_id, len(entities)))

    return _add

REPO_ROOT = Path(__file__).resolve().parent.parent
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "aruba_instant"

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


_HTML_TAG_RE = re.compile(r"<[a-z].*?>", re.IGNORECASE)
_SINGLE_QUOTED_PLACEHOLDER_RE = re.compile(r"'[^']*\{[a-zA-Z0-9_]+\}[^']*'")
_SPDX_HEADER = (
    "# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)\n"
    "# SPDX-License-Identifier: Apache-2.0\n"
)


def _flatten_keys_and_placeholders(obj: Any, prefix: str = "") -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else k
            out.update(_flatten_keys_and_placeholders(v, full))
    elif isinstance(obj, str):
        out[prefix] = set(_PLACEHOLDER_RE.findall(obj))
    return out


def _flatten_strings(obj: Any) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            items.extend((f"{k}.{sub_k}" if sub_k else k, val) for sub_k, val in _flatten_strings(v))
    elif isinstance(obj, str):
        items.append(("", obj))
    return items


def test_manifest_hacs_brand_and_i18n_parity() -> None:
    manifest = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
    keys = list(manifest.keys())
    assert keys[0] == "domain"
    assert keys[1] == "name"
    assert keys[2:] == sorted(keys[2:]), "manifest.json keys after name must be alphabetical"
    assert manifest["integration_type"] == "hub"
    assert manifest["version"] == "1.2.0"
    assert manifest["after_dependencies"] == ["frontend", "http"]
    assert manifest["connectivity"] == ["network"]
    assert manifest["requirements"] == [
        "PyQRCode>=1.2.1",
        "asyncssh>=2.14.2",
    ]
    assert not any(req.lower().startswith("pillow") for req in manifest["requirements"])
    assert manifest["categories"] == [
        "computers_network.routers_network",
        "presence_location.network_presence",
    ]

    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert "render_readme" not in hacs
    assert hacs["homeassistant"] == "2026.8.0"
    assert hacs["zip_release"] is True
    assert hacs["filename"] == "aruba_instant.zip"

    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in license_text and "Version 2.0" in license_text
    notice_text = (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "MixasikM" in notice_text and "Apache License, Version 2.0" in notice_text

    for py_path in sorted([*INTEGRATION_DIR.rglob("*.py"), *(REPO_ROOT / "tests").rglob("*.py")]):
        assert py_path.read_text(encoding="utf-8").startswith(
            _SPDX_HEADER
        ), f"Missing Apache-2.0 SPDX header in {py_path}"

    brand_specs = (
        ("icon.png", (256, 256)),
        ("icon@2x.png", (512, 512)),
        ("logo.png", (512, 160)),
        ("logo@2x.png", (1024, 320)),
        ("dark_logo.png", (512, 160)),
        ("dark_logo@2x.png", (1024, 320)),
    )
    for fname, expected_size in brand_specs:
        with Image.open(INTEGRATION_DIR / "brand" / fname) as im:
            assert im.size == expected_size
            assert im.mode == "RGBA"
            assert not im.info

    for img_name in ("cards-cluster-ap.png", "cards-guest-wifi.png"):
        img_path = REPO_ROOT / "images" / img_name
        assert img_path.is_file(), f"Missing README screenshot: {img_path}"
        with Image.open(img_path) as im:
            assert im.format == "PNG"
            assert im.size[0] >= 1200 and im.size[1] >= 400
            assert not im.info, f"PNG metadata must be stripped from {img_path}"

    strings_raw = (INTEGRATION_DIR / "strings.json").read_text(encoding="utf-8")
    en_raw = (INTEGRATION_DIR / "translations" / "en.json").read_text(encoding="utf-8")
    assert strings_raw == en_raw, "strings.json must match translations/en.json"

    base_obj = json.loads(strings_raw)
    base_map = _flatten_keys_and_placeholders(base_obj)
    for key_path, text_val in _flatten_strings(base_obj):
        assert not _HTML_TAG_RE.search(text_val), f"HTML-like tag rejected by hassfest at {key_path}: {text_val}"
        assert not _SINGLE_QUOTED_PLACEHOLDER_RE.search(text_val), (
            f"Single-quoted placeholder rejected by hassfest at {key_path}: {text_val}"
        )

    for lang in ("de", "ru", "nl", "fr", "pl", "es", "it"):
        lang_json = json.loads(
            (INTEGRATION_DIR / "translations" / f"{lang}.json").read_text(encoding="utf-8")
        )
        lang_map = _flatten_keys_and_placeholders(lang_json)
        assert set(lang_map.keys()) == set(base_map.keys()), f"Key mismatch in {lang}.json"
        for k, phs in base_map.items():
            assert lang_map[k] == phs, f"Placeholder mismatch at {lang}:{k}"
        for key_path, text_val in _flatten_strings(lang_json):
            assert not _HTML_TAG_RE.search(text_val), f"HTML-like tag at {lang}:{key_path}: {text_val}"
            assert not _SINGLE_QUOTED_PLACEHOLDER_RE.search(text_val), (
                f"Single-quoted placeholder rejected by hassfest at {lang}:{key_path}: {text_val}"
            )
            assert not ("{" in text_val and "'" in text_val), (
                f"ASCII apostrophe alongside placeholder breaks hassfest ICU at {lang}:{key_path}: {text_val}"
            )

    frontend_i18n_dir = INTEGRATION_DIR / "frontend" / "i18n"
    fe_en = json.loads((frontend_i18n_dir / "en.json").read_text(encoding="utf-8"))
    fe_en_keys = set(fe_en.keys())
    assert fe_en_keys
    for lang in ("de", "ru", "nl", "fr", "pl", "es", "it"):
        fe_lang = json.loads((frontend_i18n_dir / f"{lang}.json").read_text(encoding="utf-8"))
        assert set(fe_lang.keys()) == fe_en_keys, f"Frontend i18n key mismatch in {lang}.json"
        for k, v in fe_lang.items():
            assert isinstance(v, str) and v.strip(), f"Empty frontend i18n value at {lang}:{k}"


def test_public_release_files_zero_private_leaks() -> None:
    """Ensure all public release files contain zero RFC 1918 private IPs or local OS paths."""
    forbidden_re = re.compile(
        r"(?:"
        r"\b(?:10\.(?:\d{1,3}\.){2}\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"
        r"|/(?:home|mnt|Users)/[A-Za-z0-9_.-]+"
        r"|[A-Z]:\\(?:Users|Projects)\\"
        r")"
    )
    public_targets = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "CHANGELOG.md",
        REPO_ROOT / "CONTRIBUTING.md",
        REPO_ROOT / "hacs.json",
        REPO_ROOT / "LICENSE",
        REPO_ROOT / "NOTICE",
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / ".gitignore",
        *INTEGRATION_DIR.rglob("*.py"),
        *INTEGRATION_DIR.rglob("*.js"),
        *INTEGRATION_DIR.rglob("*.json"),
        *INTEGRATION_DIR.rglob("*.yaml"),
        *(REPO_ROOT / "tests").rglob("*.py"),
        *(REPO_ROOT / ".github").rglob("*.yml"),
    ]
    for path in public_targets:
        text = path.read_text(encoding="utf-8")
        assert not forbidden_re.search(text), f"Private IP/local path leaked in {path}"

    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "Disclaimer" in readme_text and "Apache License, Version 2.0" in readme_text
    contrib_text = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "Apache License" in contrib_text
    doc_checks = [
        ("README.md", readme_text),
        ("CONTRIBUTING.md", contrib_text),
        *[
            (p.name, p.read_text(encoding="utf-8"))
            for p in sorted((REPO_ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"))
        ],
    ]
    for doc_name, doc_text in doc_checks:
        github_refs = set(re.findall(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", doc_text))
        assert github_refs <= {"MixasikM/ha-aruba-instant"}, f"Unexpected external repo link in {doc_name}: {github_refs}"

    stray_suffixes = (".bak", ".orig")
    stray_names = {".idea", ".vscode", ".DS_Store"}
    for pub_dir in (INTEGRATION_DIR, REPO_ROOT / "tests", REPO_ROOT / ".github"):
        for item in pub_dir.rglob("*"):
            if "__pycache__" in item.parts:
                continue
            assert item.name not in stray_names, f"Stray IDE/OS artifact found: {item}"
            assert not item.name.endswith(stray_suffixes), f"Stray backup artifact found: {item}"


def test_aruba_object_id_helper() -> None:
    assert build_aruba_object_id("Alice-Phone") == "aruba_alice_phone"
    assert build_aruba_object_id("Aruba-AP-Lobby") == "aruba_ap_lobby"
    assert build_aruba_object_id("MainCluster_total_clients") == "aruba_maincluster_total_clients"
    assert build_aruba_object_id("!!!", fallback="aa:bb:cc:11:22:33") == "aruba_aa_bb_cc_11_22_33"


async def test_config_flow_cluster_503_explicit_consent_readonly_ssh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flow = ArubaInstantConfigFlow()
    flow.hass = HomeAssistant()

    class _Fake503Response:
        status = 503

        async def __aenter__(self) -> _Fake503Response:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def text(self) -> str:
            return "REST API Service is not enabled"

    class _Fake503Session:
        def post(self, *args: Any, **kwargs: Any) -> _Fake503Response:
            return _Fake503Response()

    # Exercise REAL unmocked _async_probe_node -> AutoTransportClient -> ArubaRestClient 503
    flow.hass._test_session = _Fake503Session()

    snap = build_snapshot(
        SHOW_SUMMARY_OUTPUT, SHOW_NETWORK_OUTPUT, SHOW_APS_OUTPUT, SHOW_CLIENTS_OUTPUT
    )

    async def fake_ssh_fetch(self: Any) -> Any:
        return snap

    monkeypatch.setattr(
        "custom_components.aruba_instant.adapters.ssh_client.ArubaSshClient.async_fetch_snapshot",
        fake_ssh_fetch,
    )

    menu_res = await flow.async_step_user()
    assert menu_res["type"] == "menu"

    res_503 = await flow.async_step_cluster(
        {
            CONF_HOST: "192.0.2.10",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
            CONF_TRANSPORT: TRANSPORT_AUTO,
            "advanced": {},
        }
    )
    assert res_503["step_id"] == "confirm_enable_rest"
    assert res_503["description_placeholders"]["host"] == "192.0.2.10"

    # Decline modifying AP config -> proceed straight to filters using cached credentials
    res_filters = await flow.async_step_confirm_enable_rest(
        {CONF_CONFIRM_ACTION: CONFIRM_USE_SSH_READONLY}
    )
    assert res_filters["step_id"] == "filters"

    created = await flow.async_step_filters(
        {
            CONF_TRACKED_SSIDS: ["CorpWiFi"],
            CONF_CONSIDER_HOME: 180,
        }
    )
    assert created["type"] == "create_entry"
    assert created["data"][CONF_NODES][0][CONF_TRANSPORT] == TRANSPORT_SSH
    assert created["data"][CONF_NODES][0]["ap_id"] == "SN00000001"

    # Also verify reconfigure_cluster routes 503 -> confirm_enable_rest cleanly
    existing = ConfigEntry(
        entry_id="cluster_rc",
        unique_id="cluster_192.0.2.10",
        data=created["data"],
        options=created["options"],
    )
    rc_flow = ArubaInstantConfigFlow()
    rc_flow.hass = flow.hass
    rc_flow.context = {"reconfigure_entry": existing}
    rc_503 = await rc_flow.async_step_reconfigure_cluster(
        {
            CONF_HOST: "192.0.2.10",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "",
            CONF_TRANSPORT: TRANSPORT_AUTO,
            "advanced": {},
        }
    )
    assert rc_503["step_id"] == "confirm_enable_rest"


async def test_config_flow_multi_ap_smart_auth_fallback_and_reconfigure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flow = ArubaInstantConfigFlow()
    flow.hass = HomeAssistant()

    snap = build_snapshot(
        SHOW_SUMMARY_STANDALONE_AOS10,
        SHOW_NETWORK_OUTPUT,
        SHOW_APS_OUTPUT,
        SHOW_CLIENTS_OUTPUT,
    )

    async def fake_probe(self: Any, node: dict[str, Any]) -> tuple[Any, str]:
        if node[CONF_HOST] == "192.0.2.12" and node[CONF_PASSWORD] != "serial_pw":
            raise ArubaAuthError("rejected", host="192.0.2.12")
        return snap, TRANSPORT_SSH

    monkeypatch.setattr(ArubaInstantConfigFlow, "_async_probe_node", fake_probe)

    res_cred = await flow.async_step_multi_ap(
        {
            CONF_NETWORK_NAME: "Office",
            CONF_HOSTS: ["192.0.2.11", "192.0.2.12"],
            CONF_SEPARATE_CREDENTIALS: False,
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "shared_pw",
            CONF_TRANSPORT: TRANSPORT_AUTO,
            "advanced": {},
        }
    )
    # 192.0.2.11 succeeded; only 192.0.2.12 triggers ap_credentials fallback
    assert res_cred["step_id"] == "ap_credentials"
    assert res_cred["description_placeholders"]["host"] == "192.0.2.12"

    res_filters = await flow.async_step_ap_credentials(
        {CONF_USERNAME: "admin", CONF_PASSWORD: "serial_pw", CONF_TRANSPORT: TRANSPORT_AUTO, "advanced": {}}
    )
    assert res_filters["step_id"] == "filters"
    entry_res = await flow.async_step_filters({CONF_TRACKED_SSIDS: ["CorpWiFi"]})
    assert len(entry_res["data"][CONF_NODES]) == 2

    # Test per-AP Reauth + Remove AP cleanup
    entry = ConfigEntry(
        entry_id="multi_1",
        data=entry_res["data"],
        options=entry_res["options"],
    )
    dev_reg = dr.async_get(flow.hass)
    ap_dev = dev_reg.async_get_or_create(
        config_entry_id="multi_1",
        identifiers={(DOMAIN, "ap_multi_1_SN00000001")},
        name="Aruba AP-Lobby",
    )

    reauth_flow = ArubaInstantConfigFlow()
    reauth_flow.hass = flow.hass
    reauth_flow.context = {"reauth_entry": entry}
    r_form = await reauth_flow.async_step_reauth({"failed_hosts": ["192.0.2.12"]})
    assert r_form["description_placeholders"]["host"] == "192.0.2.12"
    r_done = await reauth_flow.async_step_reauth_confirm(
        {
            CONF_TARGET_HOST: "192.0.2.12",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "serial_pw",
            CONF_APPLY_TO_ALL_NODES: False,
        }
    )
    assert r_done["type"] == "abort"

    reconf_flow = ArubaInstantConfigFlow()
    reconf_flow.hass = flow.hass
    reconf_flow.context = {"reconfigure_entry": entry}
    rem_done = await reconf_flow.async_step_remove_ap({CONF_TARGET_HOST: "192.0.2.11"})
    assert rem_done["type"] == "abort"
    assert len(entry.data[CONF_NODES]) == 1
    assert dev_reg.async_get_device_by_identifier((DOMAIN, "ap_multi_1_SN00000001"), "multi_1") is None
    assert ap_dev.id not in dev_reg.devices


async def test_coordinator_consider_home_reauth_entities_and_diagnostics() -> None:
    hass = HomeAssistant()
    now = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
    snap = build_snapshot(
        SHOW_SUMMARY_OUTPUT, SHOW_NETWORK_OUTPUT, SHOW_APS_OUTPUT, SHOW_CLIENTS_OUTPUT, fetched_at=now
    )

    class _MockClient:
        def __init__(self) -> None:
            self.mode = "ok"

        async def async_fetch_snapshot(self) -> Any:
            if self.mode == "auth":
                raise ArubaAuthError("bad creds", host="192.0.2.10")
            if self.mode == "conn_err":
                raise ArubaConnectionError("transient timeout", host="192.0.2.10")
            if self.mode == "empty":
                return build_snapshot(
                    SHOW_SUMMARY_OUTPUT, SHOW_NETWORK_OUTPUT, SHOW_APS_OUTPUT, "", fetched_at=now
                )
            return snap

        async def async_close(self) -> None:
            return None

    mock_client = _MockClient()
    entry = ConfigEntry(
        entry_id="cluster_1",
        unique_id="cluster_192.0.2.10",
        title="Aruba MainCluster",
        data={
            CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER,
            CONF_SITE_NAME: "MainCluster",
            CONF_NODES: [
                {
                    CONF_HOST: "192.0.2.10",
                    CONF_USERNAME: "admin",
                    CONF_PASSWORD: "secret_password",
                    CONF_TRANSPORT: "rest",
                }
            ],
        },
        options={
            CONF_TRACKED_SSIDS: ["CorpWiFi", "Guest WiFi"],
            CONF_CONSIDER_HOME: 180,
            CONF_TRACK_NEW_CLIENTS: True,
            CONF_ENABLE_ROAMING_SENSORS: False,
        },
    )

    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=mock_client,  # type: ignore[arg-type]
        site_name="MainCluster",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    await coord.async_config_entry_first_refresh()

    # Pre-seed an away phone whose RegistryEntry.original_name is "Aruba Wi-Fi" while DeviceEntry.name is "Away-Phone"
    dev_reg = dr.async_get(hass)
    away_dev = dev_reg.async_get_or_create(
        config_entry_id="cluster_1",
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:99:88:77")},
        name="Away-Phone",
    )
    reg = er.async_get(hass)
    reg.entities.items["device_tracker.aruba_away_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_away_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="cluster_1_aa:bb:cc:99:88:77",
        config_entry_id="cluster_1",
        original_name="Aruba Wi-Fi",
        device_id=away_dev.id,
    )

    added_dt: list[ArubaClientScannerEntity] = []
    entry.runtime_data = type(
        "Runtime", (), {"coordinator": coord, "client": mock_client, "cluster_device_id": "dev_1", "site_name": "MainCluster", "topology_mode": TOPOLOGY_CLUSTER}
    )()
    await async_setup_dt(hass, entry, _collect(added_dt))  # type: ignore[arg-type]

    by_eid = {e.entity_id: e for e in added_dt}
    assert "device_tracker.aruba_alice_phone" in by_eid
    assert "device_tracker.aruba_away_phone" in by_eid
    assert by_eid["device_tracker.aruba_alice_phone"].unique_id == "cluster_1_aa:bb:cc:11:22:33"
    assert by_eid["device_tracker.aruba_away_phone"].unique_id == "cluster_1_aa:bb:cc:99:88:77"
    assert by_eid["device_tracker.aruba_alice_phone"].entity_registry_enabled_default is True
    assert by_eid["device_tracker.aruba_alice_phone"].is_connected is True
    assert by_eid["device_tracker.aruba_alice_phone"].extra_state_attributes["access_point"] == "AP-Lab Desk"
    assert by_eid["device_tracker.aruba_away_phone"].is_connected is False
    assert by_eid["device_tracker.aruba_away_phone"].state == "not_home"
    assert by_eid["device_tracker.aruba_away_phone"].available is True
    assert ArubaClientScannerEntity._unrecorded_attributes == frozenset(
        {"signal", "speed_mbps", "tx_rate_mbps", "rx_rate_mbps", "tx_kbps", "rx_kbps"}
    )
    assert getattr(
        ArubaClientScannerEntity, "_Entity__combined_unrecorded_attributes", frozenset()
    ) >= frozenset({"signal", "speed_mbps"})
    # Restored away device keeps "Away-Phone" and starts stale retention clock without flipping online
    assert by_eid["device_tracker.aruba_away_phone"].hostname == "Away-Phone"
    assert by_eid["device_tracker.aruba_away_phone"]._attr_device_info.name == "Away-Phone"
    assert "aa:bb:cc:99:88:77" in coord.last_seen

    # Sensors: master_ap in cluster mode + 6ghz util on AP-Lobby + uptime 120s drift guard
    added_sensors: list[Any] = []
    await async_setup_sensor(hass, entry, _collect(added_sensors))  # type: ignore[arg-type]
    sensor_eids = {s.entity_id: s for s in added_sensors}
    assert "sensor.aruba_maincluster_total_clients" in sensor_eids
    assert "sensor.aruba_maincluster_master_ap" in sensor_eids
    assert "sensor.aruba_ap_lobby_6ghz_utilization" in sensor_eids
    assert "sensor.aruba_ap_lab_desk_6ghz_utilization" not in sensor_eids
    assert any(isinstance(s, ArubaSsidClientsSensor) for s in added_sensors)
    assert any(isinstance(s, ArubaClusterMasterApSensor) for s in added_sensors)

    uptime_sensor = sensor_eids["sensor.aruba_ap_lobby_uptime"]
    assert isinstance(uptime_sensor, ArubaApUptimeSensor)
    boot1 = uptime_sensor.native_value
    assert boot1 is not None

    # First refresh with no cached snapshot fails immediately on ArubaConnectionError
    fresh_fail_client = _MockClient()
    fresh_fail_client.mode = "conn_err"
    fresh_coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=fresh_fail_client,  # type: ignore[arg-type]
        site_name="MainCluster",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    with pytest.raises(UpdateFailedUnreachable):
        await fresh_coord.async_config_entry_first_refresh()

    # Subsequent transient poll failures preserve snapshot for 2 polls, fail on 3rd, and recover cleanly
    mock_client.mode = "conn_err"
    await coord.async_refresh()
    assert coord.last_update_success is True
    assert coord.data is snap
    await coord.async_refresh()
    assert coord.last_update_success is True
    assert coord.data is snap
    await coord.async_refresh()
    assert coord.last_update_success is False
    mock_client.mode = "ok"
    await coord.async_refresh()
    assert coord.last_update_success is True
    assert coord._consecutive_failures == 0

    # Auth failure forwards failed_hosts via async_start_reauth before raising ConfigEntryAuthFailed
    mock_client.mode = "auth"
    with pytest.raises(ConfigEntryAuthFailed):
        await coord._async_update_data()
    assert entry.reauth_calls[-1]["data"] == {"failed_hosts": ["192.0.2.10"]}

    # Diagnostics redaction check (including unique_id, title, site_name, role)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(diag)
    assert "secret_password" not in dumped
    assert "192.0.2.10" not in dumped
    assert "MainCluster" not in dumped
    assert "aa:bb:cc:11:22:33" not in dumped
    assert "SN00000001" not in dumped
    assert "CorpWiFi" not in dumped
    assert "Alice-Phone" not in dumped


async def test_options_flow_registry_sync_and_multi_ap_omits_master_ap() -> None:
    hass = HomeAssistant()
    now = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
    snap = build_snapshot(
        SHOW_SUMMARY_STANDALONE_AOS10,
        SHOW_NETWORK_OUTPUT,
        SHOW_APS_OUTPUT,
        SHOW_CLIENTS_OUTPUT,
        fetched_at=now,
    )

    class _MockClient:
        async def async_fetch_snapshot(self) -> Any:
            return snap

        async def async_close(self) -> None:
            return None

    entry = ConfigEntry(
        entry_id="multi_2",
        title="Aruba Office",
        data={
            CONF_TOPOLOGY_MODE: TOPOLOGY_MULTI_AP,
            CONF_SITE_NAME: "Office",
            CONF_NODES: [],
        },
        options={
            CONF_TRACKED_SSIDS: ["CorpWiFi"],
            CONF_CONSIDER_HOME: 180,
            CONF_ENABLE_ROAMING_SENSORS: False,
        },
    )
    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=_MockClient(),  # type: ignore[arg-type]
        site_name="Office",
        topology_mode=TOPOLOGY_MULTI_AP,
    )
    await coord.async_config_entry_first_refresh()
    entry.runtime_data = type(
        "Runtime",
        (),
        {
            "coordinator": coord,
            "client": _MockClient(),
            "cluster_device_id": "dev_hub",
            "site_name": "Office",
            "topology_mode": TOPOLOGY_MULTI_AP,
        },
    )()

    # Multi-AP omits Master AP sensor
    added_sensors: list[Any] = []
    await async_setup_sensor(hass, entry, _collect(added_sensors))  # type: ignore[arg-type]
    assert not any(isinstance(s, ArubaClusterMasterApSensor) for s in added_sensors)

    # User-disabled entity must never be overwritten by sync_registry_filters
    reg = er.async_get(hass)
    reg.entities.items["device_tracker.aruba_alice_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_alice_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="multi_2_aa:bb:cc:11:22:33",
        config_entry_id="multi_2",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    coord.sync_registry_filters()
    assert (
        reg.entities.items["device_tracker.aruba_alice_phone"].disabled_by
        == er.RegistryEntryDisabler.USER
    )

    # OptionsFlowWithReload form & save
    opt_flow = ArubaOptionsFlow()
    opt_flow._test_config_entry = entry
    form = await opt_flow.async_step_init()
    assert form["step_id"] == "init"
    saved = await opt_flow.async_step_init(
        {
            CONF_TRACKED_SSIDS: ["CorpWiFi", "Guest WiFi"],
            CONF_ENABLE_ROAMING_SENSORS: True,
            CONF_CONSIDER_HOME: 240,
        }
    )
    assert saved["type"] == "create_entry"
    assert saved["data"][CONF_CONSIDER_HOME] == 240
    assert saved["data"][CONF_ENABLE_ROAMING_SENSORS] is True


async def test_integration_setup_unload_binary_sensors_roaming_and_enable_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise __init__ lifecycle, binary_sensor, roaming sensors, _clean_host, and enable-REST flows."""
    # Host normalization & invalid character guards + SID log redaction
    assert _clean_host("https://192.0.2.10:4343/rest") == "192.0.2.10"
    assert _clean_host("[2001:db8::1]:4343") == "2001:db8::1"
    assert _clean_host("foo bar") == ""
    assert _clean_host("user@192.0.2.10") == ""
    assert _clean_host("192.0.2.10?cmd=x") == ""
    assert _redact_sid("Error requesting https://192.0.2.10:4343/rest/show-cmd?sid=secret123&cmd=show") == (
        "Error requesting https://192.0.2.10:4343/rest/show-cmd?sid=***&cmd=show"
    )

    hass = HomeAssistant()
    now = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
    snap = build_snapshot(
        SHOW_SUMMARY_OUTPUT, SHOW_NETWORK_OUTPUT, SHOW_APS_OUTPUT, SHOW_CLIENTS_OUTPUT, fetched_at=now
    )
    closed = False

    class _FakeClusterClient:
        async def async_fetch_snapshot(self) -> Any:
            return snap

        async def async_close(self) -> None:
            nonlocal closed
            closed = True

    monkeypatch.setattr(
        "custom_components.aruba_instant.build_cluster_client",
        lambda *_args, **_kwargs: _FakeClusterClient(),
    )

    entry = ConfigEntry(
        entry_id="cluster_init",
        title="Aruba MainCluster",
        data={
            CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER,
            CONF_SITE_NAME: "MainCluster",
            CONF_NODES: [{CONF_HOST: "192.0.2.10", CONF_USERNAME: "admin", CONF_PASSWORD: "pw", CONF_TRANSPORT: TRANSPORT_REST}],
        },
        options={
            CONF_TRACKED_SSIDS: ["CorpWiFi"],
            CONF_CONSIDER_HOME: 180,
            CONF_ENABLE_ROAMING_SENSORS: True,
        },
    )
    # Pre-seed a legacy bare-MAC offline tracker and a conflict-guard pair before setup
    reg_pre = er.async_get(hass)
    dev_reg_pre = dr.async_get(hass)
    bare_away_dev = dev_reg_pre.async_get_or_create(
        config_entry_id="cluster_init",
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:77:88:99")},
        name="Bare-Away-Phone",
    )
    reg_pre.entities.items["device_tracker.aruba_bare_away_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_bare_away_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="aa:bb:cc:77:88:99",
        config_entry_id="cluster_init",
        device_id=bare_away_dev.id,
    )
    reg_pre.entities.items["device_tracker.aruba_alice_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_alice_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="cluster_init_aa:bb:cc:11:22:33",
        config_entry_id="cluster_init",
    )
    reg_pre.entities.items["device_tracker.aruba_alice_phone_dup"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_alice_phone_dup",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="aa:bb:cc:11:22:33",
        config_entry_id="cluster_init",
    )

    assert await async_setup_entry(hass, entry) is True  # type: ignore[arg-type]
    assert entry.runtime_data is not None
    assert reg_pre.entities.items["device_tracker.aruba_bare_away_phone"].unique_id == "cluster_init_aa:bb:cc:77:88:99"
    # Conflict guard skips colliding bare MAC without raising ValueError
    assert reg_pre.entities.items["device_tracker.aruba_alice_phone_dup"].unique_id == "aa:bb:cc:11:22:33"

    dt_entities: list[ArubaClientScannerEntity] = []
    await async_setup_dt(hass, entry, _collect(dt_entities))  # type: ignore[arg-type]
    dt_by_eid = {e.entity_id: e for e in dt_entities}
    restored_bare = dt_by_eid["device_tracker.aruba_bare_away_phone"]
    assert restored_bare.unique_id == "cluster_init_aa:bb:cc:77:88:99"
    assert restored_bare.is_connected is False
    assert restored_bare.state == "not_home"
    assert restored_bare.available is True
    assert restored_bare.hostname == "Bare-Away-Phone"

    dev_reg = dr.async_get(hass)
    hub_dev = dev_reg.async_get_device(identifiers={(DOMAIN, "hub_cluster_init")})
    assert hub_dev is not None
    assert await async_remove_config_entry_device(hass, entry, hub_dev) is False  # type: ignore[arg-type]

    active_ap_dev = dev_reg.async_get_or_create(
        config_entry_id="cluster_init",
        identifiers={(DOMAIN, "ap_cluster_init_SN00000001")},
        name="Aruba AP-Lobby",
    )
    assert await async_remove_config_entry_device(hass, entry, active_ap_dev) is False  # type: ignore[arg-type]

    active_client_dev = dev_reg.async_get_or_create(
        config_entry_id="cluster_init",
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:11:22:33")},
        name="Alice-Phone",
    )
    assert await async_remove_config_entry_device(hass, entry, active_client_dev) is False  # type: ignore[arg-type]

    stale_client_dev = dev_reg.async_get_or_create(
        config_entry_id="cluster_init",
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:00:00:01")},
        name="Old-Phone",
    )
    assert await async_remove_config_entry_device(hass, entry, stale_client_dev) is True  # type: ignore[arg-type]

    # Binary sensor & roaming sensor assertions
    bin_entities: list[Any] = []
    await async_setup_binary_sensor(hass, entry, _collect(bin_entities))  # type: ignore[arg-type]
    assert {b.entity_id for b in bin_entities} == {
        "binary_sensor.aruba_maincluster_guests_present",
        "binary_sensor.aruba_ap_lobby_online",
        "binary_sensor.aruba_ap_lab_desk_online",
        "binary_sensor.aruba_ap_floor2_online",
        "binary_sensor.aruba_ap_lobby_conductor",
        "binary_sensor.aruba_ap_lab_desk_conductor",
        "binary_sensor.aruba_ap_floor2_conductor",
    }
    assert all(b.is_on is True for b in bin_entities if isinstance(b, ArubaApOnlineBinarySensor))
    assert any(isinstance(b, ArubaApConductorBinarySensor) and b.is_on is True for b in bin_entities)

    sensors: list[Any] = []
    await async_setup_sensor(hass, entry, _collect(sensors))  # type: ignore[arg-type]
    ap_roam = [s for s in sensors if isinstance(s, ArubaClientAccessPointSensor)]
    ssid_roam = [s for s in sensors if isinstance(s, ArubaClientSsidSensor)]
    assert any(s.entity_id == "sensor.aruba_alice_phone_access_point" and s.native_value == "AP-Lab Desk" for s in ap_roam)
    assert any(s.entity_id == "sensor.aruba_alice_phone_ssid" and s.native_value == "CorpWiFi" for s in ssid_roam)

    assert await async_unload_entry(hass, entry) is True  # type: ignore[arg-type]
    for cb in entry.unload_callbacks:
        res = cb()
        if hasattr(res, "__await__"):
            await res
    assert closed is True

    # confirm_enable_rest: read-only CLI rejection + successful SSH allow-rest-api enablement
    flow = ArubaInstantConfigFlow()
    flow.hass = hass

    async def fail_503(_self: Any, _node: dict[str, Any]) -> tuple[Any, str]:
        raise ArubaRestApiDisabledError("disabled", host="192.0.2.10")

    monkeypatch.setattr(ArubaInstantConfigFlow, "_async_probe_node", fail_503)
    res_confirm = await flow.async_step_cluster(
        {
            CONF_HOST: "192.0.2.10",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "pw",
            CONF_TRANSPORT: TRANSPORT_AUTO,
            "advanced": {},
        }
    )
    assert res_confirm["step_id"] == "confirm_enable_rest"

    async def raise_readonly(_self: Any) -> None:
        raise ArubaReadOnlyCliError("read-only CLI")

    async def noop_close(_self: Any) -> None:
        return None

    monkeypatch.setattr(
        "custom_components.aruba_instant.adapters.ssh_client.ArubaSshClient.async_enable_rest_api",
        raise_readonly,
    )
    monkeypatch.setattr(
        "custom_components.aruba_instant.adapters.ssh_client.ArubaSshClient.async_close",
        noop_close,
    )
    monkeypatch.setattr(
        "custom_components.aruba_instant.adapters.rest_client.ArubaRestClient.async_close",
        noop_close,
    )
    res_ro = await flow.async_step_confirm_enable_rest({CONF_CONFIRM_ACTION: CONFIRM_ENABLE_REST})
    assert res_ro["step_id"] == "confirm_enable_rest"
    assert res_ro["errors"]["base"] == "rest_enable_failed"

    async def ok_enable(_self: Any) -> None:
        return None

    async def ok_rest_fetch(_self: Any) -> Any:
        return snap

    monkeypatch.setattr(
        "custom_components.aruba_instant.adapters.ssh_client.ArubaSshClient.async_enable_rest_api",
        ok_enable,
    )
    monkeypatch.setattr(
        "custom_components.aruba_instant.adapters.rest_client.ArubaRestClient.async_fetch_snapshot",
        ok_rest_fetch,
    )
    res_ok = await flow.async_step_confirm_enable_rest({CONF_CONFIRM_ACTION: CONFIRM_ENABLE_REST})
    assert res_ok["step_id"] == "filters"
    assert flow._validated_nodes[0][CONF_TRANSPORT] == TRANSPORT_REST

    # Multi-AP add_ap and edit_ap_details reconfigure paths
    async def ok_probe(_self: Any, _node: dict[str, Any]) -> tuple[Any, str]:
        return snap, TRANSPORT_SSH

    monkeypatch.setattr(ArubaInstantConfigFlow, "_async_probe_node", ok_probe)
    multi_entry = ConfigEntry(
        entry_id="multi_rc",
        data={
            CONF_TOPOLOGY_MODE: TOPOLOGY_MULTI_AP,
            CONF_SITE_NAME: "Office",
            CONF_NODES: [
                {
                    CONF_HOST: "192.0.2.11",
                    CONF_USERNAME: "admin",
                    CONF_PASSWORD: "pw1",
                    CONF_TRANSPORT: TRANSPORT_SSH,
                    "ap_id": "SN00000001",
                    "name": "AP-Lobby",
                }
            ],
        },
        options={},
    )
    add_flow = ArubaInstantConfigFlow()
    add_flow.hass = hass
    add_flow.context = {"reconfigure_entry": multi_entry}
    add_done = await add_flow.async_step_add_ap(
        {
            CONF_HOST: "192.0.2.12",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "pw2",
            CONF_TRANSPORT: TRANSPORT_AUTO,
            "advanced": {},
        }
    )
    assert add_done["type"] == "abort"
    assert len(multi_entry.data[CONF_NODES]) == 2

    edit_flow = ArubaInstantConfigFlow()
    edit_flow.hass = hass
    edit_flow.context = {"reconfigure_entry": multi_entry}
    details_form = await edit_flow.async_step_edit_ap({CONF_TARGET_HOST: "192.0.2.12"})
    assert details_form["step_id"] == "edit_ap_details"
    edit_done = await edit_flow.async_step_edit_ap_details(
        {
            CONF_HOST: "192.0.2.15",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "",
            CONF_TRANSPORT: TRANSPORT_SSH,
            "advanced": {},
        }
    )
    assert edit_done["type"] == "abort"
    assert multi_entry.data[CONF_NODES][1][CONF_HOST] == "192.0.2.15"
    assert multi_entry.data[CONF_NODES][1][CONF_PASSWORD] == "pw2"


async def test_v020_firmware_channels_write_controls_and_purge_service() -> None:
    hass = HomeAssistant()
    now = datetime(2026, 11, 24, 22, 0, tzinfo=timezone.utc)
    snap = build_snapshot(
        SHOW_SUMMARY_OUTPUT, SHOW_NETWORK_OUTPUT, SHOW_APS_OUTPUT, SHOW_CLIENTS_OUTPUT, fetched_at=now
    )
    fw_info = build_firmware_info(
        SHOW_IMAGE_VERSION_OUTPUT, SHOW_VERSION_OUTPUT, SHOW_UPGRADE_INFO_OUTPUT
    )

    class _FullMockClient:
        def __init__(self) -> None:
            self.fw_check = parse_image_check_xml(IMAGE_CHECK_ERROR_XML)
            self.rebooted: list[str] = []
            self.toggled: list[tuple[str, bool]] = []

        async def async_fetch_snapshot(self) -> Any:
            return snap

        async def async_fetch_firmware_details(self) -> tuple[Any, Any]:
            return fw_info, self.fw_check

        async def async_reboot_ap(self, ap_ip: str) -> None:
            self.rebooted.append(ap_ip)

        async def async_set_ssid_enabled(self, profile_name: str, enabled: bool) -> None:
            self.toggled.append((profile_name, enabled))

        async def async_close(self) -> None:
            return None

    client = _FullMockClient()
    entry = ConfigEntry(
        entry_id="cluster_v2",
        unique_id="cluster_192.0.2.10",
        title="Aruba MainCluster",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "MainCluster", CONF_NODES: []},
        options={
            CONF_TRACKED_SSIDS: ["CorpWiFi", "Guest WiFi"],
            CONF_CONSIDER_HOME: 180,
            CONF_ENABLE_WRITE_CONTROLS: True,
        },
    )
    hass.config_entries._entries.append(entry)

    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=client,  # type: ignore[arg-type]
        site_name="MainCluster",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    dev_reg = dr.async_get(hass)
    hub_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"hub_{entry.entry_id}")},
        name="Aruba MainCluster",
    )
    await coord.async_config_entry_first_refresh()
    entry.runtime_data = type(
        "Runtime",
        (),
        {
            "coordinator": coord,
            "client": client,
            "cluster_device_id": hub_dev.id,
            "site_name": "MainCluster",
            "topology_mode": TOPOLOGY_CLUSTER,
        },
    )()

    # 1. Binary sensors: conductor + AP hardware attributes (MAC, Serial, IP, Class)
    bs_list: list[Any] = []
    await async_setup_binary_sensor(hass, entry, _collect(bs_list))  # type: ignore[arg-type]
    bs_by_eid = {b.entity_id: b for b in bs_list}
    online_lobby = bs_by_eid["binary_sensor.aruba_ap_lobby_online"]
    assert isinstance(online_lobby, ArubaApOnlineBinarySensor)
    assert online_lobby.extra_state_attributes["mac_address"] == "02:00:00:10:00:01"
    assert online_lobby.extra_state_attributes["serial_number"] == "SN00000001"
    assert online_lobby.extra_state_attributes["ap_class"] == "Hercules"
    cond_lobby = bs_by_eid["binary_sensor.aruba_ap_lobby_conductor"]
    cond_lab = bs_by_eid["binary_sensor.aruba_ap_lab_desk_conductor"]
    assert isinstance(cond_lobby, ArubaApConductorBinarySensor)
    assert cond_lobby.is_on is True
    assert cond_lab.is_on is False

    # 2. Sensors: radio channels, AP/cluster firmware, last_reboot_cause
    sensors: list[Any] = []
    await async_setup_sensor(hass, entry, _collect(sensors))  # type: ignore[arg-type]
    s_by_eid = {s.entity_id: s for s in sensors}
    assert s_by_eid["sensor.aruba_ap_lobby_5ghz_channel"].native_value == "36E"
    assert s_by_eid["sensor.aruba_ap_lobby_2_4ghz_channel"].native_value == "1"
    assert s_by_eid["sensor.aruba_ap_lobby_6ghz_channel"].native_value == "37w"
    assert s_by_eid["sensor.aruba_ap_lobby_ip_address"].native_value == "192.0.2.11"
    ap_fw = s_by_eid["sensor.aruba_ap_lobby_firmware"]
    assert isinstance(ap_fw, ArubaApFirmwareSensor)
    assert "8.10.0.24_97188" in str(ap_fw.native_value)
    assert ap_fw.extra_state_attributes["mac_address"] == "02:00:00:10:00:01"
    cl_fw = s_by_eid["sensor.aruba_maincluster_firmware"]
    assert isinstance(cl_fw, ArubaClusterFirmwareSensor)
    assert cl_fw.extra_state_attributes["drt_version"] == "1.0_97611"
    assert "Image Upgrade Successful" in s_by_eid["sensor.aruba_ap_lobby_uptime"].extra_state_attributes["last_reboot_cause"]

    # 3. UpdateEntity 3-state contract + RELEASE_NOTES / release_summary / release-train release_url
    updates: list[Any] = []
    await async_setup_update(hass, entry, _collect(updates))  # type: ignore[arg-type]
    upd = updates[0]
    assert isinstance(upd, ArubaClusterFirmwareUpdateEntity)
    assert UpdateEntityFeature.PROGRESS in upd.supported_features
    assert UpdateEntityFeature.RELEASE_NOTES in upd.supported_features
    expected_810_url = (
        "https://arubanetworking.hpe.com/techdocs/instant-mode/oxygen/"
        "Instant%20Consolidated%20Release%20Notes%20Portal/"
        "instant-aos-8-10-x-x/instant-aos-8-10-x-x.html"
    )
    assert upd.release_url == expected_810_url
    assert _build_aruba_release_url("8.6.0.5_74000") == (
        "https://arubanetworking.hpe.com/techdocs/instant-mode/oxygen/"
        "Instant%20Consolidated%20Release%20Notes%20Portal/"
        "instant-aos-8-6-x-x/instant-aos-8-6-x-x.html"
    )
    assert _build_aruba_release_url("8.7.1.0_80000") is None
    assert _build_aruba_release_url("10.6.0.2_89001") is None
    assert _build_aruba_release_url("1.8.10.0.24") is None
    assert _build_aruba_release_url("8.11.2.2_90000") == (
        "https://arubanetworking.hpe.com/techdocs/instant-mode/oxygen/"
        "Instant%20Consolidated%20Release%20Notes%20Portal/"
        "GUID-D0F825FC-9AF1-42A6-95D8-9A628C99660F.html"
    )
    assert upd.state == "unknown"
    assert upd.release_summary is not None and len(upd.release_summary) <= 255
    assert "Installed: 8.10.0.24_97188" in upd.release_summary
    err_notes = await upd.async_release_notes()
    assert err_notes is not None and "Maintenance → Firmware" in err_notes
    assert f"[Open full HPE Aruba InstantOS release notes]({expected_810_url})" in err_notes

    client.fw_check = parse_image_check_xml(IMAGE_CHECK_SUCCESS_EMPTY_XML)
    await coord.async_refresh_firmware_now()
    assert upd.state == "off"
    ok_notes = await upd.async_release_notes()
    assert ok_notes is not None and "latest reported InstantOS build" in ok_notes

    client.fw_check = parse_image_check_xml(IMAGE_CHECK_UPDATE_XML)
    await coord.async_refresh_firmware_now()
    assert upd.state == "on"
    assert upd.release_url == expected_810_url
    assert UpdateEntityFeature.INSTALL in upd.supported_features
    assert upd.release_summary is not None and len(upd.release_summary) <= 255
    assert "Available: 8.10.0.25_98000" in upd.release_summary
    rw_notes = await upd.async_release_notes()
    assert rw_notes is not None and "automatically reboot all access points" in rw_notes
    assert "aruba_instant.upgrade_firmware" not in rw_notes

    # Read-only mode: points user to UI settings path without service jargon
    entry.options = {**entry.options, CONF_ENABLE_WRITE_CONTROLS: False}
    ro_notes = await upd.async_release_notes()
    assert ro_notes is not None
    assert "Settings → Devices &amp; Services → Aruba Instant / AOS Wi-Fi → Configure" in ro_notes
    assert "Maintenance → Firmware" in ro_notes
    assert "aruba_instant.upgrade_firmware" not in ro_notes

    # Multi-class cluster with write controls enabled: disables 1-click install cleanly
    entry.options = {**entry.options, CONF_ENABLE_WRITE_CONTROLS: True}
    from dataclasses import replace as _replace_dc

    orig_fw_info = coord._firmware_info
    coord._firmware_info = _replace_dc(
        fw_info,
        image_classes=("Hercules", "Gemini"),
        last_reboot_cause="Watchdog <reset> `test`",
    )
    coord.data = _replace_dc(coord.data, firmware_info=coord._firmware_info)
    multi_notes = await upd.async_release_notes()
    assert UpdateEntityFeature.INSTALL not in upd.supported_features
    assert multi_notes is not None and "Multiple AP hardware models detected" in multi_notes
    assert "Maintenance → Firmware" in multi_notes
    assert "Watchdog &lt;reset&gt; `test`" in multi_notes

    # chk is None (e.g. SSH mode): must NOT falsely claim cluster is up to date
    orig_fw_check = coord.data.firmware_check
    coord._firmware_info = orig_fw_info
    coord.data = _replace_dc(coord.data, firmware_info=fw_info, firmware_check=None)
    none_notes = await upd.async_release_notes()
    assert none_notes is not None and "not been reported yet" in none_notes
    assert "latest reported InstantOS build" not in none_notes

    # Same/older version with non-empty image URL must NOT expose INSTALL
    same_chk = _replace_dc(orig_fw_check, new_image_version="8.10.0.24_97188")  # type: ignore[arg-type]
    coord.data = _replace_dc(coord.data, firmware_check=same_chk)
    assert upd.state == "off"
    assert UpdateEntityFeature.INSTALL not in upd.supported_features
    with pytest.raises(Exception):
        await upd.async_install(None, False)

    coord.data = _replace_dc(coord.data, firmware_check=orig_fw_check)

    # 4. Write controls: button + switch, and auto-disable when turned off
    buttons: list[Any] = []
    switches: list[Any] = []
    await async_setup_button(hass, entry, _collect(buttons))  # type: ignore[arg-type]
    await async_setup_switch(hass, entry, _collect(switches))  # type: ignore[arg-type]
    btn_map = {b.entity_id: b for b in buttons}
    sw_map = {s.entity_id: s for s in switches}
    reboot_btn = btn_map["button.aruba_ap_lab_desk_reboot"]
    assert isinstance(reboot_btn, ArubaApRebootButton)
    await reboot_btn.async_press()
    assert client.rebooted == ["192.0.2.12"]

    guest_sw = sw_map["switch.aruba_maincluster_ssid_guest_wifi_enabled"]
    assert isinstance(guest_sw, ArubaSsidEnabledSwitch)
    await guest_sw.async_turn_off()
    assert client.toggled == [("Guest WiFi", False)]

    # Toggling enable_write_controls off disables existing button & switch registry entries
    ent_reg = er.async_get(hass)
    ent_reg.entities.items[reboot_btn.entity_id] = er.RegistryEntry(
        entity_id=reboot_btn.entity_id,
        domain="button",
        platform=DOMAIN,
        unique_id=str(reboot_btn.unique_id),
        config_entry_id=entry.entry_id,
    )
    entry.options = {**entry.options, CONF_ENABLE_WRITE_CONTROLS: False}
    coord.sync_registry_filters()
    assert ent_reg.entities.items[reboot_btn.entity_id].disabled_by == er.RegistryEntryDisabler.INTEGRATION

    # 5. Services: purge_stale_clients protects person-bound tracker & honors dry_run
    await async_setup(hass, {})
    old_seen = dt_util.utcnow() - timedelta(days=45)
    coord.last_seen["aa:bb:cc:44:55:01"] = old_seen
    coord.last_known_essid["aa:bb:cc:44:55:01"] = "Guest WiFi"
    coord.last_seen["aa:bb:cc:44:55:02"] = old_seen
    coord.last_known_essid["aa:bb:cc:44:55:02"] = "Guest WiFi"

    dev_guest = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:44:55:02")},
        name="Stale-Guest",
    )
    ent_reg.entities.items["device_tracker.aruba_person_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_person_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_aa:bb:cc:44:55:01",
        config_entry_id=entry.entry_id,
    )
    ent_reg.entities.items["device_tracker.aruba_stale_guest"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_stale_guest",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_aa:bb:cc:44:55:02",
        config_entry_id=entry.entry_id,
        device_id=dev_guest.id,
    )
    hass.states.async_set(
        "person.alex",
        "not_home",
        {"device_trackers": ["device_tracker.aruba_person_phone"]},
    )

    preview = await hass.services.async_call(
        DOMAIN,
        SERVICE_PURGE_STALE_CLIENTS,
        {"stale_days": 30, "ssid": "Guest WiFi", "dry_run": True},
        blocking=True,
        return_response=True,
    )
    assert preview["dry_run"] is True
    assert preview["purged_entities"] == ["device_tracker.aruba_stale_guest"]
    assert preview["skipped_person_entities"] == ["device_tracker.aruba_person_phone"]
    assert "device_tracker.aruba_stale_guest" in ent_reg.entities.items

    executed = await hass.services.async_call(
        DOMAIN,
        SERVICE_PURGE_STALE_CLIENTS,
        {"stale_days": 30, "ssid": "Guest WiFi", "dry_run": False},
        blocking=True,
        return_response=True,
    )
    assert executed["purged_entities"] == ["device_tracker.aruba_stale_guest"]
    assert "device_tracker.aruba_stale_guest" not in ent_reg.entities.items
    assert "device_tracker.aruba_person_phone" in ent_reg.entities.items
    assert dev_guest.id not in dev_reg.devices

    # Shared device with another integration's remaining entity must NOT be deleted
    shared_dev = dev_reg.async_get_or_create(
        config_entry_id="other_integration",
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:44:55:03")},
        name="Shared-Phone",
    )
    ent_reg.entities.items["device_tracker.other_shared_phone"] = er.RegistryEntry(
        entity_id="device_tracker.other_shared_phone",
        domain="device_tracker",
        platform="other",
        unique_id="other_1",
        config_entry_id="other_integration",
        device_id=shared_dev.id,
    )
    ent_reg.entities.items["device_tracker.aruba_shared_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_shared_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_aa:bb:cc:44:55:03",
        config_entry_id=entry.entry_id,
        device_id=shared_dev.id,
    )
    coord.last_seen["aa:bb:cc:44:55:03"] = old_seen
    shared_res = await hass.services.async_call(
        DOMAIN,
        SERVICE_PURGE_STALE_CLIENTS,
        {"stale_days": 30, "dry_run": False},
        blocking=True,
        return_response=True,
    )
    assert "device_tracker.aruba_shared_phone" in shared_res["purged_entities"]
    assert shared_dev.id in dev_reg.devices

    # Offline AP lifecycle: keep offline AP with IP when still in allowlist, remove device when dropped
    from dataclasses import replace

    ap_lab_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"ap_{entry.entry_id}_SN00000002")},
        name="Aruba AP-Lab Desk",
    )
    ap_branch_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"ap_{entry.entry_id}_SN00000003")},
        name="Aruba AP-Branch",
    )
    assert "SN00000002" in coord.known_aps
    two_ap_snap = replace(snap, access_points=[ap for ap in snap.access_points if ap.stable_id == "SN00000001"])
    fw_allow_lab = replace(fw_info, allowed_ap_macs=("02:00:00:10:00:01", "02:00:00:10:00:02"))
    async def _next_snap() -> Any:
        return two_ap_snap

    async def _next_fw() -> tuple[Any, Any]:
        return (fw_allow_lab, client.fw_check)

    client.async_fetch_snapshot = _next_snap  # type: ignore[method-assign]
    client.async_fetch_firmware_details = _next_fw  # type: ignore[method-assign]
    await coord.async_refresh()
    aps_after = {ap.stable_id: ap for ap in coord.data.access_points}
    assert aps_after["SN00000002"].online is False
    assert aps_after["SN00000002"].ip_address == "192.0.2.12"
    assert s_by_eid["sensor.aruba_ap_lab_desk_ip_address"].available is True
    assert s_by_eid["sensor.aruba_ap_lab_desk_ip_address"].native_value == "192.0.2.12"
    assert s_by_eid["sensor.aruba_ap_lab_desk_clients"].available is False
    assert "SN00000003" not in aps_after
    assert ap_lab_dev.id in dev_reg.devices
    assert ap_branch_dev.id not in dev_reg.devices

    # User-triggered deletion of offline AP device immediately prunes known_aps
    assert await async_remove_config_entry_device(hass, entry, ap_lab_dev) is True
    assert "SN00000002" not in coord.known_aps

    # Entry removal cleans up .storage client & peer store
    store_key = f"{DOMAIN}.{entry.entry_id}.clients"
    assert store_key in hass.data.get("_stores", {})
    await async_remove_entry(hass, entry)
    assert store_key not in hass.data.get("_stores", {})

    # VC VIP unreachable Repairs issue lifecycle: create at >= 2 failures, clear when recovered
    class _VipWarningClient:
        active_host = "192.0.2.11"

        def __init__(self) -> None:
            self.vip_failures = 0

        def get_vc_vip_failure_count(self, vc_ip: str) -> int:
            return self.vip_failures if vc_ip == "192.0.2.10" else 0

        async def async_fetch_snapshot(self) -> Any:
            return snap

        async def async_close(self) -> None:
            return None

    vip_client = _VipWarningClient()
    vip_entry = ConfigEntry(
        entry_id="cluster_vip_warn",
        unique_id="cluster_192.0.2.12",
        title="Aruba MainCluster",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "MainCluster", CONF_NODES: []},
        options={CONF_TRACKED_SSIDS: ["CorpWiFi"]},
    )
    vip_coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=vip_entry,
        client=vip_client,  # type: ignore[arg-type]
        site_name="MainCluster",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    issue_key = (DOMAIN, f"vc_vip_unreachable_{vip_entry.entry_id}")
    vip_client.vip_failures = 1
    await vip_coord.async_refresh()
    assert issue_key not in hass.data.get("_issues", {})

    vip_client.vip_failures = 2
    await vip_coord.async_refresh()
    issue = hass.data.get("_issues", {}).get(issue_key)
    assert issue is not None
    assert issue["translation_key"] == "vc_vip_unreachable"
    assert issue["translation_placeholders"]["vc_ip"] == "192.0.2.10"
    assert issue["translation_placeholders"]["conductor_ip"] == "192.0.2.11"

    vip_client.vip_failures = 0
    await vip_coord.async_refresh()
    assert issue_key not in hass.data.get("_issues", {})


async def test_v040_telemetry_tiers_guest_qr_password_rotation_and_uplink_repairs() -> None:
    """Verify v0.4.0 3-tier Recorder telemetry, Guest Wi-Fi QR image, password rotation, and cable Repairs."""
    from dataclasses import replace
    from io import BytesIO
    from homeassistant.components.sensor import SensorStateClass
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from custom_components.aruba_instant.coordinator import ArubaRuntimeData
    from custom_components.aruba_instant.engine.parsers import (
        build_snapshot,
        parse_ap_stats,
        parse_global_stats,
        parse_interface_counters,
        parse_ssid_security_configs,
    )
    from tests.fixtures.aruba_8_10_samples import (
        SHOW_APS_OUTPUT,
        SHOW_CLIENTS_OUTPUT,
        SHOW_INTERFACE_COUNTERS_DEGRADED_OUTPUT,
        SHOW_INTERFACE_COUNTERS_GIGABIT_OUTPUT,
        SHOW_NETWORK_OUTPUT,
        SHOW_RUNNING_CONFIG_NO_ENCRYPT_OUTPUT,
        SHOW_STATS_AP_OUTPUT,
        SHOW_STATS_GLOBAL_OUTPUT,
        SHOW_SUMMARY_OUTPUT,
    )

    hass = HomeAssistant()
    await async_setup(hass, {})
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    class _V040Client:
        def __init__(self) -> None:
            self.guest_pw = "guest-demo-2026"
            self.guest_active = True
            self.lab_degraded = True
            self.lobby_noise_5g = -92
            self.set_pw_calls: list[tuple[str, str]] = []

        async def async_fetch_snapshot(self) -> Any:
            base = build_snapshot(
                SHOW_SUMMARY_OUTPUT,
                SHOW_NETWORK_OUTPUT,
                SHOW_APS_OUTPUT,
                SHOW_CLIENTS_OUTPUT,
                fetched_at=now,
            )
            nets = [
                replace(n, active=self.guest_active, status="Enabled" if self.guest_active else "Disabled")
                if n.profile_name == "Guest WiFi"
                else n
                for n in base.networks
            ]
            aps = [
                replace(a, radio_5ghz_noise_dbm=self.lobby_noise_5g)
                if a.ip_address == "192.0.2.11"
                else a
                for a in base.access_points
            ]
            return replace(base, networks=nets, access_points=aps)

        async def async_fetch_telemetry_stats(self, ap_ips: Any) -> tuple[Any, dict[str, Any]]:
            c_stats = parse_global_stats(SHOW_STATS_GLOBAL_OUTPUT)
            st11 = parse_ap_stats(SHOW_STATS_AP_OUTPUT, ip_address="192.0.2.11")
            assert st11 is not None
            return (c_stats, {"192.0.2.11": st11})

        async def async_fetch_interface_and_wlan_details(
            self, ap_ips: Any, preferred_ports: Any = None
        ) -> tuple[dict[str, Any], tuple[Any, ...]]:
            if_gig = parse_interface_counters(SHOW_INTERFACE_COUNTERS_GIGABIT_OUTPUT)
            if_lab = parse_interface_counters(
                SHOW_INTERFACE_COUNTERS_DEGRADED_OUTPUT
                if self.lab_degraded
                else SHOW_INTERFACE_COUNTERS_GIGABIT_OUTPUT
            )
            cfg_raw = SHOW_RUNNING_CONFIG_NO_ENCRYPT_OUTPUT.replace(
                "guest-demo-2026", self.guest_pw
            )
            return (
                {"192.0.2.11": if_gig, "192.0.2.12": if_lab},
                parse_ssid_security_configs(cfg_raw),
            )

        async def async_set_ssid_password(self, profile_name: str, passphrase: str) -> None:
            self.set_pw_calls.append((profile_name, passphrase))
            if profile_name == "Guest WiFi":
                self.guest_pw = passphrase

        async def async_close(self) -> None:
            return None

    client = _V040Client()
    entry = ConfigEntry(
        entry_id="v040_entry",
        unique_id="cluster_192.0.2.10",
        title="Aruba MainCluster",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "MainCluster", CONF_NODES: []},
        options={
            CONF_TRACKED_SSIDS: ["CorpWiFi"],
            CONF_ENABLE_WRITE_CONTROLS: True,
            CONF_SHOW_GUEST_PASSWORD: False,
            CONF_QR_SSIDS: [],
        },
    )
    hass.config_entries._entries.append(entry)
    dev_reg = dr.async_get(hass)
    hub_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"hub_{entry.entry_id}")},
        name="Aruba MainCluster",
    )
    coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=client,  # type: ignore[arg-type]
        site_name="MainCluster",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    await coord.async_config_entry_first_refresh()
    entry.runtime_data = ArubaRuntimeData(
        coordinator=coord,
        client=client,  # type: ignore[arg-type]
        cluster_device_id=hub_dev.id,
        site_name="MainCluster",
        topology_mode=TOPOLOGY_CLUSTER,
    )

    # 1. Degraded Ethernet Uplink Repairs warning created ONLY for 100 Mbit/s half-duplex AP-Lab Desk
    issues = hass.data.get("_issues", {})
    lab_issue_key = (DOMAIN, f"ap_uplink_degraded_{entry.entry_id}_SN00000002")
    lobby_issue_key = (DOMAIN, f"ap_uplink_degraded_{entry.entry_id}_SN00000001")
    assert lab_issue_key in issues
    assert lobby_issue_key not in issues
    assert issues[lab_issue_key]["translation_key"] == "ap_uplink_degraded"
    assert issues[lab_issue_key]["translation_placeholders"]["speed"] == "100 Mbit/s"
    assert issues[lab_issue_key]["translation_placeholders"]["duplex"] == "half"

    # 2. Set up sensors, images, and buttons; verify aruba_* entity IDs and 3-tier Recorder rules
    sensors: list[Any] = []
    images: list[Any] = []
    buttons: list[Any] = []
    await async_setup_sensor(hass, entry, _collect(sensors))
    await async_setup_image(hass, entry, _collect(images))
    await async_setup_button(hass, entry, _collect(buttons))

    for ent in (*sensors, *images, *buttons):
        assert ent.entity_id is not None and ent.entity_id.split(".", 1)[1].startswith("aruba_")

    s_by_id = {s.entity_id: s for s in sensors}
    # Tier 1 statistics sensors
    tp_out = s_by_id["sensor.aruba_maincluster_throughput_out"]
    assert tp_out.native_value == 12.5
    assert getattr(tp_out, "_attr_state_class", None) == SensorStateClass.MEASUREMENT
    assert {"throughput_bps", "frames_fps"} <= tp_out._Entity__combined_unrecorded_attributes
    assert tp_out.extra_state_attributes == {"throughput_bps": 12_500_000, "frames_fps": 420}

    assert s_by_id["sensor.aruba_ap_lobby_cpu_utilization"].native_value == 14
    assert s_by_id["sensor.aruba_ap_lobby_memory_free"].native_value == 248
    rx_tot = s_by_id["sensor.aruba_ap_lobby_rx_total"]
    assert rx_tot.native_value == 7.41
    assert getattr(rx_tot, "_attr_state_class", None) == SensorStateClass.TOTAL_INCREASING

    # Tier 2 state-change sensors & Tier 3 unrecorded live attributes
    up_lab = s_by_id["sensor.aruba_ap_lab_desk_uplink_speed"]
    assert up_lab.native_value == 100
    assert getattr(up_lab, "_attr_state_class", None) is None
    assert {"uplink_port", "duplex", "rx_crc_errors"} <= up_lab._Entity__combined_unrecorded_attributes
    assert up_lab.extra_state_attributes == {
        "uplink_port": "eth0",
        "duplex": "half",
        "rx_crc_errors": 17,
    }
    assert s_by_id["sensor.aruba_ap_lobby_5ghz_tx_power"].native_value == 18
    assert s_by_id["sensor.aruba_ap_lobby_6ghz_tx_power"].native_value == 15
    assert "sensor.aruba_ap_lab_desk_6ghz_tx_power" not in s_by_id
    assert s_by_id["sensor.aruba_ap_lobby_interfering_aps"].native_value == 4
    assert s_by_id["sensor.aruba_ap_lobby_interfering_aps"].extra_state_attributes == {"rogue_aps": 1}

    # Noise floor 2 dB deadband suppression (-92 -> -91 suppressed, -92 -> -94 updates)
    nf_5g = s_by_id["sensor.aruba_ap_lobby_5ghz_noise_floor"]
    assert nf_5g.native_value == -92
    client.lobby_noise_5g = -91
    await coord.async_refresh()
    assert nf_5g.native_value == -92
    client.lobby_noise_5g = -94
    await coord.async_refresh()
    assert nf_5g.native_value == -94

    # 3. Guest Wi-Fi QR ImageEntity: all SSIDs registered, ONLY Guest WiFi enabled by default
    assert len(images) == 4
    enabled_imgs = [
        img for img in images if getattr(img, "_attr_entity_registry_enabled_default", True)
    ]
    disabled_imgs = [
        img for img in images if not getattr(img, "_attr_entity_registry_enabled_default", True)
    ]
    assert [img.entity_id for img in enabled_imgs] == [
        "image.aruba_maincluster_ssid_guest_wifi_qr_code"
    ]
    assert len(disabled_imgs) == 3
    qr_ent = enabled_imgs[0]
    assert isinstance(qr_ent, ArubaGuestWifiQrImage)
    assert "password" in qr_ent._Entity__combined_unrecorded_attributes
    assert qr_ent.available is True
    assert "password" not in qr_ent.extra_state_attributes
    png_no_pw = await qr_ent.async_image()
    assert png_no_pw is not None
    ts_before = qr_ent.image_last_updated
    assert ts_before is not None

    # Turn on show_guest_password=True -> password attribute appears & captioned PNG height grows
    entry.options[CONF_SHOW_GUEST_PASSWORD] = True
    qr_ent._handle_coordinator_update()
    assert qr_ent.extra_state_attributes["password"] == "guest-demo-2026"
    png_with_pw = await qr_ent.async_image()
    assert png_with_pw is not None
    with Image.open(BytesIO(png_no_pw)) as im1, Image.open(BytesIO(png_with_pw)) as im2:
        assert im2.height > im1.height

    # Disabling Guest Wi-Fi hides QR image (unavailable) and drops password attribute immediately
    client.guest_active = False
    await coord.async_refresh()
    assert qr_ent.available is False
    assert await qr_ent.async_image() is None
    assert "password" not in qr_ent.extra_state_attributes
    client.guest_active = True
    await coord.async_refresh()
    assert qr_ent.available is True

    # 4. Regenerate Guest Password button & set_ssid_password service safety checks
    regen_btns = [b for b in buttons if isinstance(b, ArubaGuestPasswordRegenerateButton)]
    assert [b.entity_id for b in regen_btns] == [
        "button.aruba_maincluster_ssid_guest_wifi_regenerate_password"
    ]
    regen_btn = regen_btns[0]
    await regen_btn.async_press()
    assert len(client.set_pw_calls) == 1
    rotated_pw = client.set_pw_calls[-1][1]
    assert qr_ent.extra_state_attributes["password"] == rotated_pw

    # Non-guest SSID CorpWiFi rejected by default unless allow_non_guest=True
    with pytest.raises(ServiceValidationError) as exc_non_guest:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_SSID_PASSWORD,
            {"config_entry_id": entry.entry_id, "ssid": "CorpWiFi", "password": "corp-new-password"},
        )
    assert exc_non_guest.value.translation_key == "guest_only_password_rotation"

    # Invalid short WPA password rejected cleanly
    with pytest.raises(ServiceValidationError) as exc_bad_pw:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_SSID_PASSWORD,
            {"config_entry_id": entry.entry_id, "ssid": "Guest WiFi", "password": "short"},
        )
    assert exc_bad_pw.value.translation_key == "invalid_wpa_password"

    # Valid Guest password update via service
    await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_SSID_PASSWORD,
        {"config_entry_id": entry.entry_id, "ssid": "Guest WiFi", "password": "welcome-guests-26"},
    )
    assert client.guest_pw == "welcome-guests-26"
    assert qr_ent.extra_state_attributes["password"] == "welcome-guests-26"

    # Write controls off -> sync_registry_filters disables regenerate button and service rejects
    ent_reg = er.async_get(hass)
    ent_reg.entities.items[regen_btn.entity_id] = er.RegistryEntry(
        entity_id=regen_btn.entity_id,
        domain="button",
        platform=DOMAIN,
        unique_id=regen_btn.unique_id or "",
        config_entry_id=entry.entry_id,
    )
    entry.options[CONF_ENABLE_WRITE_CONTROLS] = False
    coord.sync_registry_filters()
    assert (
        ent_reg.entities.items[regen_btn.entity_id].disabled_by
        == er.RegistryEntryDisabler.INTEGRATION
    )

    # Opt-in QR SSID registry sync: adding to qr_ssids enables an integration-disabled entity,
    # while manually enabled non-guest QR entities stay enabled across reload/sync.
    iot_qr_eid = "image.aruba_maincluster_ssid_iotwifi_qr_code"
    ent_reg.entities.items[iot_qr_eid] = er.RegistryEntry(
        entity_id=iot_qr_eid,
        domain="image",
        platform=DOMAIN,
        unique_id=f"{entry.entry_id}_ssid_IoTWiFi_qr",
        config_entry_id=entry.entry_id,
        disabled_by=er.RegistryEntryDisabler.INTEGRATION,
    )
    entry.options[CONF_QR_SSIDS] = ["IoTWiFi"]
    coord.sync_registry_filters()
    assert ent_reg.entities.items[iot_qr_eid].disabled_by is None
    # User cleared qr_ssids (or manually enabled a non-guest QR): must NOT be forcibly re-disabled
    entry.options[CONF_QR_SSIDS] = []
    coord.sync_registry_filters()
    assert ent_reg.entities.items[iot_qr_eid].disabled_by is None
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_SSID_PASSWORD,
            {"config_entry_id": entry.entry_id, "ssid": "Guest WiFi"},
        )
    with pytest.raises(HomeAssistantError):
        await regen_btn.async_press()

    # 5. Cable recovery clears Repairs warning, and diagnostics redacts all WLAN passphrases
    client.lab_degraded = False
    await coord.async_refresh_wlan_details_now()
    assert lab_issue_key not in hass.data.get("_issues", {})

    # Seed excluded guest MACs and client_traffic with sensitive MAC / AP name / datetime
    from custom_components.aruba_instant.const import CONF_GUEST_PRESENCE_EXCLUDED_MACS
    from custom_components.aruba_instant.engine.client_traffic import (
        ClientTrafficRate,
        ClientTrafficSnapshot,
    )

    entry.options[CONF_GUEST_PRESENCE_EXCLUDED_MACS] = "02:00:00:de:ad:be"
    coord.data = type(coord.data)(
        **{
            **coord.data.__dict__,
            "client_traffic": ClientTrafficSnapshot(
                clients_by_mac={
                    "aa:bb:cc:fe:ed:01": ClientTrafficRate(
                        mac="aa:bb:cc:fe:ed:01", essid="CorpWiFi", rx_kbps=12.3, tx_kbps=4.5
                    )
                },
                collected_at=datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc),
                failed_aps=("AP-Secret-Hallway",),
            ),
        }
    )
    diag = await async_get_config_entry_diagnostics(hass, entry)
    diag_str = json.dumps(diag)
    assert "welcome-guests-26" not in diag_str
    assert "corp-top-secret-psk" not in diag_str
    assert "02:00:00:de:ad:be" not in diag_str
    assert "aa:bb:cc:fe:ed:01" not in diag_str
    assert "AP-Secret-Hallway" not in diag_str
    assert diag["snapshot"]["client_traffic"]["client_count"] == 1
    assert diag["snapshot"]["client_traffic"]["failed_ap_count"] == 1
    assert diag["snapshot"]["ssid_configs"] == "**REDACTED**"

    # Re-trigger degraded uplink and verify async_unload_entry cleans up Repairs issue
    client.lab_degraded = True
    await coord.async_refresh_wlan_details_now()
    assert lab_issue_key in hass.data.get("_issues", {})
    await async_unload_entry(hass, entry)
    assert lab_issue_key not in hass.data.get("_issues", {})


async def test_v040_frontend_static_registration_and_lovelace_cards_runtime() -> None:
    """Verify idempotent static JS registration and exercise all 4 Lovelace cards in Node 20."""
    import shutil
    import subprocess
    from homeassistant.core import HomeAssistant
    from custom_components.aruba_instant.const import FRONTEND_CARDS_URL_PATH, FRONTEND_I18N_URL_PATH
    from custom_components.aruba_instant.frontend import async_register_frontend

    hass = HomeAssistant()
    url1 = await async_register_frontend(hass)
    assert url1 is not None
    assert url1.startswith(f"{FRONTEND_CARDS_URL_PATH}?v=")
    assert len(hass.http.static_paths) == 2
    assert hass.http.static_paths[0].url_path == FRONTEND_CARDS_URL_PATH
    assert hass.http.static_paths[0].cache_headers is True
    assert hass.http.static_paths[1].url_path == FRONTEND_I18N_URL_PATH
    assert hass.http.static_paths[1].cache_headers is True
    assert url1 in hass.data["frontend_extra_module_url"]

    # Calling a second time (e.g. entry reload or 2nd hub) must be idempotent and not duplicate route
    url2 = await async_register_frontend(hass)
    assert url2 == url1
    assert len(hass.http.static_paths) == 2

    # Concurrent callers (asyncio.gather across async_setup + multiple entries) must serialize via lock
    import asyncio
    hass_race = HomeAssistant()
    r1, r2, r3 = await asyncio.gather(
        async_register_frontend(hass_race),
        async_register_frontend(hass_race),
        async_register_frontend(hass_race),
    )
    assert r1 == r2 == r3 == url1
    assert len(hass_race.http.static_paths) == 2

    # Staged startup: http ready before frontend initializes DATA_EXTRA_MODULE_URL
    hass_staged = HomeAssistant()
    hass_staged.data.clear()
    hass_staged.config.components = {"http"}
    staged_url1 = await async_register_frontend(hass_staged)
    assert staged_url1 == url1
    assert len(hass_staged.http.static_paths) == 2
    assert "frontend_extra_module_url" not in hass_staged.data
    # Now frontend finishes setup; next call registers extra JS URL without re-registering static route
    hass_staged.config.components.add("frontend")
    hass_staged.data["frontend_extra_module_url"] = set()
    staged_url2 = await async_register_frontend(hass_staged)
    assert staged_url2 == url1
    assert len(hass_staged.http.static_paths) == 2
    assert url1 in hass_staged.data["frontend_extra_module_url"]

    # Headless HA without http/frontend degrades cleanly without error
    headless = HomeAssistant()
    headless.http = None  # type: ignore[assignment]
    headless.data.clear()
    headless.config.components = set()
    assert await async_register_frontend(headless) is None

    js_bundle = INTEGRATION_DIR / "frontend" / "aruba-cards.js"
    assert js_bundle.is_file()
    js_text = js_bundle.read_text(encoding="utf-8")
    assert js_text.startswith(
        "// Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)\n"
        "// SPDX-License-Identifier: Apache-2.0\n"
    )

    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js not installed in environment")

    harness = r"""
const fs = require("fs");

class FakeElement {
  constructor(tag = "div") {
    this.tagName = String(tag).toUpperCase();
    this.shadowRoot = null;
    this._dom = null;
    this.style = {};
    this.attributes = {};
    this.listeners = {};
    this.value = "";
    this.checked = false;
    this.type = "password";
    this.disabled = false;
    this.placeholder = "";
    this.textContent = "";
    this.style = {};
    this.children = [];
  }
  prepend(el) {
    this.children.unshift(el);
    if (el && el.id && this._dom) this._dom.byId.set(el.id, el);
  }
  _ensureDom() {
    if (!this._dom) this._dom = new FakeShadowRoot(this);
    return this._dom;
  }
  attachShadow() {
    this.shadowRoot = new FakeShadowRoot(this);
    return this.shadowRoot;
  }
  set innerHTML(val) { this._ensureDom().innerHTML = val; }
  get innerHTML() { return this._dom ? this._dom.innerHTML : ""; }
  getElementById(id) { return this._dom ? this._dom.getElementById(id) : null; }
  querySelector(sel) { return this._dom ? this._dom.querySelector(sel) : null; }
  querySelectorAll(sel) { return this._dom ? this._dom.querySelectorAll(sel) : []; }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] ?? null; }
  addEventListener(ev, fn) {
    (this.listeners[ev] = this.listeners[ev] || []).push(fn);
  }
  dispatchEvent(ev) {
    for (const fn of (this.listeners[ev.type] || [])) fn(ev);
    return true;
  }
}

class FakeShadowRoot {
  constructor(host) {
    this.host = host;
    this._html = "";
    this.byId = new Map();
    this.rows = [];
    this.wrap = null;
    this.exclBtns = [];
    this.restBtns = [];
  }
  set innerHTML(val) {
    this._html = String(val);
    this.byId.clear();
    this.rows = [];
    this.wrap = null;
    this.exclBtns = [];
    this.restBtns = [];
    if (this._html.includes('class="ed-wrap"')) {
      this.wrap = new FakeElement("div");
      this.wrap._dom = this;
    }
    const idRe = /<([a-z0-9-]+)[^>]*\bid="([^"]+)"[^>]*>/gi;
    let m;
    while ((m = idRe.exec(this._html)) !== null) {
      const el = new FakeElement(m[1]);
      this.byId.set(m[2], el);
    }
    const rowRe = /class="ap-row[^"]*"\s+data-eid="([^"]*)"/gi;
    while ((m = rowRe.exec(this._html)) !== null) {
      const r = new FakeElement("div");
      r.setAttribute("data-eid", m[1]);
      this.rows.push(r);
    }
    const exclRe = /data-excl-mac="([^"]+)"\s+data-excl-name="([^"]*)"/gi;
    while ((m = exclRe.exec(this._html)) !== null) {
      const b = new FakeElement("button");
      b.setAttribute("data-excl-mac", m[1]);
      b.setAttribute("data-excl-name", m[2]);
      this.exclBtns.push(b);
    }
    const restRe = /data-rest-mac="([^"]+)"\s+data-rest-name="([^"]*)"/gi;
    while ((m = restRe.exec(this._html)) !== null) {
      const b = new FakeElement("button");
      b.setAttribute("data-rest-mac", m[1]);
      b.setAttribute("data-rest-name", m[2]);
      this.restBtns.push(b);
    }
  }
  get innerHTML() { return this._html; }
  getElementById(id) {
    if (this.byId.has(id)) return this.byId.get(id);
    for (const child of this.byId.values()) {
      const nested = child.getElementById(id);
      if (nested) return nested;
    }
    return null;
  }
  querySelector(sel) {
    if (sel.startsWith("#")) return this.getElementById(sel.slice(1));
    if (sel === ".ed-wrap") return this.wrap;
    return null;
  }
  querySelectorAll(sel) {
    if (sel.startsWith(".ap-row")) return this.rows;
    if (sel === "button[data-excl-mac]") return this.exclBtns;
    if (sel === "button[data-rest-mac]") return this.restBtns;
    return [];
  }
}

const registry = new Map();
global.HTMLElement = FakeElement;
global.CustomEvent = class CustomEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail;
    this.bubbles = Boolean(init.bubbles);
    this.composed = Boolean(init.composed);
  }
};
global.window = { customCards: [] };
global.document = {
  createElement: (tag) => {
    const Cls = registry.get(tag);
    return Cls ? new Cls() : new FakeElement(tag);
  },
};
global.customElements = {
  get: (tag) => registry.get(tag),
  define: (tag, cls) => registry.set(tag, cls),
};

const path = require("path");
const i18nDir = path.join(path.dirname(process.argv[1]), "i18n");
global.fetch = async (url) => {
  const m = String(url).match(/\/([a-z]{2})\.json(?:\?.*)?$/);
  if (!m) return { ok: false, status: 404 };
  const fp = path.join(i18nDir, `${m[1]}.json`);
  if (!fs.existsSync(fp)) return { ok: false, status: 404 };
  return { ok: true, json: async () => JSON.parse(fs.readFileSync(fp, "utf8")) };
};

const code = fs.readFileSync(process.argv[1], "utf8");
require("vm").runInThisContext(code + "\nglobal.__TEST_EN_FALLBACK = EN_FALLBACK; global.__TEST_RESOLVE_LANG = resolveLang; global.__TEST_I18N_LISTENERS = I18N_LISTENERS;\n");

// 1. Verify customCards catalog (no "custom:" prefix in window.customCards)
const cardTypes = window.customCards.map((c) => c.type);
const expected = [
  "aruba-cluster-card",
  "aruba-ap-card",
  "aruba-qr-code-card",
  "aruba-guest-control-card",
  "aruba-clients-card",
  "aruba-bandwidth-card",
];
if (JSON.stringify(cardTypes) !== JSON.stringify(expected)) {
  throw new Error("Unexpected customCards: " + JSON.stringify(cardTypes));
}

// 2. Verify EN_FALLBACK matches frontend/i18n/en.json and all keys are used in aruba-cards.js
const enFallback = global.__TEST_EN_FALLBACK;
const enJson = JSON.parse(fs.readFileSync(path.join(i18nDir, "en.json"), "utf8"));
const enKeys = Object.keys(enFallback).sort();
const enJsonKeys = Object.keys(enJson).sort();
if (JSON.stringify(enKeys) !== JSON.stringify(enJsonKeys)) {
  throw new Error("EN_FALLBACK key mismatch vs frontend/i18n/en.json");
}
for (const key of enKeys) {
  if (enFallback[key] !== enJson[key]) {
    throw new Error(`EN_FALLBACK value drift vs en.json for ${key}: ${enFallback[key]} !== ${enJson[key]}`);
  }
}
for (const key of enKeys) {
  if (!code.includes(`"${key}"`)) {
    throw new Error(`Unused I18N key in aruba-cards.js: ${key}`);
  }
}
if (global.__TEST_RESOLVE_LANG({ language: "../../etc/passwd" }) !== "en") {
  throw new Error("resolveLang failed path traversal guard");
}
if (global.__TEST_RESOLVE_LANG({ language: "nl-BE" }) !== "nl") {
  throw new Error("resolveLang failed regional subtag normalization");
}

const serviceCalls = [];
const makeHass = (guestOn = true, showPw = false, lang = "ru", qrReady = guestOn) => ({
  language: lang,
  locale: { language: lang },
  devices: {
    hub1: { id: "hub1", identifiers: [["aruba_instant", "hub_entry1"]], name: "Aruba MainCluster", sw_version: "8.10.0.24" },
    ap1: { id: "ap1", via_device_id: "hub1", identifiers: [["aruba_instant", "ap_entry1_SN1"]], name: "Aruba <script>alert(1)</script>Lobby", model: "635(indoor)" },
  },
  entities: {
    "sensor.aruba_maincluster_total_clients": { platform: "aruba_instant", device_id: "hub1", translation_key: "total_clients" },
    "sensor.aruba_maincluster_throughput_in": { platform: "aruba_instant", device_id: "hub1", translation_key: "cluster_throughput_in" },
    "sensor.aruba_maincluster_throughput_out": { platform: "aruba_instant", device_id: "hub1", translation_key: "cluster_throughput_out" },
    "sensor.aruba_maincluster_ssid_guest_wifi_clients": { platform: "aruba_instant", device_id: "hub1", translation_key: "ssid_clients" },
    "image.aruba_maincluster_ssid_corp_qr_code": { platform: "aruba_instant", device_id: "hub1", translation_key: "guest_wifi_qr" },
    "image.aruba_maincluster_ssid_guest_wifi_qr_code": { platform: "aruba_instant", device_id: "hub1", translation_key: "guest_wifi_qr" },
    "binary_sensor.aruba_ap_lobby_online": { platform: "aruba_instant", device_id: "ap1", translation_key: "ap_online" },
    "sensor.aruba_ap_lobby_clients": { platform: "aruba_instant", device_id: "ap1", translation_key: "ap_clients" },
    "sensor.aruba_ap_lobby_cpu_utilization": { platform: "aruba_instant", device_id: "ap1", translation_key: "ap_cpu_utilization" },
    "sensor.aruba_ap_lobby_uplink_speed": { platform: "aruba_instant", device_id: "ap1", translation_key: "ap_uplink_speed" },
    "sensor.aruba_ap_lobby_throughput_in_2": { platform: "aruba_instant", device_id: "ap1", translation_key: "ap_throughput_in" },
    "sensor.aruba_ap_lobby_5ghz_channel": { platform: "aruba_instant", device_id: "ap1", translation_key: "channel_5ghz" },
    "sensor.aruba_ap_lobby_5ghz_utilization": { platform: "aruba_instant", device_id: "ap1", translation_key: "utilization_5ghz" },
  },
  states: {
    "sensor.aruba_maincluster_total_clients": { state: "5", attributes: {} },
    "sensor.aruba_maincluster_throughput_in": { state: "3.4", attributes: {} },
    "sensor.aruba_maincluster_throughput_out": { state: "12.5", attributes: {} },
    // Primary employee SSID opted into qr_ssids listed BEFORE guest SSID in states object
    "switch.aruba_maincluster_ssid_corp_enabled": { state: "on", attributes: { essid: "CorpWiFi", profile_name: "CorpWiFi", network_type: "employee" } },
    "image.aruba_maincluster_ssid_corp_qr_code": {
      state: "2026-12-12T12:00:00+00:00",
      attributes: {
        essid: "CorpWiFi",
        profile_name: "CorpWiFi",
        network_type: "employee",
        entity_picture: "/api/image_proxy/image.aruba_maincluster_ssid_corp_qr_code?token=corp",
        password: "corp-secret-do-not-leak",
      },
    },
    "sensor.aruba_maincluster_ssid_guest_wifi_clients": { state: "2", attributes: { friendly_name: "SSID Guest WiFi clients" } },
    "switch.aruba_maincluster_ssid_guest_wifi_enabled": { state: guestOn ? "on" : "off", attributes: { essid: "Guest WiFi", profile_name: "Guest WiFi", network_type: "guest" } },
    "button.aruba_maincluster_ssid_guest_wifi_regenerate_password": { state: "unknown", attributes: {} },
    "image.aruba_maincluster_ssid_guest_wifi_qr_code": {
      state: qrReady ? "2026-12-12T12:00:00+00:00" : "unavailable",
      // Match real HA Core Entity.state: omit extra_state_attributes when unavailable, keeping entity_picture & friendly_name
      attributes: qrReady
        ? {
            friendly_name: "Aruba MainCluster Guest Wi-Fi QR (Guest WiFi)",
            essid: "Guest WiFi",
            profile_name: "Guest WiFi",
            network_type: "guest",
            entity_picture: "/api/image_proxy/image.aruba_maincluster_ssid_guest_wifi_qr_code?token=abc",
            ...(showPw ? { password: "abcd-efgh-ijkl" } : {}),
          }
        : {
            friendly_name: "Aruba MainCluster Guest Wi-Fi QR (Guest WiFi)",
            entity_picture: "/api/image_proxy/image.aruba_maincluster_ssid_guest_wifi_qr_code?token=abc",
          },
    },
    "binary_sensor.aruba_ap_lobby_online": { state: "on", attributes: { ip_address: "192.0.2.11", is_conductor: true } },
    "sensor.aruba_ap_lobby_clients": { state: "3", attributes: {} },
    "sensor.aruba_ap_lobby_cpu_utilization": { state: "14", attributes: {} },
    "sensor.aruba_ap_lobby_uplink_speed": { state: "100", attributes: { uplink_port: "eth0", duplex: "half", rx_crc_errors: 4 } },
    "sensor.aruba_ap_lobby_throughput_in_2": { state: "7.8", attributes: {} },
    "sensor.aruba_ap_lobby_5ghz_channel": { state: "36E", attributes: {} },
    "sensor.aruba_ap_lobby_5ghz_utilization": { state: "22", attributes: {} },
  },
  callService: async (domain, service, data) => {
    serviceCalls.push({ domain, service, data });
  },
});

(async () => {
  const hass1 = makeHass(true, false, "ru");

  // Cluster card + XSS escaping check
  const clusterCard = document.createElement("aruba-cluster-card");
  clusterCard.setConfig(registry.get("aruba-cluster-card").getStubConfig(hass1));
  clusterCard.hass = hass1;
  if (clusterCard.shadowRoot.innerHTML.includes("<script>")) {
    throw new Error("XSS unescaped in cluster card");
  }
  if (!clusterCard.shadowRoot.innerHTML.includes("12.5 Mbit/s")) {
    throw new Error("Throughput missing in cluster card");
  }

  // AP card: read-only (zero <button or <input), shows degraded 100 Mbit/s alert & resolves _2 collision via translation_key
  const apCard = document.createElement("aruba-ap-card");
  apCard.setConfig(registry.get("aruba-ap-card").getStubConfig(hass1));
  apCard.hass = hass1;
  if (/<button|<input/i.test(apCard.shadowRoot.innerHTML)) {
    throw new Error("AP card must not render interactive toggles or buttons");
  }
  if (!apCard.shadowRoot.innerHTML.includes("100 Mbit/s") || !apCard.shadowRoot.innerHTML.includes("7.8")) {
    throw new Error("Degraded uplink or _2 throughput missing in AP card");
  }

  // Guest QR Kiosk card: guest-first auto-pick (must NOT leak CorpWiFi!), zero buttons, immediate hide on switch=off even before image=unavailable
  const qrCard = document.createElement("aruba-guest-qr-card");
  qrCard.setConfig({});
  qrCard.hass = hass1;
  if (/<button|<input/i.test(qrCard.shadowRoot.innerHTML)) {
    throw new Error("Guest QR kiosk card must have zero buttons/inputs");
  }
  if (qrCard.shadowRoot.innerHTML.includes("CorpWiFi") || qrCard.shadowRoot.innerHTML.includes("corp-secret")) {
    throw new Error("Guest QR kiosk card leaked non-guest employee SSID ahead of Guest WiFi");
  }
  if (!qrCard.shadowRoot.innerHTML.includes("/api/image_proxy/") || qrCard.shadowRoot.innerHTML.includes("abcd-efgh-ijkl")) {
    throw new Error("Guest QR active/no-pw render mismatch");
  }
  qrCard.hass = makeHass(true, true, "en", true);
  if (!qrCard.shadowRoot.innerHTML.includes("abcd-efgh-ijkl")) {
    throw new Error("Guest QR password chip missing when enabled");
  }
  // Switch turned off during 10s debouncer window while image is still ready -> must hide QR & password immediately
  qrCard.hass = makeHass(false, true, "de", true);
  if (qrCard.shadowRoot.innerHTML.includes("<img") || qrCard.shadowRoot.innerHTML.includes("abcd-efgh-ijkl")) {
    throw new Error("Switch=off debouncer window must immediately hide QR image and password");
  }

  // Explicit missing entity must NOT fall back to [0]
  const missingCtrl = document.createElement("aruba-guest-control-card");
  missingCtrl.setConfig({ entity: "image.aruba_nonexistent_qr_code" });
  missingCtrl.hass = hass1;
  if (missingCtrl.shadowRoot.getElementById("slot-controls").style.display !== "none") {
    throw new Error("Explicit missing entity must not fall back to qrBundles[0]");
  }

  // Switch=on while QR image is unavailable -> control card must NOT render broken HTTP-500 <img src="/api/image_proxy/...">
  const unavailQrCtrl = document.createElement("aruba-guest-control-card");
  unavailQrCtrl.setConfig({});
  unavailQrCtrl.hass = makeHass(true, true, "en", false);
  if (unavailQrCtrl.shadowRoot.getElementById("slot-main").innerHTML.includes("<img")) {
    throw new Error("Unavailable ImageEntity must not render broken /api/image_proxy/ img tag");
  }

  // Non-guest SSID locks password rotation unless allow_non_guest: true is set
  const empCtrl = document.createElement("aruba-guest-control-card");
  empCtrl.setConfig({ entity: "image.aruba_maincluster_ssid_corp_qr_code" });
  empCtrl.hass = hass1;
  if (empCtrl.shadowRoot.getElementById("slot-controls").style.display !== "none") {
    throw new Error("Employee SSID without allow_non_guest must lock rotation controls");
  }
  empCtrl.setConfig({ entity: "image.aruba_maincluster_ssid_corp_qr_code", allow_non_guest: true });
  if (empCtrl.shadowRoot.getElementById("slot-controls").style.display !== "block") {
    throw new Error("Employee SSID with allow_non_guest=true must unlock rotation controls");
  }

  // Guest Control card: persistent <input> preserved across polling updates + 2-step rotate + custom save
  const ctrlCard = document.createElement("aruba-guest-control-card");
  ctrlCard.setConfig(registry.get("aruba-guest-control-card").getStubConfig(hass1));
  ctrlCard.hass = hass1;
  const inputBefore = ctrlCard.shadowRoot.getElementById("pw-input");
  inputBefore.value = "my-guest-pass-26";
  // Simulate 15s background hass poll -> input element & typed value MUST stay intact!
  ctrlCard.hass = makeHass(true, true, "ru");
  const inputAfter = ctrlCard.shadowRoot.getElementById("pw-input");
  if (inputBefore !== inputAfter || inputAfter.value !== "my-guest-pass-26") {
    throw new Error("Polling update clobbered password input element");
  }

  // 2-step random password rotation confirmation
  await ctrlCard._handleRotateRandom(ctrlCard._resolveBundle());
  if (serviceCalls.length !== 0 || !ctrlCard._confirmingRotate) {
    throw new Error("First rotate tap must ask confirmation without calling service");
  }
  await ctrlCard._handleRotateRandom(ctrlCard._resolveBundle());
  if (serviceCalls.length !== 1 || serviceCalls[0].domain !== "button" || serviceCalls[0].service !== "press") {
    throw new Error("Confirmed rotate did not press regenerate button");
  }

  // Invalid custom password rejected client-side (e.g. '?' SSH PTY hotkey)
  inputAfter.value = "Welcome?2026";
  await ctrlCard._handleSaveCustomPassword();
  if (serviceCalls.length !== 1) {
    throw new Error("Unsafe '?' password should be rejected client-side");
  }

  // Valid custom password dispatches aruba_instant.set_ssid_password and clears input
  inputAfter.value = "my-guest-pass-26";
  await ctrlCard._handleSaveCustomPassword();
  if (serviceCalls.length !== 2 || serviceCalls[1].service !== "set_ssid_password" || inputAfter.value !== "") {
    throw new Error("Valid custom password save failed");
  }
  ctrlCard.disconnectedCallback();

  // Exercise all 4 visual card editors (getConfigElement + XSS escaping + config-changed echo preserves focused <input>)
  for (const tag of expected) {
    const CardCls = registry.get(tag);
    const editor = CardCls.getConfigElement();
    editor.setConfig(CardCls.getStubConfig(hass1));
    editor.hass = hass1;
    if (editor.shadowRoot.innerHTML.includes("<script>")) {
      throw new Error(`XSS unescaped in ${tag}-editor`);
    }
    let firedCfg = null;
    editor.addEventListener("config-changed", (ev) => {
      firedCfg = ev.detail.config;
      // Match real HA hui-card-element-editor: immediately echoes setConfig back onto editor
      editor.setConfig(ev.detail.config);
    });
    const titleInput = editor.shadowRoot.getElementById("f-title");
    titleInput.value = "Custom Title";
    titleInput.dispatchEvent({ type: "input", target: titleInput });
    if (!firedCfg || firedCfg.title !== "Custom Title") {
      throw new Error(`config-changed not emitted by ${tag}-editor`);
    }
    if (editor.shadowRoot.getElementById("f-title") !== titleInput) {
      throw new Error(`Focused <input> was destroyed on keystroke echo in ${tag}-editor`);
    }
  }
  // Verify lazy i18n fetch + re-render + listener cleanup on disconnect
  const nlCard = document.createElement("aruba-cluster-card");
  nlCard.connectedCallback();
  nlCard.setConfig(registry.get("aruba-cluster-card").getStubConfig(hass1));
  nlCard.hass = makeHass(true, false, "nl");
  await new Promise((r) => setTimeout(r, 20));
  if (!nlCard.shadowRoot.innerHTML.includes("Draadloze netwerken")) {
    throw new Error("Lazy i18n fetch/re-render failed for nl");
  }
  nlCard.disconnectedCallback();
  if (nlCard._unsubI18n !== null) {
    throw new Error("disconnectedCallback did not unsubscribe i18n listener");
  }

  // Pre-connect race: hass set BEFORE connectedCallback(), fetch resolves while detached, then connectedCallback() runs
  const plApCard = document.createElement("aruba-ap-card");
  plApCard.setConfig(registry.get("aruba-ap-card").getStubConfig(hass1));
  plApCard.hass = makeHass(true, false, "pl");
  await new Promise((r) => setTimeout(r, 20));
  plApCard.connectedCallback();
  if (!plApCard.shadowRoot.innerHTML.includes("Zajętość kanału")) {
    throw new Error("Pre-connectedCallback i18n race left card in EN fallback");
  }
  plApCard.disconnectedCallback();
  if (global.__TEST_I18N_LISTENERS.size !== 0) {
    throw new Error("I18N_LISTENERS leaked listeners after disconnect: " + global.__TEST_I18N_LISTENERS.size);
  }

  // Legacy aruba-guest-qr-card alias + deprecated editor warning
  const legacyCard = document.createElement("aruba-guest-qr-card");
  if (!(legacyCard instanceof registry.get("aruba-guest-qr-card"))) {
    throw new Error("Legacy aruba-guest-qr-card tag not registered");
  }
  const legacyEditor = registry.get("aruba-guest-qr-card").getConfigElement();
  legacyEditor.setConfig({});
  legacyEditor.hass = hass1;
  const legacyWarn = legacyEditor.shadowRoot.getElementById("legacy-qr-warn");
  if (!legacyWarn || !legacyWarn.textContent.includes("custom:aruba-qr-code-card")) {
    throw new Error("Legacy aruba-guest-qr-card-editor missing deprecation warning");
  }

  // All-SSID QR picker shows disabled QR entities with hint and auto-enables via callWS
  const wsCalls = [];
  const hassWs = {
    ...makeHass(true, false, "en"),
    entities: {
      ...makeHass(true, false, "en").entities,
      "image.aruba_maincluster_ssid_iotwifi_qr_code": {
        platform: "aruba_instant",
        device_id: "hub1",
        translation_key: "guest_wifi_qr",
        disabled_by: "integration",
      },
      "sensor.aruba_maincluster_ssid_iotwifi_clients": {
        platform: "aruba_instant",
        device_id: "hub1",
        translation_key: "ssid_clients",
      },
    },
    states: {
      ...makeHass(true, false, "en").states,
      "sensor.aruba_maincluster_ssid_iotwifi_clients": {
        state: "3",
        attributes: { ssid: "IoTWiFi" },
      },
    },
    callWS: async (msg) => {
      wsCalls.push(msg);
      return {};
    },
  };
  const qrEd = registry.get("aruba-qr-code-card").getConfigElement();
  qrEd.setConfig({});
  qrEd.hass = hassWs;
  if (!qrEd.shadowRoot.innerHTML.includes("IoTWiFi (activates QR)")) {
    throw new Error("Disabled QR entity missing '(activates QR)' hint in picker");
  }
  const fEnt = qrEd.shadowRoot.getElementById("f-ent");
  fEnt.value = "image.aruba_maincluster_ssid_iotwifi_qr_code";
  fEnt.dispatchEvent({ type: "change", target: fEnt });
  await new Promise((r) => setTimeout(r, 10));
  if (
    wsCalls.length !== 1 ||
    wsCalls[0].type !== "config/entity_registry/update" ||
    wsCalls[0].entity_id !== "image.aruba_maincluster_ssid_iotwifi_qr_code" ||
    wsCalls[0].disabled_by !== null
  ) {
    throw new Error("Selecting disabled QR entity did not call config/entity_registry/update: " + JSON.stringify(wsCalls));
  }

  // HA 2026.11+ getEntitySuggestion for Aruba vs non-Aruba entities
  const byType = Object.fromEntries(window.customCards.map((c) => [c.type, c]));
  if (byType["aruba-cluster-card"].getEntitySuggestion(hass1, "sensor.aruba_maincluster_total_clients")?.config?.type !== "custom:aruba-cluster-card") {
    throw new Error("Cluster card getEntitySuggestion failed");
  }
  if (byType["aruba-cluster-card"].getEntitySuggestion(hass1, "sensor.other_total_clients") !== null) {
    throw new Error("Cluster card suggested for non-Aruba entity");
  }
  if (byType["aruba-ap-card"].getEntitySuggestion(hass1, "binary_sensor.aruba_ap_lobby_online")?.config?.type !== "custom:aruba-ap-card") {
    throw new Error("AP card getEntitySuggestion failed");
  }
  if (byType["aruba-qr-code-card"].getEntitySuggestion(hass1, "image.aruba_maincluster_ssid_guest_wifi_qr_code")?.config?.entity !== "image.aruba_maincluster_ssid_guest_wifi_qr_code") {
    throw new Error("QR card getEntitySuggestion failed");
  }
  if (byType["aruba-guest-control-card"].getEntitySuggestion(hass1, "switch.aruba_maincluster_ssid_guest_wifi_enabled")?.config?.switch_entity !== "switch.aruba_maincluster_ssid_guest_wifi_enabled") {
    throw new Error("Guest control card getEntitySuggestion failed for switch");
  }
  if (byType["aruba-guest-control-card"].getEntitySuggestion(hass1, "image.other_qr_code") !== null) {
    throw new Error("Guest control card suggested for non-Aruba entity");
  }

  // Guest list section in aruba-guest-control-card (connected + excluded + exclude/restore service calls)
  const guestServiceCalls = [];
  const baseGuestHass = makeHass(true, false, "en");
  const guestListHass = {
    ...baseGuestHass,
    states: {
      ...baseGuestHass.states,
      "binary_sensor.aruba_maincluster_guests_present": {
        state: "on",
        attributes: {
          guest_details: [
            {
              mac: "aa:bb:cc:11:22:33",
              name: "Guest Phone",
              ap: "AP-Lobby",
              essid: "Guest WiFi",
              signal: 38,
              randomized_mac: true,
            },
          ],
          excluded_guest_details: [
            {
              mac: "aa:bb:cc:44:55:66",
              name: "Work Laptop",
              ap: "AP-Office",
              essid: "Guest WiFi",
              signal: 42,
              randomized_mac: false,
            },
          ],
        },
      },
    },
    callService: async (domain, service, data) => {
      guestServiceCalls.push({ domain, service, data });
    },
  };
  const glCard = document.createElement("aruba-guest-control-card");
  glCard.setConfig({});
  glCard.hass = guestListHass;
  const gSlot = glCard.shadowRoot.getElementById("slot-guests");
  if (
    !gSlot ||
    !gSlot.innerHTML.includes("Guest Phone") ||
    !gSlot.innerHTML.includes("Private MAC") ||
    !gSlot.innerHTML.includes("Work Laptop")
  ) {
    throw new Error("Guest list did not render connected and excluded guests");
  }
  const exclBtn = gSlot.querySelectorAll("button[data-excl-mac]")[0];
  const restBtn = gSlot.querySelectorAll("button[data-rest-mac]")[0];
  if (!exclBtn || !restBtn) {
    throw new Error("Missing exclude or restore buttons in guest list");
  }
  exclBtn.dispatchEvent({ type: "click" });
  await new Promise((r) => setTimeout(r, 10));
  restBtn.dispatchEvent({ type: "click" });
  await new Promise((r) => setTimeout(r, 10));
  if (
    guestServiceCalls.length !== 2 ||
    guestServiceCalls[0].domain !== "aruba_instant" ||
    guestServiceCalls[0].service !== "exclude_guest_presence_mac" ||
    guestServiceCalls[0].data.mac !== "aa:bb:cc:11:22:33" ||
    guestServiceCalls[0].data.remove !== undefined ||
    guestServiceCalls[1].service !== "exclude_guest_presence_mac" ||
    guestServiceCalls[1].data.mac !== "aa:bb:cc:44:55:66" ||
    guestServiceCalls[1].data.remove !== true
  ) {
    throw new Error("Unexpected guest list service calls: " + JSON.stringify(guestServiceCalls));
  }
  glCard.setConfig({ show_guest_list: false });
  if (glCard.shadowRoot.getElementById("slot-guests").innerHTML !== "") {
    throw new Error("show_guest_list: false did not hide guest list");
  }

  // Aruba Wi-Fi Clients card (read-only: search, group, sort, area, Private MAC, traffic, no Kick/Block)
  const clientsHass = {
    ...baseGuestHass,
    devices: {
      ...baseGuestHass.devices,
      cl1: { id: "cl1", name: "Phone One" },
    },
    entities: {
      ...baseGuestHass.entities,
      "device_tracker.aruba_phone_one": { platform: "aruba_instant", device_id: "cl1" },
    },
    states: {
      ...baseGuestHass.states,
      "device_tracker.aruba_phone_one": {
        state: "home",
        attributes: {
          mac: "aa:bb:cc:11:22:33",
          ip: "192.0.2.50",
          essid: "Guest WiFi",
          access_point: "AP-Lobby",
          ap_area: "Lobby",
          band: "5 GHz",
          channel: "36",
          signal: 36,
          speed_mbps: 866,
          randomized_mac: true,
          rx_kbps: 1500,
          tx_kbps: 400,
        },
      },
    },
  };
  const clCard = document.createElement("aruba-clients-card");
  clCard.setConfig({ group_by: "ap", sort: "bandwidth" });
  clCard.hass = clientsHass;
  const clSearchBefore = clCard.shadowRoot.getElementById("cl-search");
  const clBody = clCard.shadowRoot.getElementById("cl-body");
  const clHtml = clBody.innerHTML;
  if (
    !clHtml.includes("Phone One") ||
    !clHtml.includes("Lobby") ||
    !clHtml.includes("Private MAC") ||
    !clHtml.includes("1.50 Mbit/s") ||
    !clHtml.includes("400 kbps")
  ) {
    throw new Error("Clients card missing expected telemetry or Private MAC badge");
  }
  if (/data-kick|data-blk|rf-only/i.test(clHtml)) {
    throw new Error("Clients card in v1.2.1 must not include Kick, Block, or RF alert controls");
  }
  // Polling update must preserve persistent #cl-search element
  clCard.hass = { ...clientsHass };
  if (clCard.shadowRoot.getElementById("cl-search") !== clSearchBefore) {
    throw new Error("Clients card destroyed #cl-search input on hass poll");
  }
  // Offline group header must be localized (e.g. Russian "Не в сети")
  const offlineHass = {
    ...clientsHass,
    language: "ru",
    locale: { language: "ru" },
    states: {
      ...clientsHass.states,
      "device_tracker.aruba_phone_one": {
        ...clientsHass.states["device_tracker.aruba_phone_one"],
        state: "not_home",
      },
    },
  };
  clCard.setConfig({ group_by: "ap", sort: "signal", show_offline: true });
  clCard.hass = offlineHass;
  if (!clCard.shadowRoot.getElementById("cl-body").innerHTML.includes("Не в сети")) {
    throw new Error("Clients card did not localize Offline group header for ru");
  }
  if (byType["aruba-clients-card"].getEntitySuggestion(clientsHass, "device_tracker.aruba_phone_one")?.config?.type !== "custom:aruba-clients-card") {
    throw new Error("Clients card getEntitySuggestion failed");
  }
  if (byType["aruba-clients-card"].getEntitySuggestion(clientsHass, "device_tracker.other_phone") !== null) {
    throw new Error("Clients card suggested for non-Aruba tracker");
  }

  // Aruba Wi-Fi Bandwidth card (read-only: per-SSID bars + top talkers, pill shows total online clients, invalid top_n safe)
  const bwHass = {
    ...clientsHass,
    devices: {
      ...clientsHass.devices,
      cl2: { id: "cl2", name: "Laptop Two" },
    },
    entities: {
      ...clientsHass.entities,
      "device_tracker.aruba_laptop_two": { platform: "aruba_instant", device_id: "cl2" },
    },
    states: {
      ...clientsHass.states,
      "sensor.aruba_maincluster_ssid_guest_wifi_clients": {
        state: "2",
        attributes: { ssid: "Guest WiFi", rx_kbps: 2400, tx_kbps: 800, total_mbps: 3.2 },
      },
      "device_tracker.aruba_laptop_two": {
        state: "home",
        attributes: {
          mac: "aa:bb:cc:11:22:44",
          essid: "Guest WiFi",
          access_point: "AP-Office",
          rx_kbps: 100,
          tx_kbps: 50,
        },
      },
    },
  };
  const bwCard = document.createElement("aruba-bandwidth-card");
  bwCard.setConfig({ top_n: 1, show_ssids: true, hide_empty_ssids: true });
  bwCard.hass = bwHass;
  const bwHtml = bwCard.shadowRoot.innerHTML;
  if (
    !bwHtml.includes("Guest WiFi") ||
    !bwHtml.includes("3.20 Mbit/s") ||
    !bwHtml.includes("Phone One") ||
    !bwHtml.includes("1.90 Mbit/s") ||
    bwHtml.includes("Laptop Two")
  ) {
    throw new Error("Bandwidth card missing SSID/top client or failed to cap by top_n=1");
  }
  if (!bwHtml.includes("Clients: 2")) {
    throw new Error("Bandwidth card header pill must show total online clients (2), not capped top_n (1)");
  }
  bwCard.setConfig({ top_n: "invalid", show_ssids: true, hide_empty_ssids: true });
  if (!bwCard.shadowRoot.innerHTML.includes("Phone One") || !bwCard.shadowRoot.innerHTML.includes("Laptop Two")) {
    throw new Error("Bandwidth card failed to default invalid top_n to 10");
  }
  for (const blankTop of [null, "", "   "]) {
    bwCard.setConfig({ top_n: blankTop, show_ssids: true, hide_empty_ssids: true });
    if (!bwCard.shadowRoot.innerHTML.includes("Laptop Two")) {
      throw new Error("Bandwidth card clamped blank/null top_n instead of defaulting to 10: " + String(blankTop));
    }
  }
  if (/data-kick|data-pause/i.test(bwHtml)) {
    throw new Error("Bandwidth card in v1.2.1 must not include Kick or Pause buttons");
  }
  if (byType["aruba-bandwidth-card"].getEntitySuggestion(bwHass, "sensor.aruba_maincluster_ssid_guest_wifi_clients")?.config?.type !== "custom:aruba-bandwidth-card") {
    throw new Error("Bandwidth card getEntitySuggestion failed");
  }
  if (byType["aruba-bandwidth-card"].getEntitySuggestion(bwHass, "sensor.other_ssid_x_clients") !== null) {
    throw new Error("Bandwidth card suggested for non-Aruba sensor");
  }

  // _listAllQrOptions includes disabled collision-suffixed _qr_code_2 entities & skips callWS for enabled entities
  const wsCalls2 = [];
  const suffixedHass = {
    ...hassWs,
    entities: {
      ...hassWs.entities,
      "image.aruba_maincluster_ssid_extra_qr_code_2": {
        platform: "aruba_instant",
        device_id: "hub1",
        translation_key: "guest_wifi_qr",
        disabled_by: "integration",
      },
      "sensor.aruba_maincluster_ssid_extra_clients_2": {
        platform: "aruba_instant",
        device_id: "hub1",
        translation_key: "ssid_clients",
      },
    },
    states: {
      ...hassWs.states,
      "sensor.aruba_maincluster_ssid_extra_clients_2": {
        state: "0",
        attributes: { ssid: "ExtraSSID" },
      },
    },
    callWS: async (msg) => { wsCalls2.push(msg); return {}; },
  };
  const qrEd2 = registry.get("aruba-qr-code-card").getConfigElement();
  qrEd2.setConfig({});
  qrEd2.hass = suffixedHass;
  if (!qrEd2.shadowRoot.innerHTML.includes("ExtraSSID (activates QR)")) {
    throw new Error("Disabled collision-suffixed _qr_code_2 entity missing from QR picker");
  }
  const fEnt2 = qrEd2.shadowRoot.getElementById("f-ent");
  fEnt2.value = "image.aruba_maincluster_ssid_guest_wifi_qr_code";
  fEnt2.dispatchEvent({ type: "change", target: fEnt2 });
  await new Promise((r) => setTimeout(r, 10));
  if (wsCalls2.length !== 0) {
    throw new Error("Selecting already-enabled QR entity must not call config/entity_registry/update");
  }

  // Guest control card editor preserves configured non-guest qr_entity even when allow_non_guest is false
  const gcEd = registry.get("aruba-guest-control-card").getConfigElement();
  gcEd.setConfig({ qr_entity: "image.aruba_maincluster_ssid_corp_qr_code", allow_non_guest: false });
  gcEd.hass = hass1;
  if (!gcEd.shadowRoot.innerHTML.includes('value="image.aruba_maincluster_ssid_corp_qr_code" selected')) {
    throw new Error("Guest control editor dropped configured non-guest QR entity when allow_non_guest=false");
  }

  // Multi-hub guest list resolution matches bundle hub_device_id instead of first guests_present sensor
  const multiHubHass = {
    ...baseGuestHass,
    devices: {
      hub1: { id: "hub1", identifiers: [["aruba_instant", "hub_e1"]], name: "Aruba HubA" },
      hub2: { id: "hub2", identifiers: [["aruba_instant", "hub_e2"]], name: "Aruba HubB" },
    },
    entities: {
      ...baseGuestHass.entities,
      "image.aruba_huba_ssid_guest_qr_code": { platform: "aruba_instant", device_id: "hub1", translation_key: "guest_wifi_qr" },
      "image.aruba_hubb_ssid_guest_qr_code": { platform: "aruba_instant", device_id: "hub2", translation_key: "guest_wifi_qr" },
      "binary_sensor.aruba_huba_guests_present": { platform: "aruba_instant", device_id: "hub1", translation_key: "cluster_guests_present" },
      "binary_sensor.aruba_hubb_guests_present": { platform: "aruba_instant", device_id: "hub2", translation_key: "cluster_guests_present" },
    },
    states: {
      ...baseGuestHass.states,
      "image.aruba_huba_ssid_guest_qr_code": { state: "2026-12-12T12:00:00+00:00", attributes: { essid: "Guest WiFi", network_type: "guest" } },
      "image.aruba_hubb_ssid_guest_qr_code": { state: "2026-12-12T12:00:00+00:00", attributes: { essid: "Guest WiFi", network_type: "guest" } },
      "binary_sensor.aruba_huba_guests_present": { state: "on", attributes: { guest_details: [{ mac: "aa:bb:cc:00:00:01", name: "Guest-HubA", essid: "Guest WiFi" }] } },
      "binary_sensor.aruba_hubb_guests_present": { state: "on", attributes: { guest_details: [{ mac: "aa:bb:cc:00:00:02", name: "Guest-HubB", essid: "Guest WiFi" }] } },
    },
  };
  const mhCard = document.createElement("aruba-guest-control-card");
  mhCard.setConfig({ qr_entity: "image.aruba_hubb_ssid_guest_qr_code" });
  mhCard.hass = multiHubHass;
  const mhHtml = mhCard.shadowRoot.getElementById("slot-guests").innerHTML;
  if (!mhHtml.includes("Guest-HubB") || mhHtml.includes("Guest-HubA")) {
    throw new Error("Multi-hub guest list picked wrong cluster guests_present sensor");
  }

  console.log("ALL_CARDS_OK");
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
"""
    proc = subprocess.run(
        [node_bin, "-e", harness, str(js_bundle)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"JS card runtime test failed:\n{proc.stderr}\n{proc.stdout}"
    assert "ALL_CARDS_OK" in proc.stdout


async def test_subentry_grouping_and_inplace_migration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify 2-group ConfigSubentry assignment, lossless in-place migration, and guard reload."""
    from custom_components.aruba_instant.const import (
        SUBENTRY_TITLE_CLIENTS,
        SUBENTRY_TITLE_INFRASTRUCTURE,
        SUBENTRY_TYPE_CLIENTS,
        SUBENTRY_TYPE_INFRASTRUCTURE,
    )
    from custom_components.aruba_instant.engine.models import (
        ClusterSnapshot,
        FirmwareImageInfo,
    )

    hass = HomeAssistant()
    entry = ConfigEntry(
        entry_id="cluster_sub",
        title="Aruba MainCluster",
        data={
            CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER,
            CONF_SITE_NAME: "MainCluster",
            CONF_NODES: [
                {
                    "host": "192.0.2.10",
                    "transport": "rest",
                    "username": "admin",
                    "password": "pw",
                }
            ],
        },
        options={
            CONF_ENABLE_ROAMING_SENSORS: True,
            CONF_ENABLE_WRITE_CONTROLS: True,
        },
    )

    snap = build_snapshot(
        SHOW_SUMMARY_OUTPUT,
        SHOW_NETWORK_OUTPUT,
        SHOW_APS_OUTPUT,
        SHOW_CLIENTS_OUTPUT,
    )

    class _FakeSubClient:
        async def async_close(self) -> None:
            return None

        async def async_fetch_snapshot(self, **kwargs: Any) -> ClusterSnapshot:
            return snap

        async def async_fetch_firmware_status(self) -> tuple[FirmwareImageInfo | None, None]:
            return FirmwareImageInfo(primary_version="8.10.0.24_97188"), None

        async def async_fetch_telemetry(self) -> tuple[None, dict[str, Any]]:
            return None, {}

        async def async_fetch_interface_and_ssid_configs(self) -> tuple[dict[str, Any], tuple[Any, ...]]:
            return {}, ()

    monkeypatch.setattr(
        "custom_components.aruba_instant.build_cluster_client",
        lambda *a, **kw: _FakeSubClient(),
    )

    # Pre-seed legacy (pre-subentry) devices & entities with area_id + custom name
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    pre_hub = dev_reg.async_get_or_create(
        config_entry_id="cluster_sub",
        identifiers={(DOMAIN, "hub_cluster_sub")},
        name="Aruba MainCluster",
    )
    pre_ap = dev_reg.async_get_or_create(
        config_entry_id="cluster_sub",
        identifiers={(DOMAIN, "ap_cluster_sub_SN00000001")},
        via_device_id=pre_hub.id,
        name="Aruba AP-Lobby",
        area_id="lobby_area",
        name_by_user="Lobby AP Custom",
    )
    pre_client = dev_reg.async_get_or_create(
        config_entry_id="cluster_sub",
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:11:22:33")},
        name="Alex-Phone",
        area_id="alex_room",
    )
    pre_offline_client = dev_reg.async_get_or_create(
        config_entry_id="cluster_sub",
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:11:22:44")},
        name="Tablet-Offline",
    )
    ent_reg.entities.items["sensor.aruba_maincluster_total_clients"] = er.RegistryEntry(
        entity_id="sensor.aruba_maincluster_total_clients",
        domain="sensor",
        platform=DOMAIN,
        unique_id="cluster_sub_total_clients",
        config_entry_id="cluster_sub",
        device_id=pre_hub.id,
    )
    ent_reg.entities.items["device_tracker.aruba_alex_phone"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_alex_phone",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="cluster_sub_aa:bb:cc:11:22:33",
        config_entry_id="cluster_sub",
        device_id=pre_client.id,
    )
    ent_reg.entities.items["device_tracker.aruba_tablet_offline"] = er.RegistryEntry(
        entity_id="device_tracker.aruba_tablet_offline",
        domain="device_tracker",
        platform=DOMAIN,
        unique_id="cluster_sub_aa:bb:cc:11:22:44",
        config_entry_id="cluster_sub",
        device_id=pre_offline_client.id,
    )
    ent_reg.entities.items["sensor.aruba_alex_phone_access_point"] = er.RegistryEntry(
        entity_id="sensor.aruba_alex_phone_access_point",
        domain="sensor",
        platform=DOMAIN,
        unique_id="cluster_sub_aa:bb:cc:11:22:33_access_point",
        config_entry_id="cluster_sub",
        device_id=pre_client.id,
    )

    assert await async_setup_entry(hass, entry) is True  # type: ignore[arg-type]

    infra_sub = entry.runtime_data.infrastructure_subentry_id
    clients_sub = entry.runtime_data.clients_subentry_id
    assert infra_sub is not None and clients_sub is not None
    assert infra_sub != clients_sub
    assert entry.subentries[infra_sub].subentry_type == SUBENTRY_TYPE_INFRASTRUCTURE
    assert entry.subentries[infra_sub].title == SUBENTRY_TITLE_INFRASTRUCTURE
    assert entry.subentries[clients_sub].subentry_type == SUBENTRY_TYPE_CLIENTS
    assert entry.subentries[clients_sub].title == SUBENTRY_TITLE_CLIENTS

    # Existing devices were moved cleanly without violating HA parent/child rules and kept IDs/areas
    assert dev_reg.async_get(pre_hub.id).config_subentry_id == infra_sub
    migrated_ap = dev_reg.async_get(pre_ap.id)
    assert migrated_ap is not None
    assert migrated_ap.config_subentry_id == infra_sub
    assert migrated_ap.via_device_id == pre_hub.id
    assert migrated_ap.area_id == "lobby_area"
    assert migrated_ap.name_by_user == "Lobby AP Custom"
    migrated_client = dev_reg.async_get(pre_client.id)
    assert migrated_client is not None
    assert migrated_client.config_subentry_id == clients_sub
    assert migrated_client.area_id == "alex_room"

    # Existing entities (including offline client trackers) moved cleanly without being deleted
    assert ent_reg.entities.items["sensor.aruba_maincluster_total_clients"].config_subentry_id == infra_sub
    assert ent_reg.entities.items["device_tracker.aruba_alex_phone"].config_subentry_id == clients_sub
    assert ent_reg.entities.items["device_tracker.aruba_tablet_offline"].config_subentry_id == clients_sub
    assert ent_reg.entities.items["sensor.aruba_alex_phone_access_point"].config_subentry_id == clients_sub

    # Platform entity registration routes infra platforms vs client platforms to the right subentry
    dt_list: list[Any] = []
    dt_calls: list[tuple[str | None, int]] = []
    await async_setup_dt(hass, entry, _collect(dt_list, dt_calls))  # type: ignore[arg-type]
    assert dt_calls and all(sub == clients_sub for sub, _ in dt_calls)

    s_list: list[Any] = []
    s_calls: list[tuple[str | None, int]] = []
    await async_setup_sensor(hass, entry, _collect(s_list, s_calls))  # type: ignore[arg-type]
    assert any(sub == infra_sub for sub, _ in s_calls)
    assert any(sub == clients_sub for sub, _ in s_calls)

    bs_list: list[Any] = []
    bs_calls: list[tuple[str | None, int]] = []
    await async_setup_binary_sensor(hass, entry, _collect(bs_list, bs_calls))  # type: ignore[arg-type]
    assert bs_calls and all(sub == infra_sub for sub, _ in bs_calls)

    upd_list: list[Any] = []
    upd_calls: list[tuple[str | None, int]] = []
    await async_setup_update(hass, entry, _collect(upd_list, upd_calls))  # type: ignore[arg-type]
    assert upd_calls and all(sub == infra_sub for sub, _ in upd_calls)

    img_list: list[Any] = []
    img_calls: list[tuple[str | None, int]] = []
    await async_setup_image(hass, entry, _collect(img_list, img_calls))  # type: ignore[arg-type]
    assert img_calls and all(sub == infra_sub for sub, _ in img_calls)

    # HA 2026.12+: never register an update_listener alongside OptionsFlowWithReload
    assert getattr(entry, "update_listeners", []) == []


async def test_diagnostics_issue_keys_to_redact_and_update_failed_unreachable() -> None:
    """Verify HA 2026.12 ISSUE_KEYS_TO_REDACT and UpdateFailedUnreachable behavior."""
    hass = HomeAssistant()
    for key in (
        "vc_ip",
        "conductor_ip",
        "site_name",
        "ap_name",
        "mac",
        "ip_address",
        "hostname",
        "essid",
        "username",
        "password",
    ):
        assert key in ISSUE_KEYS_TO_REDACT

    class _ErrClient:
        def __init__(self, exc: Exception) -> None:
            self._exc = exc

        async def async_fetch_snapshot(self) -> Any:
            raise self._exc

        async def async_close(self) -> None:
            return None

    entry = ConfigEntry(
        entry_id="err_entry",
        title="TestSite",
        data={CONF_TOPOLOGY_MODE: TOPOLOGY_CLUSTER, CONF_SITE_NAME: "TestSite"},
    )

    conn_coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=_ErrClient(ArubaConnectionError("timed out", host="192.0.2.1")),  # type: ignore[arg-type]
        site_name="TestSite",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    with pytest.raises(UpdateFailedUnreachable):
        await conn_coord.async_config_entry_first_refresh()

    generic_coord = ArubaDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        client=_ErrClient(ArubaClientError("bad payload", host="192.0.2.1")),  # type: ignore[arg-type]
        site_name="TestSite",
        topology_mode=TOPOLOGY_CLUSTER,
    )
    with pytest.raises(UpdateFailed) as exc_info:
        await generic_coord.async_config_entry_first_refresh()
    assert not isinstance(exc_info.value, UpdateFailedUnreachable)

    # _visible_required / _visible_optional work cleanly with fallback or HA 2026.11+ markers
    req_marker = _visible_required("username", default="admin", visible={"field": "separate_credentials", "value": False})
    opt_marker = _visible_optional("password", visible={"field": "separate_credentials", "value": False})
    assert req_marker.schema == "username"
    assert opt_marker.schema == "password"

    # _sync_uplink_repairs clears resolved issues via async_refresh_issues
    from custom_components.aruba_instant.engine.models import AccessPoint, ClusterSnapshot, ClusterSummary

    degraded_ap = AccessPoint(
        name="AP-Lobby",
        ip_address="192.0.2.10",
        mac="aa:bb:cc:11:22:33",
        serial="CNTEST0001",
        model="325",
        online=True,
        uplink_line_up=True,
        uplink_speed_mbps=100,
        uplink_duplex="full",
    )
    healthy_ap = AccessPoint(
        name="AP-Lobby",
        ip_address="192.0.2.10",
        mac="aa:bb:cc:11:22:33",
        serial="CNTEST0001",
        model="325",
        online=True,
        uplink_line_up=True,
        uplink_speed_mbps=1000,
        uplink_duplex="full",
    )
    conn_coord._sync_uplink_repairs(
        ClusterSnapshot(summary=ClusterSummary(name="TestSite"), access_points=[degraded_ap])
    )
    assert (DOMAIN, f"ap_uplink_degraded_err_entry_{degraded_ap.stable_id}") in hass.data["_issues"]
    conn_coord._sync_uplink_repairs(
        ClusterSnapshot(summary=ClusterSummary(name="TestSite"), access_points=[healthy_ap])
    )
    assert (DOMAIN, f"ap_uplink_degraded_err_entry_{degraded_ap.stable_id}") not in hass.data["_issues"]
