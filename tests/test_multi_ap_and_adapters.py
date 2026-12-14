# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for REST :4343, SSH asyncssh PTY, AutoTransport, and MultiApClusterClient."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import ipaddress
import json
import logging
from pathlib import Path
import ssl
from types import SimpleNamespace
from typing import Any

import aiohttp
import asyncssh
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import dh, rsa
from cryptography.x509.oid import NameOID
import pytest

from custom_components.aruba_instant.adapters.multi_ap_client import (
    AutoTransportClient,
    MultiApClusterClient,
)
from custom_components.aruba_instant.adapters.rest_client import ArubaRestClient
from custom_components.aruba_instant.adapters.ssh_client import ArubaSshClient
from custom_components.aruba_instant.engine.models import ClusterSnapshot
from custom_components.aruba_instant.engine.parsers import parse_clients, parse_summary
from custom_components.aruba_instant.ports.cluster_client import (
    ArubaAuthError,
    ArubaConnectionError,
    ArubaMultiAuthError,
    ArubaReadOnlyCliError,
    ArubaRestApiDisabledError,
    BaseArubaClusterClient,
)
from tests.fixtures.aruba_8_10_samples import (
    IMAGE_CHECK_SUCCESS_EMPTY_XML,
    MULTI_AP_NODE1_CLIENTS,
    MULTI_AP_NODE2_CLIENTS,
    REST_503_DISABLED_BODY,
    REST_503_SESSION_LIMIT_BODY,
    REST_LOGIN_EXPIRED_JSON,
    REST_LOGIN_SUCCESS_JSON,
    SHOW_APS_OUTPUT,
    SHOW_APS_SINGLE_SSH_RAW,
    SHOW_CLIENTS_OUTPUT,
    SHOW_CLIENTS_SSH_RAW,
    SHOW_CPU_OUTPUT,
    SHOW_IMAGE_VERSION_OUTPUT,
    SHOW_INTERFACE_COUNTERS_DEGRADED_OUTPUT,
    SHOW_INTERFACE_COUNTERS_GIGABIT_OUTPUT,
    SHOW_MEMORY_OUTPUT,
    SHOW_NETWORK_OUTPUT,
    SHOW_RUNNING_CONFIG_NO_ENCRYPT_OUTPUT,
    SHOW_STATS_AP_OUTPUT,
    SHOW_STATS_GLOBAL_OUTPUT,
    SHOW_SUMMARY_OUTPUT,
    SHOW_SUMMARY_STANDALONE_AOS10,
    SHOW_UPGRADE_INFO_OUTPUT,
    SHOW_VERSION_OUTPUT,
)


class _FakeResponse:
    def __init__(
        self,
        status: int,
        body: Any,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._body = body
        self.headers = headers or {}
        self.aexit_calls: list[tuple[Any, ...]] = []

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: Any) -> None:
        self.aexit_calls.append(args)
        return None

    async def text(self) -> str:
        if isinstance(self._body, str):
            return self._body
        return json.dumps(self._body)

    async def json(self, content_type: Any = None) -> Any:
        if isinstance(self._body, str):
            return json.loads(self._body)
        return self._body


class _FakeSession:
    def __init__(self, post_handlers: list[_FakeResponse], get_handlers: list[_FakeResponse]) -> None:
        self._posts = list(post_handlers)
        self._gets = list(get_handlers)
        self.post_calls: list[tuple[str, Any]] = []
        self.get_calls: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.post_calls.append((url, kwargs.get("json")))
        return self._posts.pop(0)

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.get_calls.append((url, dict(kwargs.get("params") or {})))
        return self._gets.pop(0)


async def test_rest_client_fetch_and_logout_lifecycle() -> None:
    session = _FakeSession(
        post_handlers=[
            _FakeResponse(200, REST_LOGIN_SUCCESS_JSON),
            _FakeResponse(200, {"Status": "Success"}),  # /rest/logout
        ],
        get_handlers=[
            _FakeResponse(200, {"Command output": SHOW_SUMMARY_OUTPUT}),
            _FakeResponse(200, {"Command output": SHOW_NETWORK_OUTPUT}),
            _FakeResponse(200, {"Command output": SHOW_APS_OUTPUT}),
            _FakeResponse(200, {"Command output": SHOW_CLIENTS_OUTPUT}),
        ],
    )
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    snap = await client.async_fetch_snapshot()

    assert snap.summary.name == "MainCluster"
    assert len(snap.access_points) == 3
    assert len(snap.clients) == 7
    assert session.get_calls[0][1]["iap_ip_addr"] == "192.0.2.10"
    assert session.get_calls[0][1]["sid"] == "test-session-token-0001"

    await client.async_close()
    assert session.post_calls[-1][0].endswith("/rest/logout")
    assert session.post_calls[-1][1] == {"sid": "test-session-token-0001"}


