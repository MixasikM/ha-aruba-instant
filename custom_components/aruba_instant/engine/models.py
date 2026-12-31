# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Pure Python domain models for Aruba Instant / AOS Wi-Fi clusters."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Any

_MAC_HEX_RE = re.compile(r"[^0-9a-fA-F]")
_STRICT_MAC_RE = re.compile(
    r"^(?:[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}|[0-9a-fA-F]{12})$"
)


def normalize_mac(mac: str) -> str:
    """Normalize any MAC representation (colon, dash, Cisco dot) to aa:bb:cc:dd:ee:ff."""
    cleaned = _MAC_HEX_RE.sub("", mac or "").lower()
    if len(cleaned) != 12:
        return (mac or "").strip().lower()
    return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))


def is_valid_mac(mac: str) -> bool:
    """Return True if `mac` is a strict 12-hex MAC address."""
    return bool(_STRICT_MAC_RE.match((mac or "").strip()))


def is_randomized_mac(mac: str) -> bool:
    """Return True if `mac` is a locally administered unicast (Private/Randomized) MAC."""
    cleaned = _MAC_HEX_RE.sub("", mac or "")
    if len(cleaned) != 12:
        return False
    first_octet = int(cleaned[:2], 16)
    return bool(first_octet & 0x02) and not bool(first_octet & 0x01)


def parse_client_sensor_unique_id(
    entry_id: str,
    unique_id: str,
    suffixes: Iterable[str],
) -> tuple[str, str] | None:
    """Parse a per-client diagnostic sensor `unique_id` into `(normalized_mac, metric_kind)`."""
    prefix = f"{entry_id}_"
    if not unique_id.startswith(prefix):
        return None
    remainder = unique_id[len(prefix) :]
    for kind in sorted({str(s) for s in suffixes if str(s)}, key=len, reverse=True):
        marker = f"_{kind}"
        if not remainder.endswith(marker):
            continue
        raw_mac = remainder[: -len(marker)]
        if raw_mac.startswith("ap_") or not _STRICT_MAC_RE.match(raw_mac):
            return None
        return (normalize_mac(raw_mac), kind)
    return None


@dataclass(frozen=True)
class ClusterSummary:
    """Cluster or standalone AP metadata parsed from `show summary`."""

    name: str
    vc_ip: str | None = None
    conductor_ip: str | None = None
    ip_address: str | None = None
    version: str | None = None
    domain: str | None = None
    managed_via: str | None = None


@dataclass(frozen=True)
class WirelessNetwork:
    """Wireless network / SSID definition parsed from `show network`."""

    profile_name: str
    essid: str
    clients: int = 0
    network_type: str = "employee"
    band: str = ""
    status: str = "Enabled"
    active: bool = True
    key_management: str = ""
    vlan: str = ""

    @property
    def is_guest(self) -> bool:
        """Return True when Aruba classifies this WLAN profile as a guest network."""
        return self.network_type.strip().lower() == "guest"


@dataclass(frozen=True)
class ClusterTrafficStats:
    """Cluster-wide frame and throughput rates parsed from `show stats global`."""

    throughput_in_bps: int | None = None
    throughput_out_bps: int | None = None
    frames_in_fps: int | None = None
    frames_out_fps: int | None = None


@dataclass(frozen=True)
class ApHardwareStats:
    """Per-AP CPU, memory, throughput, RF neighbor, and Ethernet uplink counters."""

    ip_address: str
    cpu_utilization: int | None = None
    memory_free_mb: int | None = None
    throughput_in_bps: int | None = None
    throughput_out_bps: int | None = None
    interfering_aps: int | None = None
    rogue_aps: int | None = None
    uplink_port: str | None = None
    uplink_speed_mbps: int | None = None
    uplink_duplex: str | None = None
    uplink_line_up: bool | None = None
    rx_bytes: int | None = None
    tx_bytes: int | None = None
    rx_crc_errors: int | None = None


