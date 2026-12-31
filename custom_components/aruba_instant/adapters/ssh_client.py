# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Async SSH (`asyncssh`) interactive PTY adapter for Aruba Instant & AOS APs."""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
import ipaddress
import re
from typing import Any

import asyncssh

from ..engine.client_traffic import (
    CLIENT_TABLE_COMMAND,
    ClientTrafficSample,
    parse_client_table,
)
from ..engine.models import (
    ApHardwareStats,
    ClusterSnapshot,
    ClusterTrafficStats,
    FirmwareCheckResult,
    FirmwareImageInfo,
    SsidSecurityConfig,
)
from ..engine.parsers import (
    build_firmware_info,
    build_snapshot,
    parse_ap_stats,
    parse_cpu_memory,
    parse_global_stats,
    parse_interface_counters,
    parse_led_quiet_mode,
    parse_ssid_security_configs,
)
from ..engine.qr import validate_wpa_passphrase
from ..ports.cluster_client import (
    ArubaAuthError,
    ArubaClientError,
    ArubaConnectionError,
    ArubaReadOnlyCliError,
    BaseArubaClusterClient,
)

# Line-anchored prompt matching typical Aruba CLI prompts (including long `(SSID Profile "...") # ` sub-modes)
_PROMPT_RE = re.compile(r"(?:^|[\r\n])[^\s#>][^\r\n#>]{0,127}(?:\([a-zA-Z0-9_-]+\))?\s*[#>]\s*$")
_CONFIRM_YN_RE = re.compile(r"\(y/n\)\s*:?\s*$", re.IGNORECASE)
_INVALID_CLI_ARG_RE = re.compile(r"[\r\n\"';|]")
_VC_VIP_RETRY_POLLS = 20
_CLI_ERROR_RE = re.compile(
    r"(?:invalid input|incomplete command|cannot|not allowed|read-only|error:|permission denied)",
    re.IGNORECASE,
)

_LEGACY_KEX_ALGS = (
    "curve25519-sha256",
    "curve25519-sha256@libssh.org",
    "ecdh-sha2-nistp256",
    "ecdh-sha2-nistp384",
    "diffie-hellman-group-exchange-sha256",
    "diffie-hellman-group14-sha256",
    "diffie-hellman-group14-sha1",
    "diffie-hellman-group1-sha1",
)
_LEGACY_HOST_KEY_ALGS = (
    "ssh-ed25519",
    "ecdsa-sha2-nistp256",
    "rsa-sha2-512",
    "rsa-sha2-256",
    "ssh-rsa",
)


async def _read_until_prompt(
    process: Any,
    timeout: float,
    host: str,
) -> str:
    """Read stdout from interactive SSH PTY until a line-anchored Aruba CLI prompt appears."""
    chunks: list[str] = []
    tail_window = ""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout

    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise ArubaConnectionError(
                f"Timed out waiting for Aruba CLI prompt on {host}",
                host=host,
            )
        try:
            chunk = await asyncio.wait_for(process.stdout.read(4096), timeout=remaining)
        except asyncio.TimeoutError as exc:
            raise ArubaConnectionError(
                f"SSH read timeout waiting for prompt on {host}",
                host=host,
            ) from exc
        except UnicodeDecodeError as exc:
            raise ArubaConnectionError(
                f"SSH encoding error reading from {host}: {exc}",
                host=host,
            ) from exc

        if not chunk:
            if _PROMPT_RE.search(tail_window):
                return "".join(chunks)
            raise ArubaConnectionError(
                f"SSH PTY stream closed unexpectedly on {host}",
                host=host,
            )

        chunks.append(chunk)
        # Keep only last 256 chars for O(1) prompt detection on long command outputs
        tail_window = (tail_window + chunk)[-256:]
        if _PROMPT_RE.search(tail_window):
            return "".join(chunks)


async def _safe_close_ssh(conn: Any, process: Any) -> None:
    """Close SSH process and transport safely with bounded wait timeout."""
    if process is not None:
        try:
            process.close()
        except Exception:
            pass
    if conn is not None:
        try:
            conn.close()
            await asyncio.wait_for(conn.wait_closed(), timeout=3.0)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


def _is_usable_ip(value: str) -> bool:
    """Return True if value is a usable IPv4/IPv6 literal."""
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return False
    return not (addr.is_unspecified or addr.is_loopback or addr.is_multicast or addr.is_link_local)