async def test_rest_client_distinguishes_503_disabled_vs_session_limit() -> None:
    disabled_session = _FakeSession([_FakeResponse(503, REST_503_DISABLED_BODY)], [])
    client1 = ArubaRestClient(disabled_session, "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    with pytest.raises(ArubaRestApiDisabledError) as exc1:
        await client1.async_fetch_snapshot()
    assert exc1.value.host == "192.0.2.10"

    limit_session = _FakeSession([_FakeResponse(503, REST_503_SESSION_LIMIT_BODY)], [])
    client2 = ArubaRestClient(limit_session, "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    with pytest.raises(ArubaConnectionError):
        await client2.async_fetch_snapshot()


async def test_rest_client_relogins_on_expired_sid() -> None:
    session = _FakeSession(
        post_handlers=[
            _FakeResponse(200, REST_LOGIN_SUCCESS_JSON),
            _FakeResponse(200, {"Status": "Success", "sid": "new-sid-0002"}),
        ],
        get_handlers=[
            _FakeResponse(200, REST_LOGIN_EXPIRED_JSON),
            _FakeResponse(200, {"Command output": SHOW_SUMMARY_OUTPUT}),
            _FakeResponse(200, {"Command output": SHOW_NETWORK_OUTPUT}),
            _FakeResponse(200, {"Command output": SHOW_APS_OUTPUT}),
            _FakeResponse(200, {"Command output": SHOW_CLIENTS_OUTPUT}),
        ],
    )
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    snap = await client.async_fetch_snapshot()
    assert snap.summary.name == "MainCluster"
    assert len(session.post_calls) == 2
    assert session.get_calls[-1][1]["sid"] == "new-sid-0002"


async def test_rest_client_auth_and_session_limit_classification() -> None:
    session = _FakeSession([_FakeResponse(401, "Unauthorized")], [])
    client = ArubaRestClient(session, "192.0.2.10", "admin", "bad")  # type: ignore[arg-type]
    with pytest.raises(ArubaAuthError):
        await client.async_fetch_snapshot()

    # Transient empty-sid login failure with session-limit message must raise ConnectionError, not AuthError
    limit_login = _FakeSession(
        [_FakeResponse(200, {"Status": "Failed", "Status-code": 1, "message": "Maximum number of sessions reached"})],
        [],
    )
    client_limit = ArubaRestClient(limit_login, "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    with pytest.raises(ArubaConnectionError):
        await client_limit.async_fetch_snapshot()

    # Empty Command output string returns "" rather than leaking raw JSON envelope
    empty_out_session = _FakeSession(
        [_FakeResponse(200, REST_LOGIN_SUCCESS_JSON)],
        [_FakeResponse(200, {"Status": "Success", "Command output": ""})],
    )
    client_empty = ArubaRestClient(empty_out_session, "192.0.2.10", "admin", "secret")  # type: ignore[arg-type]
    assert await client_empty._show_cmd("show clients") == ""


class _FakeSshStream:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.written: list[str] = []
        self._pending_read: str | None = None

    def write(self, data: str) -> None:
        self.written.append(data)

    async def read(self, n: int) -> str:
        if not self._responses:
            return ""
        return self._responses.pop(0)


class _FakeSshProcess:
    def __init__(self, responses: list[str]) -> None:
        self.stdout = _FakeSshStream(responses)
        self.stdin = self.stdout
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakeSshConnection:
    def __init__(self, responses: list[str]) -> None:
        self.process = _FakeSshProcess(responses)
        self.create_kwargs: dict[str, Any] = {}
        self.closed = False

    async def create_process(self, **kwargs: Any) -> _FakeSshProcess:
        self.create_kwargs = kwargs
        return self.process

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


async def test_ssh_client_wide_pty_kex_retry_and_enable_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connect_attempts: list[dict[str, Any]] = []
    fake_conn = _FakeSshConnection(
        [
            "AP-Standalone# ",
            "AP-Standalone# ",  # no paging
            SHOW_SUMMARY_STANDALONE_AOS10 + "\r\nAP-Standalone# ",
            SHOW_NETWORK_OUTPUT + "\r\nAP-Standalone# ",
            SHOW_APS_SINGLE_SSH_RAW,
            SHOW_CLIENTS_SSH_RAW,
        ]
    )

    async def fake_connect(**kwargs: Any) -> _FakeSshConnection:
        connect_attempts.append(kwargs)
        if len(connect_attempts) == 1:
            raise asyncssh.KeyExchangeFailed("legacy kex")  # type: ignore[attr-defined]
        return fake_conn

    monkeypatch.setattr(asyncssh, "connect", fake_connect)

    client = ArubaSshClient("198.51.100.21", "admin", "secret")
    snap = await client.async_fetch_snapshot()
    assert len(connect_attempts) == 2
    assert connect_attempts[0]["known_hosts"] is None
    assert connect_attempts[0]["config"] == ()
    assert "diffie-hellman-group14-sha1" in connect_attempts[1]["kex_algs"]
    assert fake_conn.create_kwargs == {"term_type": "vt100", "term_size": (512, 1000)}
    assert fake_conn.process.stdin.written[0] == "no paging\n"
    assert snap.access_points[0].name == "AP-Standalone"

    # Explicit consent command execution & read-only rejection
    ro_conn = _FakeSshConnection(
        [
            "AP-Central# ",
            "AP-Central(config)# ",
            "% Invalid input detected at '^' marker.\r\nAP-Central(config)# ",
        ]
    )

    async def fake_ro_connect(**kwargs: Any) -> _FakeSshConnection:
        return ro_conn

    monkeypatch.setattr(asyncssh, "connect", fake_ro_connect)
    with pytest.raises(ArubaReadOnlyCliError):
        await client.async_enable_rest_api()


async def test_auto_transport_caches_fallback_and_never_swallows_auth() -> None:
    class _FakeNode(BaseArubaClusterClient):
        def __init__(self, outcome: Any) -> None:
            self.outcome = outcome
            self.calls = 0
            self.closed = False

        async def async_fetch_snapshot(self) -> ClusterSnapshot:
            self.calls += 1
            if isinstance(self.outcome, BaseException):
                raise self.outcome
            return self.outcome

        async def async_close(self) -> None:
            self.closed = True

    ssh_snap = ClusterSnapshot(summary=parse_summary(SHOW_SUMMARY_STANDALONE_AOS10))
    rest = _FakeNode(ArubaRestApiDisabledError("disabled", host="192.0.2.10"))
    ssh = _FakeNode(ssh_snap)
    auto = AutoTransportClient(rest, ssh)  # type: ignore[arg-type]

    assert await auto.async_fetch_snapshot() is ssh_snap
    assert auto.active_transport == "ssh"
    # Permanent REST disabled keeps using SSH without hitting REST 503 again
    assert await auto.async_fetch_snapshot() is ssh_snap
    assert rest.calls == 1
    assert ssh.calls == 2

    # When fallback_on_rest_disabled=False (ConfigFlow probe), 503 disabled re-raises
    strict_auto = AutoTransportClient(rest, ssh, fallback_on_rest_disabled=False)  # type: ignore[arg-type]
    with pytest.raises(ArubaRestApiDisabledError):
        await strict_auto.async_fetch_snapshot()

    # Transient ArubaConnectionError recovers back to REST after cooldown
    transient_rest = _FakeNode(ArubaConnectionError("transient timeout", host="192.0.2.10"))
    transient_auto = AutoTransportClient(transient_rest, ssh)  # type: ignore[arg-type]
    assert await transient_auto.async_fetch_snapshot() is ssh_snap
    transient_rest.outcome = ssh_snap
    transient_auto._ssh_cooldown_remaining = 0
    assert await transient_auto.async_fetch_snapshot() is ssh_snap
    assert transient_rest.calls == 2

    bad_rest = _FakeNode(ArubaAuthError("bad auth", host="192.0.2.10"))
    good_ssh = _FakeNode(ssh_snap)
    auto_auth = AutoTransportClient(bad_rest, good_ssh)  # type: ignore[arg-type]
    with pytest.raises(ArubaAuthError):
        await auto_auth.async_fetch_snapshot()
    assert good_ssh.calls == 0


async def test_multi_ap_cluster_client_partial_outage_and_auth_error() -> None:
    class _StubClient(BaseArubaClusterClient):
        def __init__(self, outcome: Any) -> None:
            self.outcome = outcome
            self.closed = False

        async def async_fetch_snapshot(self) -> ClusterSnapshot:
            if isinstance(self.outcome, BaseException):
                raise self.outcome
            return self.outcome

        async def async_close(self) -> None:
            self.closed = True

    s1 = ClusterSnapshot(
        summary=parse_summary(SHOW_SUMMARY_STANDALONE_AOS10),
        clients=parse_clients(MULTI_AP_NODE1_CLIENTS),
    )
    s2 = ClusterSnapshot(
        summary=parse_summary(SHOW_SUMMARY_STANDALONE_AOS10),
        clients=parse_clients(MULTI_AP_NODE2_CLIENTS),
    )
    nodes = [
        {"host": "198.51.100.31", "ap_id": "SN1", "name": "AP-1"},
        {"host": "198.51.100.32", "ap_id": "SN2", "name": "AP-2"},
        {"host": "198.51.100.33", "ap_id": "SN3", "name": "AP-3"},
    ]

    # 1 of 3 APs offline -> succeeds with merged clients + offline AP record
    pool = MultiApClusterClient(
        session=None,  # type: ignore[arg-type]
        nodes=nodes,
        site_name="Campus",
        node_clients=[
            _StubClient(s1),
            _StubClient(s2),
            _StubClient(ArubaConnectionError("timeout", host="198.51.100.33")),
        ],
    )
    merged = await pool.async_fetch_snapshot()
    assert len(merged.clients) == 1
    assert merged.clients[0].access_point == "AP-Standalone-2"
    offline_ap = next(ap for ap in merged.access_points if ap.serial == "SN3")
    assert offline_ap.online is False
    await pool.async_close()

    # Auth rejection on AP 2 -> ArubaMultiAuthError naming AP 2
    auth_pool = MultiApClusterClient(
        session=None,  # type: ignore[arg-type]
        nodes=nodes[:2],
        site_name="Campus",
        node_clients=[
            _StubClient(s1),
            _StubClient(ArubaAuthError("rejected", host="198.51.100.32")),
        ],
    )
    with pytest.raises(ArubaMultiAuthError) as exc:
        await auth_pool.async_fetch_snapshot()
    assert exc.value.failed_hosts == ["198.51.100.32"]


async def test_rest_and_ssh_firmware_and_write_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    posts: list[tuple[str, Any, Any]] = []

    class _FirmwareSession:
        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            posts.append((url, kwargs.get("params"), kwargs.get("json")))
            if url.endswith("/rest/login"):
                return _FakeResponse(200, REST_LOGIN_SUCCESS_JSON)
            return _FakeResponse(200, {"Status": "Success", "Status-code": 0})

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            if url.endswith("/swarm.cgi"):
                return _FakeResponse(200, IMAGE_CHECK_SUCCESS_EMPTY_XML)
            cmd = (kwargs.get("params") or {}).get("cmd", "")
            if cmd == "show image version":
                return _FakeResponse(200, {"Command output": SHOW_IMAGE_VERSION_OUTPUT})
            if cmd == "show version":
                return _FakeResponse(200, {"Command output": SHOW_VERSION_OUTPUT})
            if cmd == "show upgrade info":
                return _FakeResponse(200, {"Command output": SHOW_UPGRADE_INFO_OUTPUT})
            return _FakeResponse(200, {"Command output": ""})

    client = ArubaRestClient(_FirmwareSession(), "192.0.2.10", "admin", "pw")  # type: ignore[arg-type]
    fw_info, fw_check = await client.async_fetch_firmware_details()
    assert fw_info is not None and fw_info.image_classes == ("Hercules",)
    assert fw_check is not None and fw_check.server_state == "success"

    await client.async_reboot_ap("192.0.2.12")
    await client.async_set_ssid_enabled("Guest_Profile", False)
    await client.async_upgrade_firmware("http://192.0.2.50/img.bin", ap_class="Hercules")
    assert any("/rest/reboot" in u and j["iap_ip_addr"] == "192.0.2.12" for u, _, j in posts)
    assert any(
        "/rest/ssid" in u
        and j.get("iap_ip_addr") == "192.0.2.10"
        and j["ssid-profile"]["disable"] == "yes"
        for u, _, j in posts
    )
    assert any("/rest/os-upgrade" in u and "Hercules-url" in j["upgrade-info"] for u, _, j in posts)

    # SSH reload (y/n) confirmation, drain(), and hostname-resolved local IP guard
    written: list[str] = []

    class _RebootProc:
        def __init__(self) -> None:
            self.step = 0
            self.drained = False

            class _In:
                def write(self_in, data: str) -> None:
                    written.append(data)

                async def drain(self_in) -> None:
                    self.drained = True

            self.stdin = _In()
            self.stdout = type("_Out", (), {"read": self._read})()

        async def _read(self, _n: int) -> str:
            self.step += 1
            if self.step == 1:
                return "AP-Standalone# "
            if self.step == 2:
                return "Do you really want to reset the system(y/n):"
            return ""

        def close(self) -> None:
            return None

    class _RebootConn:
        async def create_process(self, **_kw: Any) -> _RebootProc:
            return _RebootProc()

        def close(self) -> None:
            return None

        async def wait_closed(self) -> None:
            return None

    dialed_hosts: list[str] = []

    async def fake_connect(**kwargs: Any) -> _RebootConn:
        dialed_hosts.append(str(kwargs.get("host", "")))
        return _RebootConn()

    monkeypatch.setattr(asyncssh, "connect", fake_connect)
    ssh = ArubaSshClient("ap-standalone.example.test", "admin", "pw")
    ssh._local_ap_ip = "198.51.100.21"
    with pytest.raises(ArubaReadOnlyCliError):
        await ssh.async_reboot_ap("198.51.100.22")
    await ssh.async_reboot_ap("198.51.100.21")
    assert written == ["reload\n", "y\n"]
    assert dialed_hosts[-1] == "ap-standalone.example.test"

    # Rebooting a known peer AP dials that peer directly even when _active_host is another AP
    ssh_cluster = ArubaSshClient("198.51.100.21", "admin", "pw")
    ssh_cluster._active_host = "198.51.100.22"
    ssh_cluster.set_known_peer_ips(["198.51.100.21", "198.51.100.22"])
    await ssh_cluster.async_reboot_ap("198.51.100.21")
    assert dialed_hosts[-1] == "198.51.100.21"

    # MultiApClusterClient reboot routes only to matching node
    called: list[str] = []

    class _StubReboot(BaseArubaClusterClient):
        def __init__(self, tag: str) -> None:
            self.tag = tag

        async def async_fetch_snapshot(self) -> ClusterSnapshot:
            return ClusterSnapshot(summary=parse_summary(SHOW_SUMMARY_STANDALONE_AOS10))

        async def async_close(self) -> None:
            return None

        async def async_reboot_ap(self, ap_ip: str) -> None:
            called.append(f"{self.tag}:{ap_ip}")

    pool = MultiApClusterClient(
        session=None,  # type: ignore[arg-type]
        nodes=[{"host": "198.51.100.31"}, {"host": "198.51.100.32"}],
        site_name="Campus",
        node_clients=[_StubReboot("n1"), _StubReboot("n2")],
    )
    await pool.async_reboot_ap("198.51.100.32")
    assert called == ["n2:198.51.100.32"]


async def test_rest_member_ap_discovery_and_master_failover() -> None:
    """Connecting to a non-Master AP adopts reachable VC VIP or falls back seamlessly to Master."""
    import aiohttp

    master_alive = True
    vip_alive = False

    class _FailoverSession:
        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            if "192.0.2.10:" in url and not vip_alive:
                raise aiohttp.ClientError("192.0.2.10 unreachable VLAN VIP")
            if "192.0.2.12:" in url and "/rest/login" in url:
                return _FakeResponse(
                    503,
                    "<HTML>\n<HEAD><TITLE>503 Service Unavailable</TITLE></HEAD>\n"
                    '<BODY BGCOLOR="#cc9999" TEXT="#000000" LINK="#2020ff" VLINK="#4040cc">\n'
                    "<H4>503 Service Unavailable</H4>\n"
                    "REST API service is available only on Master IAP\n"
                    "</BODY>\n</HTML>",
                )
            if "192.0.2.11:" in url and not master_alive:
                raise aiohttp.ClientError("192.0.2.11 down")
            return _FakeResponse(200, REST_LOGIN_SUCCESS_JSON)

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            if "192.0.2.10" in url and not vip_alive:
                raise aiohttp.ClientError("192.0.2.10 unreachable VLAN VIP")
            if "192.0.2.12" in url and "/rest/" not in url:
                target = "https://192.0.2.11:4343/" if master_alive else "https://192.0.2.13:4343/"
                return _FakeResponse(302, "", headers={"Location": target})
            if "192.0.2.11:" in url and not master_alive:
                raise aiohttp.ClientError("192.0.2.11 down")
            cmd = (kwargs.get("params") or {}).get("cmd", "")
            if cmd == "show summary":
                out = SHOW_SUMMARY_OUTPUT if master_alive else SHOW_SUMMARY_OUTPUT.replace("192.0.2.11", "192.0.2.13")
                return _FakeResponse(200, {"Command output": out})
            if cmd == "show network":
                return _FakeResponse(200, {"Command output": SHOW_NETWORK_OUTPUT})
            if cmd == "show aps":
                return _FakeResponse(200, {"Command output": SHOW_APS_OUTPUT})
            if cmd == "show clients":
                return _FakeResponse(200, {"Command output": SHOW_CLIENTS_OUTPUT})
            return _FakeResponse(404, "")

    client = ArubaRestClient(_FailoverSession(), "192.0.2.12", "admin", "pw")  # type: ignore[arg-type]
    snap1 = await client.async_fetch_snapshot()
    # Non-destructively probes VC VIP 192.0.2.10 on poll #1; keeps Master 192.0.2.11 when VIP fails
    assert client.active_host == "192.0.2.11"
    assert snap1.summary.conductor_ip == "192.0.2.11"
    assert "192.0.2.10" in client._unusable_vc_ips
    assert client.get_vc_vip_failure_count("192.0.2.10") == 1
    peers = client.get_known_peer_ips()
    assert "192.0.2.11" in peers
    assert "192.0.2.12" in peers
    assert "192.0.2.13" in peers

    # Cooldown ticks down without re-probing; when cooldown expires, second failure increments count to 2
    client._vc_vip_cooldown["192.0.2.10"] = 1
    await client.async_fetch_snapshot()
    assert client.active_host == "192.0.2.11"
    assert client.get_vc_vip_failure_count("192.0.2.10") == 2

    # When cooldown expires and VIP becomes reachable again, client promotes back and clears failure counter
    vip_alive = True
    client._vc_vip_cooldown["192.0.2.10"] = 1
    await client.async_fetch_snapshot()
    assert client.active_host == "192.0.2.10"
    assert client.get_vc_vip_failure_count("192.0.2.10") == 0

    # Reset VIP unreachable state to verify peer-driven Master AP failover when Master 192.0.2.11 goes down
    vip_alive = False
    await client.async_fetch_snapshot()
    assert client.active_host == "192.0.2.11"

    # Poll #5+: Simulate Master 192.0.2.11 going down; fails over via peer 192.0.2.12 -> Master 192.0.2.13
    master_alive = False
    snap2 = await client.async_fetch_snapshot()
    assert client.active_host == "192.0.2.13"
    assert snap2.summary.conductor_ip == "192.0.2.13"

    # Verify reachable VC VIP case promotes immediately on poll #1 and logs out old session
    vip_alive = True
    vip_client = ArubaRestClient(_FailoverSession(), "192.0.2.12", "admin", "pw")  # type: ignore[arg-type]
    await vip_client.async_fetch_snapshot()
    assert vip_client.active_host == "192.0.2.10"
    assert vip_client.get_vc_vip_failure_count("192.0.2.10") == 0


class _FailingEnterContext:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def __aenter__(self) -> Any:
        raise self._exc

    async def __aexit__(self, *args: Any) -> None:
        return None


class _LegacyTlsFakeSession:
    def __init__(
        self,
        *,
        first_error: BaseException,
        always_fail: bool = False,
    ) -> None:
        self._first_error = first_error
        self._always_fail = always_fail
        self.calls: list[tuple[str, str, bool, Any]] = []
        self.responses: list[_FakeResponse] = []

    def _record_and_dispatch(self, method: str, url: str, kwargs: dict[str, Any]) -> Any:
        has_ssl_kwarg = "ssl" in kwargs
        ssl_arg = kwargs.get("ssl")
        self.calls.append((method, url, has_ssl_kwarg, ssl_arg))
        if self._always_fail or not isinstance(ssl_arg, ssl.SSLContext):
            return _FailingEnterContext(self._first_error)
        resp: _FakeResponse
        if url.endswith("/rest/login"):
            resp = _FakeResponse(200, REST_LOGIN_SUCCESS_JSON)
        elif url.endswith("/rest/logout"):
            resp = _FakeResponse(200, {"Status": "Success"})
        else:
            cmd = str((kwargs.get("params") or {}).get("cmd", ""))
            if cmd == "show summary":
                resp = _FakeResponse(200, {"Command output": SHOW_SUMMARY_OUTPUT})
            elif cmd == "show network":
                resp = _FakeResponse(200, {"Command output": SHOW_NETWORK_OUTPUT})
            elif cmd == "show aps":
                resp = _FakeResponse(200, {"Command output": SHOW_APS_OUTPUT})
            elif cmd == "show clients":
                resp = _FakeResponse(200, {"Command output": SHOW_CLIENTS_OUTPUT})
            else:
                resp = _FakeResponse(404, "")
        self.responses.append(resp)
        return resp

    def post(self, url: str, **kwargs: Any) -> Any:
        return self._record_and_dispatch("post", url, kwargs)

    def get(self, url: str, **kwargs: Any) -> Any:
        return self._record_and_dispatch("get", url, kwargs)


def _make_conn_key(*, verify_ssl: bool = False) -> Any:
    return SimpleNamespace(
        host="192.0.2.10",
        port=4343,
        is_ssl=True,
        ssl=verify_ssl,
        proxy=None,
        proxy_auth=None,
        proxy_headers_hash=None,
    )


def _make_ssl_err(message: str, *, verify_ssl: bool = False) -> aiohttp.ClientConnectorSSLError:
    return aiohttp.ClientConnectorSSLError(_make_conn_key(verify_ssl=verify_ssl), ssl.SSLError(1, message))


async def test_rest_client_legacy_tls_fallback_no_verify(caplog: pytest.LogCaptureFixture) -> None:
    session = _LegacyTlsFakeSession(
        first_error=_make_ssl_err(
            "[SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED] unsafe legacy renegotiation disabled"
        )
    )
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret", verify_ssl=False)  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING):
        snap = await client.async_fetch_snapshot()
        await client.async_close()

    assert snap.summary.name == "MainCluster"
    assert client._legacy_ssl_context is not None
    ctx = client._legacy_ssl_context
    assert ctx.verify_mode == ssl.CERT_NONE
    assert ctx.check_hostname is False
    assert bool(ctx.options & getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4))

    # First call (/rest/login) omitted ssl; retry and every subsequent call reused the cached SSLContext
    assert session.calls[0][1].endswith("/rest/login")
    assert session.calls[0][2] is False
    assert session.calls[1][1].endswith("/rest/login")
    assert session.calls[1][3] is ctx
    assert session.calls[-1][1].endswith("/rest/logout")
    assert session.calls[-1][3] is ctx
    assert all(resp.aexit_calls == [(None, None, None)] for resp in session.responses)
    # Logged compatibility warning exactly once across login, commands, and logout
    warnings = [rec for rec in caplog.records if "legacy TLS compatibility" in rec.message]
    assert len(warnings) == 1


async def test_rest_client_legacy_tls_fallback_verify_ssl_preserves_verification() -> None:
    session = _LegacyTlsFakeSession(
        first_error=_make_ssl_err(
            "[SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED] unsafe legacy renegotiation disabled",
            verify_ssl=True,
        )
    )
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret", verify_ssl=True)  # type: ignore[arg-type]

    snap = await client.async_fetch_snapshot()

    assert snap.summary.name == "MainCluster"
    ctx = client._legacy_ssl_context
    assert ctx is not None
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
    assert bool(ctx.options & getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4))


async def test_rest_client_legacy_tls_fallback_dh_key_too_small() -> None:
    session = _LegacyTlsFakeSession(
        first_error=_make_ssl_err("[SSL: DH_KEY_TOO_SMALL] dh key too small")
    )
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret", verify_ssl=False)  # type: ignore[arg-type]

    snap = await client.async_fetch_snapshot()

    assert snap.summary.name == "MainCluster"
    assert client._legacy_ssl_context is not None


async def test_rest_client_certificate_error_does_not_trigger_legacy_fallback() -> None:
    cert_err = aiohttp.ClientConnectorCertificateError(
        _make_conn_key(verify_ssl=True),
        ssl.SSLCertVerificationError("certificate verify failed: self-signed certificate"),
    )
    session = _LegacyTlsFakeSession(first_error=cert_err, always_fail=True)
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret", verify_ssl=True)  # type: ignore[arg-type]

    with pytest.raises(ArubaConnectionError):
        await client.async_fetch_snapshot()

    assert client._legacy_ssl_context is None
    assert len(session.calls) == 1
    assert session.calls[0][2] is False


async def test_rest_client_http_probe_omits_ssl_kwarg_in_legacy_mode() -> None:
    class _RedirectProbeSession:
        def __init__(self) -> None:
            self.calls: list[tuple[str, bool, Any]] = []

        def get(self, url: str, **kwargs: Any) -> Any:
            self.calls.append((url, "ssl" in kwargs, kwargs.get("ssl")))
            if url.startswith("https://"):
                return _FailingEnterContext(aiohttp.ClientError("tls closed"))
            return _FakeResponse(302, "", headers={"Location": "https://192.0.2.11/"})

        def post(self, url: str, **kwargs: Any) -> Any:
            return _FakeResponse(200, REST_LOGIN_SUCCESS_JSON)

    session = _RedirectProbeSession()
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret", verify_ssl=False)  # type: ignore[arg-type]
    legacy_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    legacy_ctx.check_hostname = False
    legacy_ctx.verify_mode = ssl.CERT_NONE
    client._legacy_ssl_context = legacy_ctx

    master = await client._probe_redirect_master_ip("192.0.2.12")

    assert master == "192.0.2.11"
    https_calls = [c for c in session.calls if c[0].startswith("https://")]
    http_calls = [c for c in session.calls if c[0].startswith("http://")]
    assert https_calls and all(c[1] and c[2] is legacy_ctx for c in https_calls)
    assert http_calls and all(not c[1] for c in http_calls)


async def test_rest_client_legacy_tls_failed_retry_does_not_cache_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = _LegacyTlsFakeSession(
        first_error=_make_ssl_err(
            "[SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED] unsafe legacy renegotiation disabled"
        ),
        always_fail=True,
    )
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret", verify_ssl=False)  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING), pytest.raises(ArubaConnectionError):
        await client.async_fetch_snapshot()

    assert client._legacy_ssl_context is None
    assert len(session.calls) == 2
    assert session.calls[0][2] is False
    assert isinstance(session.calls[1][3], ssl.SSLContext)
    assert not [rec for rec in caplog.records if "legacy TLS compatibility" in rec.message]


async def test_rest_client_non_legacy_ssl_error_does_not_fallback() -> None:
    session = _LegacyTlsFakeSession(
        first_error=_make_ssl_err("[SSL: TLSV1_ALERT_PROTOCOL_VERSION] tlsv1 alert protocol version"),
        always_fail=True,
    )
    client = ArubaRestClient(session, "192.0.2.10", "admin", "secret", verify_ssl=False)  # type: ignore[arg-type]

    with pytest.raises(ArubaConnectionError):
        await client.async_fetch_snapshot()

    assert client._legacy_ssl_context is None
    assert len(session.calls) == 1
    assert session.calls[0][2] is False


async def test_rest_client_real_aiohttp_dhe1024_fallback_and_requests_ca_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise a real aiohttp.ClientSession against a local 1024-bit DHE TLS 1.2 server."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_file = tmp_path / "server-cert.pem"
    key_file = tmp_path / "server-key.pem"
    dh_file = tmp_path / "dh1024.pem"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    rfc2409_p = int(
        "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
        "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
        "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
        "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
        "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE65381"
        "FFFFFFFFFFFFFFFF",
        16,
    )
    dh_params = dh.DHParameterNumbers(rfc2409_p, 2).parameters()
    dh_file.write_bytes(
        dh_params.parameter_bytes(serialization.Encoding.PEM, serialization.ParameterFormat.PKCS3)
    )

    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    srv_ctx.set_ciphers("DHE-RSA-AES128-GCM-SHA256:@SECLEVEL=0")
    srv_ctx.load_cert_chain(str(cert_file), str(key_file))
    srv_ctx.load_dh_params(str(dh_file))

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.read(4096)
            body = b'{"Status":"Success","Status-code":0,"sid":"real-tls-sid"}'
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\n\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=srv_ctx)
    port = server.sockets[0].getsockname()[1]
    try:
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=False)) as sess_noverify:
            client1 = ArubaRestClient(
                sess_noverify, "127.0.0.1", "admin", "pw", port=port, verify_ssl=False
            )
            assert await client1._login_once("127.0.0.1") == "real-tls-sid"
            assert client1._legacy_ssl_context is not None
            assert client1._legacy_ssl_context.verify_mode == ssl.CERT_NONE

        monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(cert_file))
        default_ctx = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH, cafile=str(cert_file))
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=default_ctx)) as sess_verify:
            client2 = ArubaRestClient(
                sess_verify, "127.0.0.1", "admin", "pw", port=port, verify_ssl=True
            )
            assert await client2._login_once("127.0.0.1") == "real-tls-sid"
            assert client2._legacy_ssl_context is not None
            assert client2._legacy_ssl_context.verify_mode == ssl.CERT_REQUIRED
            assert client2._legacy_ssl_context.check_hostname is True
    finally:
        server.close()
        await server.wait_closed()