@dataclass(frozen=True)
class SsidSecurityConfig:
    """WLAN SSID security & cleartext PSK configuration from `show running-config no-encrypt`."""

    profile_name: str
    essid: str
    network_type: str = "employee"
    opmode: str = ""
    passphrase: str | None = None
    hidden: bool = False

    @property
    def is_open(self) -> bool:
        """Return True if the WLAN uses open / OWE authentication without a PSK."""
        mode = self.opmode.strip().lower()
        return mode in ("opensystem", "open", "enhanced-open", "owe")

    @property
    def qr_auth_type(self) -> str:
        """Return ZXing Wi-Fi QR authentication token (`WPA`, `WEP`, or `nopass`)."""
        if self.is_open:
            return "nopass"
        if "wep" in self.opmode.strip().lower():
            return "WEP"
        return "WPA"


@dataclass(frozen=True)
class ApUpgradeEntry:
    """Per-AP entry parsed from `show upgrade info`."""

    mac: str
    ip_address: str
    ap_class: str = ""
    status: str = ""
    image_info: str = ""
    error_detail: str = ""
    reboot_cause: str | None = None
    primary_version: str | None = None
    backup_version: str | None = None


@dataclass(frozen=True)
class FirmwareImageInfo:
    """Cluster or standalone AP firmware, partition, and upgrade metadata."""

    primary_version: str | None = None
    primary_build_time: str | None = None
    backup_version: str | None = None
    backup_build_time: str | None = None
    image_classes: tuple[str, ...] = ()
    model_version_line: str | None = None
    last_reboot_cause: str | None = None
    upgrade_in_progress: bool = False
    auto_reboot: bool | None = None
    ap_statuses: tuple[ApUpgradeEntry, ...] = ()
    allowed_ap_macs: tuple[str, ...] = ()


@dataclass(frozen=True)
class FirmwareCheckResult:
    """Result parsed from InstantOS `swarm.cgi?opcode=image-check-status` XML."""

    server_state: str | None = None
    server_message: str | None = None
    new_image_version: str | None = None
    new_image_url: str | None = None
    new_drt_version: str | None = None
    new_drt_url: str | None = None


@dataclass(frozen=True)
class AccessPoint:
    """Physical Aruba Access Point telemetry parsed from `show aps`."""

    name: str
    ip_address: str
    serial: str
    model: str
    clients: int = 0
    is_conductor: bool = False
    online: bool = True
    uptime_seconds: int | None = None
    radio_5ghz_channel: str | None = None
    radio_5ghz_utilization: int | None = None
    radio_5ghz_power_dbm: int | None = None
    radio_5ghz_noise_dbm: int | None = None
    radio_2_4ghz_channel: str | None = None
    radio_2_4ghz_utilization: int | None = None
    radio_2_4ghz_power_dbm: int | None = None
    radio_2_4ghz_noise_dbm: int | None = None
    radio_6ghz_channel: str | None = None
    radio_6ghz_utilization: int | None = None
    radio_6ghz_power_dbm: int | None = None
    radio_6ghz_noise_dbm: int | None = None
    sw_version: str | None = None
    mac: str | None = None
    ap_class: str | None = None
    primary_firmware: str | None = None
    backup_firmware: str | None = None
    upgrade_status: str | None = None
    upgrade_error: str | None = None
    last_reboot_cause: str | None = None
    uplink_port: str | None = None
    cpu_utilization: int | None = None
    memory_free_mb: int | None = None
    throughput_in_bps: int | None = None
    throughput_out_bps: int | None = None
    interfering_aps: int | None = None
    rogue_aps: int | None = None
    uplink_speed_mbps: int | None = None
    uplink_duplex: str | None = None
    uplink_line_up: bool | None = None
    rx_bytes: int | None = None
    tx_bytes: int | None = None
    rx_crc_errors: int | None = None

    @property
    def stable_id(self) -> str:
        """Return a stable hardware identifier (serial preferred, else IP/name)."""
        if self.serial and self.serial not in ("-", "--"):
            return self.serial.strip()
        return self.ip_address.strip() or self.name.strip()


@dataclass(frozen=True)
class WirelessClient:
    """Connected wireless (or wired) client parsed from `show clients`."""

    mac: str
    ip_address: str
    name: str
    os: str
    essid: str
    access_point: str
    channel: str
    phy_type: str
    role: str
    ipv6_address: str | None
    signal: int | None
    speed_mbps: int | None
    band: str
    is_wired: bool = False

    @property
    def randomized_mac(self) -> bool:
        """Return True if this client uses a locally administered (Private) MAC address."""
        return is_randomized_mac(self.mac)