class ArubaSshClient(BaseArubaClusterClient):
    """Async SSH (`asyncssh`) interactive PTY adapter for Aruba Instant & AOS APs."""

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        port: int = 22,
        legacy_ssh: bool = False,
        timeout: float = 20.0,
    ) -> None:
        self.host = host.strip()
        self.username = username
        self.password = password
        self.port = port
        self.legacy_ssh = legacy_ssh
        self.timeout = timeout
        self._active_host: str = self.host
        self._local_ap_ip: str | None = None
        self._known_peer_ips: list[str] = [self.host] if _is_usable_ip(self.host) else []
        self._unusable_vc_ips: set[str] = set()
        self._vc_vip_failures: dict[str, int] = {}
        self._vc_vip_cooldown: dict[str, int] = {}
        self._last_led_quiet_mode: bool | None = None
        self._lock = asyncio.Lock()

    @property
    def active_host(self) -> str:
        """Return currently targeted SSH host."""
        return self._active_host

    def set_known_peer_ips(self, peer_ips: Iterable[str]) -> None:
        """Merge known cluster AP IPs for SSH peer failover."""
        seen = set(self._known_peer_ips)
        for raw_ip in peer_ips:
            ip_str = str(raw_ip or "").strip()
            if ip_str and _is_usable_ip(ip_str) and ip_str not in seen:
                self._known_peer_ips.append(ip_str)
                seen.add(ip_str)

    def get_known_peer_ips(self) -> list[str]:
        """Return known cluster AP IPs discovered so far."""
        return list(self._known_peer_ips)

    def get_vc_vip_failure_count(self, vc_ip: str) -> int:
        """Return consecutive connection failure count for an advertised VC VIP."""
        return self._vc_vip_failures.get(vc_ip.strip(), 0)

    async def _connect_single(self, target_host: str) -> Any:
        """Open an `asyncssh` connection to a single target with legacy KEX fallback."""
        kwargs: dict[str, Any] = {
            "host": target_host,
            "port": self.port,
            "username": self.username,
            "password": self.password,
            "known_hosts": None,
            "config": (),
            "encoding": "utf-8",
            "errors": "replace",
            "login_timeout": self.timeout,
            "connect_timeout": self.timeout,
        }
        if self.legacy_ssh:
            kwargs["kex_algs"] = _LEGACY_KEX_ALGS
            kwargs["server_host_key_algs"] = _LEGACY_HOST_KEY_ALGS

        async def _dial(dial_kwargs: dict[str, Any]) -> Any:
            return await asyncio.wait_for(
                asyncssh.connect(**dial_kwargs),
                timeout=self.timeout + 2.0,
            )

        try:
            return await _dial(kwargs)
        except asyncssh.PermissionDenied as exc:
            raise ArubaAuthError(
                f"SSH authentication failed for {target_host}: {exc}",
                host=target_host,
            ) from exc
        except asyncssh.KeyExchangeFailed as exc:
            if not self.legacy_ssh:
                retry_kwargs = dict(kwargs)
                retry_kwargs["kex_algs"] = _LEGACY_KEX_ALGS
                retry_kwargs["server_host_key_algs"] = _LEGACY_HOST_KEY_ALGS
                try:
                    return await _dial(retry_kwargs)
                except asyncssh.PermissionDenied as auth_exc:
                    raise ArubaAuthError(
                        f"SSH authentication failed for {target_host}: {auth_exc}",
                        host=target_host,
                    ) from auth_exc
                except (asyncssh.Error, OSError, asyncio.TimeoutError) as retry_exc:
                    raise ArubaConnectionError(
                        f"SSH legacy KEX connection failed for {target_host}: {retry_exc}",
                        host=target_host,
                    ) from retry_exc
            raise ArubaConnectionError(
                f"SSH key exchange failed for {target_host}: {exc}",
                host=target_host,
            ) from exc
        except (asyncssh.Error, OSError, asyncio.TimeoutError, UnicodeDecodeError) as exc:
            raise ArubaConnectionError(
                f"SSH connection error to {target_host}:{self.port}: {exc}",
                host=target_host,
            ) from exc

    async def _connect(self) -> Any:
        """Connect to active host or fail over through known cluster peer IPs."""
        primary_candidates: list[str] = []
        deferred_candidates: list[str] = []
        seen: set[str] = set()
        for raw in (self._active_host, self.host, *self._known_peer_ips):
            clean = (raw or "").strip()
            if not clean or clean in seen:
                continue
            seen.add(clean)
            if clean in self._unusable_vc_ips and clean != self._active_host:
                deferred_candidates.append(clean)
            else:
                primary_candidates.append(clean)
        candidates = [*primary_candidates, *deferred_candidates]

        last_exc: ArubaConnectionError | None = None
        for target in candidates:
            try:
                conn = await self._connect_single(target)
                self._active_host = target
                self._unusable_vc_ips.discard(target)
                self._vc_vip_failures.pop(target, None)
                self._vc_vip_cooldown.pop(target, None)
                return conn
            except ArubaAuthError:
                raise
            except ArubaConnectionError as exc:
                if _is_usable_ip(target):
                    self._unusable_vc_ips.add(target)
                    self._vc_vip_failures[target] = self._vc_vip_failures.get(target, 0) + 1
                    self._vc_vip_cooldown[target] = _VC_VIP_RETRY_POLLS
                last_exc = exc

        assert last_exc is not None
        raise last_exc

    async def _run_pty_commands(self, commands: list[str]) -> dict[str, str]:
        """Open wide interactive PTY, disable paging, and run a command sequence."""
        conn = await self._connect()
        process: Any = None
        outputs: dict[str, str] = {}
        try:
            process = await asyncio.wait_for(
                conn.create_process(
                    term_type="vt100",
                    term_size=(512, 1000),
                ),
                timeout=self.timeout,
            )
            await _read_until_prompt(process, self.timeout, self.host)

            process.stdin.write("no paging\n")
            await _read_until_prompt(process, self.timeout, self.host)

            for cmd in commands:
                process.stdin.write(f"{cmd}\n")
                outputs[cmd] = await _read_until_prompt(process, self.timeout, self.host)

            process.stdin.write("exit\n")
            return outputs
        finally:
            await _safe_close_ssh(conn, process)

    async def async_fetch_snapshot(self) -> ClusterSnapshot:
        """Fetch read-only show commands over an interactive SSH PTY."""
        async with self._lock:
            outputs = await self._run_pty_commands(
                ["show summary", "show network", "show aps", "show clients"]
            )
            snapshot = build_snapshot(
                summary_raw=outputs["show summary"],
                networks_raw=outputs["show network"],
                aps_raw=outputs["show aps"],
                clients_raw=outputs["show clients"],
                fetched_at=datetime.now(timezone.utc),
            )
            if snapshot.summary.ip_address and snapshot.summary.ip_address not in ("-", "--"):
                self._local_ap_ip = snapshot.summary.ip_address
            discovered_ips: list[str] = [
                ap.ip_address for ap in snapshot.access_points if ap.ip_address
            ]
            if snapshot.summary.conductor_ip:
                discovered_ips.append(snapshot.summary.conductor_ip)
            if snapshot.summary.vc_ip:
                discovered_ips.append(snapshot.summary.vc_ip)
            self.set_known_peer_ips(discovered_ips)
            dns_to_vc_vip = not _is_usable_ip(self._active_host) and self._local_ap_ip == snapshot.summary.vc_ip
            vc_ip = snapshot.summary.vc_ip
            conductor_ip = snapshot.summary.conductor_ip
            if vc_ip and vc_ip in self._unusable_vc_ips:
                remaining = self._vc_vip_cooldown.get(vc_ip, _VC_VIP_RETRY_POLLS) - 1
                if remaining <= 0:
                    self._unusable_vc_ips.discard(vc_ip)
                    self._vc_vip_cooldown.pop(vc_ip, None)
                else:
                    self._vc_vip_cooldown[vc_ip] = remaining
            if vc_ip and self._active_host == vc_ip:
                self._vc_vip_failures.pop(vc_ip, None)
                self._vc_vip_cooldown.pop(vc_ip, None)
            if not dns_to_vc_vip:
                if vc_ip and _is_usable_ip(vc_ip) and vc_ip not in self._unusable_vc_ips:
                    self._active_host = vc_ip
                elif (
                    conductor_ip
                    and _is_usable_ip(conductor_ip)
                    and self._active_host != conductor_ip
                ):
                    self._active_host = conductor_ip
                    if len(snapshot.access_points) <= 1:
                        outputs = await self._run_pty_commands(
                            ["show summary", "show network", "show aps", "show clients"]
                        )
                        snapshot = build_snapshot(
                            summary_raw=outputs["show summary"],
                            networks_raw=outputs["show network"],
                            aps_raw=outputs["show aps"],
                            clients_raw=outputs["show clients"],
                            fetched_at=datetime.now(timezone.utc),
                        )
                        if snapshot.summary.ip_address and snapshot.summary.ip_address not in ("-", "--"):
                            self._local_ap_ip = snapshot.summary.ip_address
                        self.set_known_peer_ips(
                            ap.ip_address for ap in snapshot.access_points if ap.ip_address
                        )
            return snapshot

    async def async_enable_rest_api(self) -> None:
        """Explicitly enable `allow-rest-api` over SSH ONLY after user confirmation."""
        async with self._lock:
            conn = await self._connect()
            process: Any = None
            try:
                process = await asyncio.wait_for(
                    conn.create_process(
                        term_type="vt100",
                        term_size=(512, 1000),
                    ),
                    timeout=self.timeout,
                )
                banner = await _read_until_prompt(process, self.timeout, self.host)
                if banner.rstrip().endswith(">"):
                    raise ArubaReadOnlyCliError(
                        f"Account on {self.host} lacks privileged '#' enable mode",
                        host=self.host,
                    )

                for cmd in (
                    "configure terminal",
                    "allow-rest-api",
                    "end",
                    "commit apply",
                    "write memory",
                ):
                    process.stdin.write(f"{cmd}\n")
                    out = await _read_until_prompt(process, self.timeout, self.host)
                    if _CLI_ERROR_RE.search(out):
                        raise ArubaReadOnlyCliError(
                            f"CLI rejected '{cmd}' on {self.host}: {out.strip()[:200]}",
                            host=self.host,
                        )
                process.stdin.write("exit\n")
            finally:
                await _safe_close_ssh(conn, process)

    async def async_close(self) -> None:
        """No persistent socket held between polls."""
        return None

    async def _run_privileged_commands(
        self, commands: list[str], *, target_host: str | None = None
    ) -> list[str]:
        """Open a privileged `#` SSH PTY, validate each command, and return outputs."""
        conn = (
            await self._connect_single(target_host)
            if target_host is not None
            else await self._connect()
        )
        dial_label = target_host or self.host
        process: Any = None
        outputs: list[str] = []
        try:
            process = await asyncio.wait_for(
                conn.create_process(
                    term_type="vt100",
                    term_size=(512, 1000),
                ),
                timeout=self.timeout,
            )
            banner = await _read_until_prompt(process, self.timeout, dial_label)
            if banner.rstrip().endswith(">"):
                raise ArubaReadOnlyCliError(
                    f"Account on {dial_label} lacks privileged '#' enable mode",
                    host=dial_label,
                )

            for cmd in commands:
                process.stdin.write(f"{cmd}\n")
                out = await _read_until_prompt(process, self.timeout, dial_label)
                outputs.append(out)
                if _CLI_ERROR_RE.search(out):
                    raise ArubaReadOnlyCliError(
                        f"CLI rejected '{cmd}' on {dial_label}: {out.strip()[:200]}",
                        host=dial_label,
                    )
            process.stdin.write("exit\n")
            return outputs
        finally:
            await _safe_close_ssh(conn, process)

    async def _run_pty_commands_on_host(
        self,
        target_host: str,
        commands: list[str],
    ) -> dict[str, str]:
        """Run read-only PTY commands directly on a specific cluster member IP."""
        conn = await self._connect_single(target_host)
        process: Any = None
        outputs: dict[str, str] = {}
        try:
            process = await asyncio.wait_for(
                conn.create_process(
                    term_type="vt100",
                    term_size=(512, 1000),
                ),
                timeout=self.timeout,
            )
            await _read_until_prompt(process, self.timeout, target_host)
            process.stdin.write("no paging\n")
            await _read_until_prompt(process, self.timeout, target_host)
            for cmd in commands:
                process.stdin.write(f"{cmd}\n")
                outputs[cmd] = await _read_until_prompt(process, self.timeout, target_host)
            process.stdin.write("exit\n")
            return outputs
        finally:
            await _safe_close_ssh(conn, process)

    async def async_fetch_firmware_details(
        self,
    ) -> tuple[FirmwareImageInfo | None, FirmwareCheckResult | None]:
        """Fetch firmware partition, reboot cause, upgrade status, and allowlist over SSH."""
        async with self._lock:
            outputs = await self._run_pty_commands(
                ["show image version", "show version", "show upgrade info", "show allowed-aps"]
            )
            return (
                build_firmware_info(
                    outputs.get("show image version", ""),
                    outputs.get("show version", ""),
                    outputs.get("show upgrade info", ""),
                    outputs.get("show allowed-aps", ""),
                ),
                None,
            )

    async def async_fetch_telemetry_stats(
        self,
        ap_ips: Iterable[str],
    ) -> tuple[ClusterTrafficStats | None, dict[str, ApHardwareStats]]:
        """Fetch 60s cluster traffic and per-AP CPU/memory/interference stats over SSH."""
        clean_ips: list[str] = []
        for raw_ip in ap_ips:
            cand = str(raw_ip or "").rstrip("*").strip()
            if cand and _is_usable_ip(cand) and cand not in clean_ips:
                clean_ips.append(cand)

        async with self._lock:
            cmds = ["show stats global", *(f"show stats ap {ip}" for ip in clean_ips)]
            if len(clean_ips) <= 1:
                cmds.extend(["show cpu", "show memory"])
            outputs = await self._run_pty_commands(cmds)
            cluster_stats = parse_global_stats(outputs.get("show stats global", ""))

            ap_stats_by_ip: dict[str, ApHardwareStats] = {}
            local_ip = (
                self._local_ap_ip
                or (self._active_host if _is_usable_ip(self._active_host) else None)
                or (clean_ips[0] if len(clean_ips) == 1 else None)
            )
            for ip_addr in clean_ips:
                parsed = parse_ap_stats(
                    outputs.get(f"show stats ap {ip_addr}", ""),
                    ip_address=ip_addr,
                )
                if parsed is None:
                    if ip_addr == local_ip:
                        if "show cpu" not in outputs:
                            outputs.update(
                                await self._run_pty_commands(["show cpu", "show memory"])
                            )
                        cpu_pct, mem_mb = parse_cpu_memory(
                            outputs.get("show cpu", ""),
                            outputs.get("show memory", ""),
                        )
                    else:
                        try:
                            member_out = await self._run_pty_commands_on_host(
                                ip_addr, ["show cpu", "show memory"]
                            )
                            cpu_pct, mem_mb = parse_cpu_memory(
                                member_out.get("show cpu", ""),
                                member_out.get("show memory", ""),
                            )
                        except ArubaClientError:
                            cpu_pct, mem_mb = None, None
                    if cpu_pct is not None or mem_mb is not None:
                        parsed = ApHardwareStats(
                            ip_address=ip_addr,
                            cpu_utilization=cpu_pct,
                            memory_free_mb=mem_mb,
                        )
                if parsed is not None:
                    ap_stats_by_ip[ip_addr] = parsed

            return cluster_stats, ap_stats_by_ip

    async def async_fetch_interface_and_wlan_details(
        self,
        ap_ips: Iterable[str],
        preferred_ports: dict[str, str] | None = None,
    ) -> tuple[dict[str, dict[str, Any]], tuple[SsidSecurityConfig, ...]]:
        """Fetch 300s per-AP Ethernet uplink counters and WLAN SSID configs over SSH."""
        clean_ips: list[str] = []
        for raw_ip in ap_ips:
            cand = str(raw_ip or "").rstrip("*").strip()
            if cand and _is_usable_ip(cand) and cand not in clean_ips:
                clean_ips.append(cand)
        ports_map = preferred_ports or {}

        async with self._lock:
            outputs = await self._run_pty_commands(
                ["show interface counters", "show running-config no-encrypt"]
            )
            run_cfg = outputs.get("show running-config no-encrypt", "")
            ssid_configs = parse_ssid_security_configs(run_cfg)
            led_mode = parse_led_quiet_mode(run_cfg)
            if led_mode is not None:
                self._last_led_quiet_mode = led_mode
            iface_by_ip: dict[str, dict[str, Any]] = {}
            local_ip = (
                self._local_ap_ip
                or (self._active_host if _is_usable_ip(self._active_host) else None)
                or (clean_ips[0] if len(clean_ips) == 1 else None)
            )
            if local_ip and (not clean_ips or local_ip in clean_ips):
                parsed_local = parse_interface_counters(
                    outputs.get("show interface counters", ""),
                    preferred_port=ports_map.get(local_ip),
                )
                if parsed_local:
                    iface_by_ip[local_ip] = parsed_local

            for ip_addr in clean_ips:
                if ip_addr == local_ip or ip_addr in iface_by_ip:
                    continue
                try:
                    member_out = await self._run_pty_commands_on_host(
                        ip_addr, ["show interface counters"]
                    )
                except ArubaClientError:
                    continue
                parsed_member = parse_interface_counters(
                    member_out.get("show interface counters", ""),
                    preferred_port=ports_map.get(ip_addr),
                )
                if parsed_member:
                    iface_by_ip[ip_addr] = parsed_member

            return iface_by_ip, ssid_configs

    async def async_set_ssid_enabled(self, profile_name: str, enabled: bool) -> None:
        """Enable or disable a WLAN SSID profile via privileged SSH CLI."""
        profile = profile_name.strip()
        if not profile or _INVALID_CLI_ARG_RE.search(profile):
            raise ArubaConnectionError(f"Invalid SSID profile name: {profile_name!r}", host=self.host)
        action_cmd = "enable" if enabled else "disable"
        async with self._lock:
            await self._run_privileged_commands(
                [
                    "configure terminal",
                    f'wlan ssid-profile "{profile}"',
                    action_cmd,
                    "end",
                    "commit apply",
                    "write memory",
                ]
            )

    async def async_set_ssid_password(self, profile_name: str, passphrase: str) -> None:
        """Update a WLAN SSID profile WPA passphrase via privileged SSH CLI."""
        profile = profile_name.strip()
        if not profile or _INVALID_CLI_ARG_RE.search(profile):
            raise ArubaConnectionError(f"Invalid SSID profile name: {profile_name!r}", host=self.host)
        try:
            clean_pw = validate_wpa_passphrase(passphrase)
        except ValueError as exc:
            raise ArubaConnectionError(str(exc), host=self.host) from exc

        async with self._lock:
            await self._run_privileged_commands(
                [
                    "configure terminal",
                    f'wlan ssid-profile "{profile}"',
                    f'wpa-passphrase "{clean_pw}"',
                    "end",
                    "commit apply",
                    "write memory",
                ]
            )

    async def async_reboot_ap(self, ap_ip: str) -> None:
        """Reboot the target SSH AP directly without cluster failover."""
        target = ap_ip.strip()
        if target and _INVALID_CLI_ARG_RE.search(target):
            raise ArubaConnectionError(f"Invalid AP IP address: {ap_ip!r}", host=self.host)
        allowed_targets = {self.host, *self._known_peer_ips}
        if self._local_ap_ip:
            allowed_targets.add(self._local_ap_ip)
        if target and target not in allowed_targets:
            raise ArubaReadOnlyCliError(
                f"SSH reload on {self.host} cannot target cluster member {target}; enable HTTPS REST (:4343)",
                host=self.host,
            )
        if target and self._local_ap_ip and target == self._local_ap_ip and not _is_usable_ip(self.host):
            dial_host = self.host
        else:
            dial_host = target or self.host
        async with self._lock:
            conn = await self._connect_single(dial_host)
            process: Any = None
            try:
                process = await asyncio.wait_for(
                    conn.create_process(
                        term_type="vt100",
                        term_size=(512, 1000),
                    ),
                    timeout=self.timeout,
                )
                banner = await _read_until_prompt(process, self.timeout, self.host)
                if banner.rstrip().endswith(">"):
                    raise ArubaReadOnlyCliError(
                        f"Account on {self.host} lacks privileged '#' enable mode",
                        host=self.host,
                    )

                process.stdin.write("reload\n")
                loop = asyncio.get_running_loop()
                deadline = loop.time() + self.timeout
                tail = ""
                while loop.time() < deadline:
                    remaining = deadline - loop.time()
                    chunk = await asyncio.wait_for(process.stdout.read(1024), timeout=remaining)
                    if not chunk:
                        break
                    tail = (tail + chunk)[-256:]
                    if _CLI_ERROR_RE.search(tail):
                        raise ArubaReadOnlyCliError(
                            f"CLI rejected 'reload' on {self.host}: {tail.strip()[:200]}",
                            host=self.host,
                        )
                    if _CONFIRM_YN_RE.search(tail):
                        process.stdin.write("y\n")
                        if hasattr(process.stdin, "drain"):
                            await asyncio.wait_for(process.stdin.drain(), timeout=2.0)
                        try:
                            await asyncio.wait_for(process.stdout.read(256), timeout=0.3)
                        except (asyncio.TimeoutError, Exception):
                            pass
                        break
                    if _PROMPT_RE.search(tail):
                        break
            finally:
                await _safe_close_ssh(conn, process)

    async def async_upgrade_firmware(
        self,
        image_url: str,
        *,
        ap_class: str | None = None,
        auto_reboot: bool = True,
    ) -> None:
        """Trigger firmware upgrade via privileged SSH CLI `upgrade-image <url>`."""
        url_clean = image_url.strip()
        if not url_clean.startswith(("http://", "https://")) or _INVALID_CLI_ARG_RE.search(url_clean):
            raise ArubaConnectionError("Firmware image URL must start with http:// or https://", host=self.host)
        async with self._lock:
            await self._run_privileged_commands([f"upgrade-image {url_clean}"])

    def get_led_quiet_mode(self) -> bool | None:
        """Return latest parsed cluster LED quiet mode (`led-off`) if known."""
        return self._last_led_quiet_mode

    async def async_set_led_quiet_mode(self, enabled: bool) -> None:
        """Toggle cluster AP LED quiet mode (`led-off` / `no led-off`) via privileged SSH CLI."""
        cmd = "led-off" if enabled else "no led-off"
        async with self._lock:
            await self._run_privileged_commands(
                [
                    "configure terminal",
                    cmd,
                    "end",
                    "commit apply",
                    "write memory",
                ]
            )
            self._last_led_quiet_mode = enabled

    async def async_set_ap_led_blink(self, ap_ip: str, blinking: bool) -> None:
        """Toggle physical identify/blink LED mode (`ap-leds blink/normal`) on a single AP."""
        target = str(ap_ip or "").strip()
        if not target or _INVALID_CLI_ARG_RE.search(target):
            raise ArubaConnectionError(
                f"Invalid target AP IP for LED blink: {ap_ip!r}", host=self.host
            )
        cmd = "ap-leds blink" if blinking else "ap-leds normal"
        dial_host = (
            self.host
            if self._local_ap_ip and target == self._local_ap_ip and not _is_usable_ip(self.host)
            else target
        )
        async with self._lock:
            await self._run_privileged_commands([cmd], target_host=dial_host)

    async def async_fetch_client_traffic(
        self,
        ap_targets: Mapping[str, str],
    ) -> tuple[dict[str, list[ClientTrafficSample]], list[str]]:
        """Fetch per-AP client traffic counters over SSH CLI."""
        per_ap: dict[str, list[ClientTrafficSample]] = {}
        failed: list[str] = []
        async with self._lock:
            local_ip = (
                self._local_ap_ip
                or (self._active_host if _is_usable_ip(self._active_host) else None)
            )
            for ap_name, raw_ip in ap_targets.items():
                ap_ip = str(raw_ip or "").rstrip("*").strip()
                if not ap_ip or not _is_usable_ip(ap_ip):
                    continue
                try:
                    if (
                        local_ip is None
                        or ap_ip == local_ip
                        or (len(ap_targets) == 1 and not _is_usable_ip(self.host))
                    ):
                        cmd_outputs = await self._run_pty_commands([CLIENT_TABLE_COMMAND])
                    else:
                        cmd_outputs = await self._run_pty_commands_on_host(
                            ap_ip, [CLIENT_TABLE_COMMAND]
                        )
                except ArubaAuthError:
                    raise
                except ArubaClientError:
                    failed.append(ap_name)
                    continue
                per_ap[ap_name] = parse_client_table(
                    cmd_outputs.get(CLIENT_TABLE_COMMAND, "")
                )
        return per_ap, failed
