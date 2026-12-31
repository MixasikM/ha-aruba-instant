# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Pure Python parser and rate calculation for Aruba `show ap debug client-table`."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
import re

from .models import WirelessClient, is_valid_mac, normalize_mac

CLIENT_TABLE_COMMAND = "show ap debug client-table"

_SEPARATOR_RE = re.compile(r"^[\s-]+$")
_HEADER_TOKEN_RE = re.compile(r"\S+")


@dataclass(frozen=True)
class ClientTrafficSample:
    """Raw byte and PHY rate counters parsed for one client from an AP table."""

    mac: str
    essid: str = ""
    tx_bytes: int | None = None
    rx_bytes: int | None = None
    tx_rate_mbps: int | None = None
    rx_rate_mbps: int | None = None


@dataclass(frozen=True)
class ClientTrafficRate:
    """Computed throughput rates (kbit/s) and PHY link rates (Mbit/s) for one client."""

    mac: str
    essid: str = ""
    tx_kbps: float | None = None
    rx_kbps: float | None = None
    tx_rate_mbps: int | None = None
    rx_rate_mbps: int | None = None


@dataclass(frozen=True)
class ClientTrafficSnapshot:
    """Point-in-time per-client traffic snapshot merged across polling APs."""

    clients_by_mac: dict[str, ClientTrafficRate]
    collected_at: datetime | None = None
    failed_aps: tuple[str, ...] = ()


def _parse_int_cell(raw: str) -> int | None:
    text = (raw or "").strip()
    if not text or text in ("-", "--", "N/A"):
        return None
    digits = text.split("/", 1)[0].strip()
    try:
        return int(digits)
    except ValueError:
        return None


def _build_column_slices(header_line: str) -> list[tuple[str, int, int | None]]:
    """Return `(normalized_header, start, end)` slices for a fixed-width CLI table header."""
    matches = list(_HEADER_TOKEN_RE.finditer(header_line))
    # Handle multi-word headers like "Client health (C/R)" by merging separated by single spaces
    merged: list[tuple[str, int, int]] = []
    for match in matches:
        token = match.group(0)
        start, end = match.start(), match.end()
        if merged and start - merged[-1][2] == 1:
            prev_text, prev_start, _prev_end = merged[-1]
            merged[-1] = (f"{prev_text} {token}", prev_start, end)
        else:
            merged.append((token, start, end))

    slices: list[tuple[str, int, int | None]] = []
    for idx, (label, start, _end) in enumerate(merged):
        next_start = merged[idx + 1][1] if idx + 1 < len(merged) else None
        slices.append((label.strip().lower(), start, next_start))
    return slices


def parse_client_table(output: str) -> list[ClientTrafficSample]:
    """Parse Aruba `show ap debug client-table` output into traffic counter samples."""
    if not output:
        return []

    lines = output.splitlines()
    header_idx: int | None = None
    for idx, line in enumerate(lines):
        low = line.lower()
        if "mac" in low and (
            ("tx_bytes" in low and "rx_bytes" in low)
            or ("tx_rate" in low and "rx_rate" in low)
        ):
            header_idx = idx
            break
    if header_idx is None:
        return []

    col_slices = _build_column_slices(lines[header_idx])
    if len(col_slices) < 3:
        return []

    row_start = header_idx + 1
    if row_start < len(lines) and lines[row_start].strip() and _SEPARATOR_RE.match(lines[row_start]):
        row_start += 1

    samples: list[ClientTrafficSample] = []
    for line in lines[row_start:]:
        stripped = line.strip()
        if not stripped:
            continue
        if _SEPARATOR_RE.match(stripped):
            continue
        if stripped.lower().startswith(("total", "client table", "num ")):
            continue

        row: dict[str, str] = {}
        for key, start, end in col_slices:
            chunk = line[start:end] if end is not None else line[start:]
            row[key] = chunk.strip()

        raw_mac = row.get("mac", "")
        if not is_valid_mac(raw_mac):
            parts = stripped.split()
            if len(parts) < len(col_slices) or not is_valid_mac(parts[0]):
                continue
            row = {col_slices[i][0]: parts[i] for i in range(len(col_slices))}
            raw_mac = row.get("mac", "")

        samples.append(
            ClientTrafficSample(
                mac=normalize_mac(raw_mac),
                essid=row.get("essid", "").strip(),
                tx_bytes=_parse_int_cell(row.get("tx_bytes", "")),
                rx_bytes=_parse_int_cell(row.get("rx_bytes", "")),
                tx_rate_mbps=_parse_int_cell(row.get("tx_rate", "")),
                rx_rate_mbps=_parse_int_cell(row.get("rx_rate", "")),
            )
        )
    return samples