@dataclass(frozen=True)
class ClusterSnapshot:
    """Point-in-time snapshot of an Aruba Instant cluster or Multi-AP site."""

    summary: ClusterSummary
    networks: list[WirelessNetwork] = field(default_factory=list)
    access_points: list[AccessPoint] = field(default_factory=list)
    clients: list[WirelessClient] = field(default_factory=list)
    fetched_at: datetime | None = None
    master_ap_name: str | None = None
    firmware_info: FirmwareImageInfo | None = None
    firmware_check: FirmwareCheckResult | None = None
    cluster_stats: ClusterTrafficStats | None = None
    ssid_configs: tuple[SsidSecurityConfig, ...] = ()
    led_quiet_mode: bool | None = None
    client_traffic: Any = None

    @property
    def all_ssids(self) -> list[str]:
        """Return deduplicated sorted SSIDs from `show network` and `show clients`."""
        ssids: set[str] = set()
        for net in self.networks:
            if net.essid and net.essid != "--":
                ssids.add(net.essid)
        for client in self.clients:
            if client.essid and client.essid != "--":
                ssids.add(client.essid)
        return sorted(ssids)


def _client_rank(client: WirelessClient) -> tuple[int, int, int]:
    """Rank duplicate roaming client rows: valid IP > stronger SNR > higher speed."""
    has_ip = 1 if client.ip_address not in ("", "0.0.0.0", "--") else 0
    return (has_ip, client.signal if client.signal is not None else -1, client.speed_mbps if client.speed_mbps is not None else -1)