async def test_rest_ssh_and_multi_ap_telemetry_and_set_ssid_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify REST, SSH, AutoTransport, and Multi-AP telemetry polling and SSID password updates."""
    rest_gets: list[tuple[str, str]] = []
    rest_posts: list[tuple[str, dict[str, Any]]] = []

    class _TelemetryRestSession:
        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            if url.endswith("/rest/login"):
                return _FakeResponse(200, REST_LOGIN_SUCCESS_JSON)
            rest_posts.append((url, dict(kwargs.get("json") or {})))
            return _FakeResponse(200, {"Status": "Success", "Status-code": 0})

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            params = kwargs.get("params") or {}
            iap_ip = str(params.get("iap_ip_addr", ""))
            cmd = str(params.get("cmd", ""))
            rest_gets.append((iap_ip, cmd))
            if cmd == "show stats global":
                return _FakeResponse(200, {"Command output": SHOW_STATS_GLOBAL_OUTPUT})
            if cmd == "show stats ap 192.0.2.11":
                return _FakeResponse(200, {"Command output": SHOW_STATS_AP_OUTPUT})
            if cmd == "show stats ap 192.0.2.12":
                # Simulate firmware returning incomplete command so show cpu/memory fallback triggers
                return _FakeResponse(200, {"Command output": "% Incomplete command.\n"})
            if cmd == "show cpu":
                return _FakeResponse(200, {"Command output": SHOW_CPU_OUTPUT})
            if cmd == "show memory":
                return _FakeResponse(200, {"Command output": SHOW_MEMORY_OUTPUT})
            if cmd == "show interface counters":
                out = (
                    SHOW_INTERFACE_COUNTERS_DEGRADED_OUTPUT
                    if iap_ip == "192.0.2.12"
                    else SHOW_INTERFACE_COUNTERS_GIGABIT_OUTPUT
                )
                return _FakeResponse(200, {"Command output": out})
            if cmd == "show running-config no-encrypt":
                return _FakeResponse(200, {"Command output": SHOW_RUNNING_CONFIG_NO_ENCRYPT_OUTPUT})
            return _FakeResponse(404, "")

    rest = ArubaRestClient(_TelemetryRestSession(), "192.0.2.11", "admin", "pw")  # type: ignore[arg-type]
    c_stats, ap_stats = await rest.async_fetch_telemetry_stats(["192.0.2.11", "192.0.2.12"])
    assert c_stats is not None and c_stats.throughput_out_bps == 12_500_000
    assert ap_stats["192.0.2.11"].cpu_utilization == 14
    assert ap_stats["192.0.2.12"].cpu_utilization == 8
    assert ap_stats["192.0.2.12"].memory_free_mb == 180
    assert ("192.0.2.12", "show cpu") in rest_gets
    assert ("192.0.2.12", "show memory") in rest_gets

    if_map, ssid_cfgs = await rest.async_fetch_interface_and_wlan_details(
        ["192.0.2.11", "192.0.2.12"],
        preferred_ports={"192.0.2.11": "eth0", "192.0.2.12": "eth0"},
    )
    assert if_map["192.0.2.11"]["uplink_speed_mbps"] == 1000
    assert if_map["192.0.2.12"]["uplink_speed_mbps"] == 100
    assert if_map["192.0.2.12"]["uplink_duplex"] == "half"
    assert any(cfg.profile_name == "Guest WiFi" and cfg.passphrase == "guest-demo-2026" for cfg in ssid_cfgs)

    await rest.async_set_ssid_password("Guest WiFi", "newp-assw-2026")
    assert rest_posts[-1][0].endswith("/rest/ssid")
    assert rest_posts[-1][1]["ssid-profile"] == {
        "action": "create",
        "ssid-profile": "Guest WiFi",
        "wpa-passphrase": "newp-assw-2026",
    }
    with pytest.raises(ArubaConnectionError):
        await rest.async_set_ssid_password("Guest WiFi", "short")
    with pytest.raises(ArubaConnectionError):
        await rest.async_set_ssid_password("Guest WiFi", "Welcome?2026")

    # Read-only REST account lacking running-config privilege keeps Ethernet counters intact
    class _ReadOnlyCfgSession(_TelemetryRestSession):
        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            cmd = str((kwargs.get("params") or {}).get("cmd", ""))
            if cmd == "show running-config no-encrypt":
                return _FakeResponse(
                    200,
                    {"Status": "Failed", "Status-code": 1, "message": "Insufficient privilege"},
                )
            return super().get(url, **kwargs)

    ro_rest = ArubaRestClient(_ReadOnlyCfgSession(), "192.0.2.11", "readonly", "pw")  # type: ignore[arg-type]
    ro_if_map, ro_ssids = await ro_rest.async_fetch_interface_and_wlan_details(["192.0.2.11", "192.0.2.12"])
    assert ro_if_map["192.0.2.11"]["uplink_speed_mbps"] == 1000
    assert ro_if_map["192.0.2.12"]["uplink_speed_mbps"] == 100
    assert ro_ssids == ()

    # Hostname-configured REST client resolves IPv4 for POST /rest/ssid after session clear
    dns_rest = ArubaRestClient(_TelemetryRestSession(), "aruba-vc.example.test", "admin", "pw")  # type: ignore[arg-type]

    async def _fake_resolve() -> str:
        return "192.0.2.11"

    monkeypatch.setattr(dns_rest, "_resolve_iap_ip", _fake_resolve)
    rest_posts.clear()
    await dns_rest.async_set_ssid_password("Guest WiFi", "dns-pass-2026")
    assert rest_posts[-1][1]["iap_ip_addr"] == "192.0.2.11"

    # SSH telemetry, per-member interface counters, and CLI password rotation (with >64-char sub-mode prompt)
    ssh_cmds_by_host: dict[str, list[str]] = {}
    long_ssid_prompt = 'Aruba-Building-A-Controller (SSID Profile "Building-A-Visitor-WiFi") # '

    class _SshTelemetryProc:
        def __init__(self, host: str) -> None:
            self.host = host
            self.queue: asyncio.Queue[str] = asyncio.Queue()
            self.queue.put_nowait("MainCluster# ")

            class _In:
                def write(self_in, data: str) -> None:
                    cmd = data.strip()
                    ssh_cmds_by_host.setdefault(host, []).append(cmd)
                    if cmd.startswith("wlan ssid-profile "):
                        self.queue.put_nowait(long_ssid_prompt)
                    elif cmd in ("no paging", "configure terminal", "end", "commit apply", "write memory") or cmd.startswith(
                        "wpa-passphrase "
                    ):
                        self.queue.put_nowait("MainCluster# ")
                    elif cmd == "show stats global":
                        self.queue.put_nowait(f"{SHOW_STATS_GLOBAL_OUTPUT}\nMainCluster# ")
                    elif cmd == "show stats ap 192.0.2.11":
                        self.queue.put_nowait(f"{SHOW_STATS_AP_OUTPUT}\nMainCluster# ")
                    elif cmd == "show stats ap 192.0.2.12":
                        self.queue.put_nowait("% Incomplete command.\nMainCluster# ")
                    elif cmd == "show cpu":
                        self.queue.put_nowait(f"{SHOW_CPU_OUTPUT}\nMainCluster# ")
                    elif cmd == "show memory":
                        self.queue.put_nowait(f"{SHOW_MEMORY_OUTPUT}\nMainCluster# ")
                    elif cmd == "show interface counters":
                        body = (
                            SHOW_INTERFACE_COUNTERS_DEGRADED_OUTPUT
                            if host == "192.0.2.12"
                            else SHOW_INTERFACE_COUNTERS_GIGABIT_OUTPUT
                        )
                        self.queue.put_nowait(f"{body}\nMainCluster# ")
                    elif cmd == "show running-config no-encrypt":
                        self.queue.put_nowait(f"{SHOW_RUNNING_CONFIG_NO_ENCRYPT_OUTPUT}\nMainCluster# ")
                    elif cmd == "exit":
                        self.queue.put_nowait("")

            self.stdin = _In()
            self.stdout = type("_Out", (), {"read": self._read})()

        async def _read(self, _n: int) -> str:
            return await self.queue.get()

        def close(self) -> None:
            return None

    class _SshTelemetryConn:
        def __init__(self, host: str) -> None:
            self.host = host

        async def create_process(self, **_kw: Any) -> _SshTelemetryProc:
            return _SshTelemetryProc(self.host)

        def close(self) -> None:
            return None

        async def wait_closed(self) -> None:
            return None

    async def fake_ssh_connect(**kwargs: Any) -> _SshTelemetryConn:
        return _SshTelemetryConn(str(kwargs["host"]))

    monkeypatch.setattr(asyncssh, "connect", fake_ssh_connect)
    ssh = ArubaSshClient("192.0.2.11", "admin", "pw")
    ssh._local_ap_ip = "192.0.2.11"
    s_cstats, s_apstats = await ssh.async_fetch_telemetry_stats(["192.0.2.11", "192.0.2.12"])
    assert s_cstats is not None and s_cstats.throughput_in_bps == 3_400_000
    assert s_apstats["192.0.2.11"].cpu_utilization == 14
    assert s_apstats["192.0.2.12"].cpu_utilization == 8

    s_ifaces, s_ssids = await ssh.async_fetch_interface_and_wlan_details(["192.0.2.11", "192.0.2.12"])
    assert s_ifaces["192.0.2.11"]["uplink_speed_mbps"] == 1000
    assert s_ifaces["192.0.2.12"]["uplink_speed_mbps"] == 100
    assert any(c.profile_name == "Guest WiFi" for c in s_ssids)

    ssh_cmds_by_host.clear()
    await ssh.async_set_ssid_password("Guest WiFi", "ssh-pass-2026")
    assert ssh_cmds_by_host["192.0.2.11"] == [
        "configure terminal",
        'wlan ssid-profile "Guest WiFi"',
        'wpa-passphrase "ssh-pass-2026"',
        "end",
        "commit apply",
        "write memory",
        "exit",
    ]

    # AutoTransport fallback to SSH when REST is disabled + Multi-AP password broadcast
    class _DisabledRestSession:
        def post(self, url: str, **kwargs: Any) -> _FakeResponse:
            return _FakeResponse(503, REST_503_DISABLED_BODY)

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            return _FakeResponse(503, REST_503_DISABLED_BODY)

    auto_n1 = AutoTransportClient(
        ArubaRestClient(_DisabledRestSession(), "192.0.2.11", "admin", "pw"),  # type: ignore[arg-type]
        ArubaSshClient("192.0.2.11", "admin", "pw"),
    )
    auto_n2 = ArubaSshClient("192.0.2.12", "admin", "pw")
    multi = MultiApClusterClient(
        session=None,  # type: ignore[arg-type]
        nodes=[{"host": "192.0.2.11"}, {"host": "192.0.2.12"}],
        site_name="Campus",
        node_clients=[auto_n1, auto_n2],
    )
    m_cstats, m_apstats = await multi.async_fetch_telemetry_stats(["192.0.2.11", "192.0.2.12"])
    assert m_cstats is not None and m_cstats.throughput_in_bps == 6_800_000
    assert "192.0.2.11" in m_apstats and "192.0.2.12" in m_apstats
    m_if, m_ssids = await multi.async_fetch_interface_and_wlan_details(["192.0.2.11", "192.0.2.12"])
    assert m_if["192.0.2.11"]["uplink_speed_mbps"] == 1000
    assert m_if["192.0.2.12"]["uplink_speed_mbps"] == 100
    assert any(c.profile_name == "Guest WiFi" for c in m_ssids)

    ssh_cmds_by_host.clear()
    await multi.async_set_ssid_password("Guest WiFi", "pool-pass-2026")
    assert 'wpa-passphrase "pool-pass-2026"' in ssh_cmds_by_host["192.0.2.11"]
    assert 'wpa-passphrase "pool-pass-2026"' in ssh_cmds_by_host["192.0.2.12"]

    # Partial outage in MultiApClusterClient: offline node must not be re-polled during auxiliary refreshes
    aux_calls: list[str] = []

    class _PartialNode(BaseArubaClusterClient):
        def __init__(self, host_ip: str, alive: bool) -> None:
            self.host_ip = host_ip
            self.alive = alive

        async def async_fetch_snapshot(self) -> ClusterSnapshot:
            if not self.alive:
                raise ArubaConnectionError(f"{self.host_ip} offline", host=self.host_ip)
            return ClusterSnapshot(summary=parse_summary(SHOW_SUMMARY_STANDALONE_AOS10))

        async def async_fetch_firmware_details(self) -> tuple[Any, Any]:
            aux_calls.append(f"fw:{self.host_ip}")
            return (None, None)

        async def async_fetch_telemetry_stats(self, ap_ips: Any) -> tuple[Any, dict[str, Any]]:
            aux_calls.append(f"tel:{self.host_ip}")
            return (None, {})

        async def async_fetch_interface_and_wlan_details(
            self, ap_ips: Any, preferred_ports: Any = None
        ) -> tuple[dict[str, Any], tuple[Any, ...]]:
            aux_calls.append(f"if:{self.host_ip}")
            return ({}, ())

        async def async_close(self) -> None:
            return None

    partial_pool = MultiApClusterClient(
        session=None,  # type: ignore[arg-type]
        nodes=[{"host": "198.51.100.31"}, {"host": "198.51.100.32"}],
        site_name="PartialSite",
        node_clients=[_PartialNode("198.51.100.31", True), _PartialNode("198.51.100.32", False)],
    )
    await partial_pool.async_fetch_snapshot()
    await partial_pool.async_fetch_firmware_details()
    await partial_pool.async_fetch_telemetry_stats(["198.51.100.31"])
    await partial_pool.async_fetch_interface_and_wlan_details(["198.51.100.31"])
    assert aux_calls == ["fw:198.51.100.31", "tel:198.51.100.31", "if:198.51.100.31"]