def compute_client_traffic(
    per_ap_samples: Mapping[str, list[ClientTrafficSample]],
    prev_counters: dict[str, tuple[float, int, int]] | None,
    *,
    now_monotonic: float,
    collected_at: datetime | None = None,
    failed_aps: Iterable[str] = (),
) -> tuple[ClientTrafficSnapshot, dict[str, tuple[float, int, int]]]:
    """Compute per-client throughput delta (kbit/s) from byte counters across APs."""
    merged: dict[str, ClientTrafficSample] = {}
    for samples in per_ap_samples.values():
        for sample in samples:
            mac = normalize_mac(sample.mac)
            if not mac:
                continue
            existing = merged.get(mac)
            if existing is None:
                merged[mac] = sample
                continue
            # Prefer sample with non-None byte counters and higher total bytes
            cur_total = (sample.tx_bytes or 0) + (sample.rx_bytes or 0)
            prev_total = (existing.tx_bytes or 0) + (existing.rx_bytes or 0)
            if cur_total >= prev_total:
                merged[mac] = sample

    previous = prev_counters or {}
    next_counters: dict[str, tuple[float, int, int]] = {}
    rates: dict[str, ClientTrafficRate] = {}

    for mac, sample in merged.items():
        tx_kbps: float | None = None
        rx_kbps: float | None = None
        if sample.tx_bytes is not None and sample.rx_bytes is not None:
            prior = previous.get(mac)
            if prior is not None:
                prev_t, prev_tx, prev_rx = prior
                dt = now_monotonic - prev_t
                if dt > 0 and sample.tx_bytes >= prev_tx and sample.rx_bytes >= prev_rx:
                    tx_kbps = round((sample.tx_bytes - prev_tx) * 8.0 / dt / 1000.0, 1)
                    rx_kbps = round((sample.rx_bytes - prev_rx) * 8.0 / dt / 1000.0, 1)
            next_counters[mac] = (now_monotonic, sample.tx_bytes, sample.rx_bytes)

        rates[mac] = ClientTrafficRate(
            mac=mac,
            essid=sample.essid,
            tx_kbps=tx_kbps,
            rx_kbps=rx_kbps,
            tx_rate_mbps=sample.tx_rate_mbps,
            rx_rate_mbps=sample.rx_rate_mbps,
        )

    return (
        ClientTrafficSnapshot(
            clients_by_mac=rates,
            collected_at=collected_at,
            failed_aps=tuple(failed_aps),
        ),
        next_counters,
    )


def aggregate_ssid_traffic_kbps(
    snapshot: ClientTrafficSnapshot | None,
    clients: Iterable[WirelessClient],
    essid: str,
) -> tuple[float, float]:
    """Sum `(rx_kbps, tx_kbps)` across connected clients matching `essid`."""
    if snapshot is None:
        return (0.0, 0.0)
    target = (essid or "").strip().lower()
    if not target:
        return (0.0, 0.0)
    rx_total = 0.0
    tx_total = 0.0
    for client in clients:
        if (client.essid or "").strip().lower() != target:
            continue
        rate = snapshot.clients_by_mac.get(normalize_mac(client.mac))
        if rate is not None:
            if rate.rx_kbps is not None:
                rx_total += rate.rx_kbps
            if rate.tx_kbps is not None:
                tx_total += rate.tx_kbps
    return (round(rx_total, 1), round(tx_total, 1))