def merge_snapshots(
    node_results: list[tuple[dict[str, Any], ClusterSnapshot | None]],
    site_name: str,
    fetched_at: datetime,
) -> ClusterSnapshot:
    """Merge independent standalone AP snapshots into one unified Multi-AP snapshot."""
    first_summary: ClusterSummary | None = None
    merged_aps: dict[str, AccessPoint] = {}
    merged_networks: dict[str, WirelessNetwork] = {}
    merged_clients: dict[str, WirelessClient] = {}
    fw_infos: list[FirmwareImageInfo] = []
    first_fw_check: FirmwareCheckResult | None = None
    node_cluster_stats: list[ClusterTrafficStats] = []
    merged_ssid_configs: dict[str, SsidSecurityConfig] = {}
    led_quiet_values: list[bool] = []

    for node, snap in node_results:
        host = str(node.get("host", "")).strip()
        persisted_ap_id = str(node.get("ap_id") or host).strip()
        persisted_name = str(node.get("name") or host).strip()

        if snap is None:
            merged_aps.setdefault(
                persisted_ap_id,
                AccessPoint(
                    name=persisted_name,
                    ip_address=host,
                    serial=persisted_ap_id,
                    model="",
                    clients=0,
                    is_conductor=False,
                    online=False,
                ),
            )
            continue

        if first_summary is None:
            first_summary = snap.summary
        if snap.firmware_info is not None:
            fw_infos.append(snap.firmware_info)
        if first_fw_check is None and snap.firmware_check is not None:
            first_fw_check = snap.firmware_check
        if snap.cluster_stats is not None:
            node_cluster_stats.append(snap.cluster_stats)
        for scfg in snap.ssid_configs:
            prev_cfg = merged_ssid_configs.get(scfg.profile_name)
            if prev_cfg is None or (not prev_cfg.passphrase and scfg.passphrase):
                merged_ssid_configs[scfg.profile_name] = scfg
        if snap.led_quiet_mode is not None:
            led_quiet_values.append(snap.led_quiet_mode)

        if snap.access_points:
            for ap in snap.access_points:
                merged_aps[ap.stable_id] = ap
        else:
            merged_aps.setdefault(
                persisted_ap_id,
                AccessPoint(
                    name=snap.summary.name or persisted_name,
                    ip_address=snap.summary.ip_address or host,
                    serial=persisted_ap_id,
                    model="",
                    clients=len(snap.clients),
                    is_conductor=False,
                    online=True,
                    sw_version=snap.summary.version,
                ),
            )

        for net in snap.networks:
            if net.essid and net.essid not in merged_networks:
                merged_networks[net.essid] = net

        for client in snap.clients:
            mac = normalize_mac(client.mac)
            existing = merged_clients.get(mac)
            if existing is None or _client_rank(client) > _client_rank(existing):
                merged_clients[mac] = client

    # Recompute accurate client counts per SSID across deduplicated clients
    ssid_counts: dict[str, int] = {}
    for client in merged_clients.values():
        if client.essid and client.essid != "--":
            ssid_counts[client.essid] = ssid_counts.get(client.essid, 0) + 1

    final_networks: list[WirelessNetwork] = []
    seen_essids: set[str] = set()
    for essid, net in merged_networks.items():
        seen_essids.add(essid)
        final_networks.append(
            WirelessNetwork(
                profile_name=net.profile_name,
                essid=essid,
                clients=ssid_counts.get(essid, 0),
                network_type=net.network_type,
                band=net.band,
                status=net.status,
                active=net.active,
                key_management=net.key_management,
                vlan=net.vlan,
            )
        )
    for essid, count in sorted(ssid_counts.items()):
        if essid not in seen_essids:
            final_networks.append(WirelessNetwork(profile_name=essid, essid=essid, clients=count))

    summary = ClusterSummary(
        name=site_name,
        vc_ip=None,
        conductor_ip=None,
        ip_address=first_summary.ip_address if first_summary else None,
        version=first_summary.version if first_summary else None,
        domain=first_summary.domain if first_summary else None,
        managed_via=first_summary.managed_via if first_summary else None,
    )

    merged_fw_info: FirmwareImageInfo | None = None
    if fw_infos:
        all_classes: list[str] = []
        all_statuses: list[ApUpgradeEntry] = []
        for info in fw_infos:
            for cls in info.image_classes:
                if cls not in all_classes:
                    all_classes.append(cls)
            all_statuses.extend(info.ap_statuses)
        lead = fw_infos[0]
        merged_fw_info = FirmwareImageInfo(
            primary_version=lead.primary_version,
            primary_build_time=lead.primary_build_time,
            backup_version=lead.backup_version,
            backup_build_time=lead.backup_build_time,
            image_classes=tuple(all_classes),
            model_version_line=lead.model_version_line,
            last_reboot_cause=lead.last_reboot_cause,
            upgrade_in_progress=any(info.upgrade_in_progress for info in fw_infos),
            auto_reboot=lead.auto_reboot,
            ap_statuses=tuple(all_statuses),
        )

    merged_stats: ClusterTrafficStats | None = None
    if node_cluster_stats:
        in_vals = [s.throughput_in_bps for s in node_cluster_stats if s.throughput_in_bps is not None]
        out_vals = [s.throughput_out_bps for s in node_cluster_stats if s.throughput_out_bps is not None]
        fin_vals = [s.frames_in_fps for s in node_cluster_stats if s.frames_in_fps is not None]
        fout_vals = [s.frames_out_fps for s in node_cluster_stats if s.frames_out_fps is not None]
        merged_stats = ClusterTrafficStats(
            throughput_in_bps=sum(in_vals) if in_vals else None,
            throughput_out_bps=sum(out_vals) if out_vals else None,
            frames_in_fps=sum(fin_vals) if fin_vals else None,
            frames_out_fps=sum(fout_vals) if fout_vals else None,
        )

    merged_led_quiet: bool | None = None
    if led_quiet_values:
        merged_led_quiet = any(led_quiet_values)

    return ClusterSnapshot(
        summary=summary,
        networks=final_networks,
        access_points=list(merged_aps.values()),
        clients=list(merged_clients.values()),
        fetched_at=fetched_at,
        master_ap_name=None,
        firmware_info=merged_fw_info,
        firmware_check=first_fw_check,
        cluster_stats=merged_stats,
        ssid_configs=tuple(merged_ssid_configs.values()),
        led_quiet_mode=merged_led_quiet,
    )
