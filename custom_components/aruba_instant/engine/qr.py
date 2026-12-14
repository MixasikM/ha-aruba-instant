# Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
# SPDX-License-Identifier: Apache-2.0
"""Pure Python Wi-Fi QR URI builder, PNG renderer, and WPA passphrase helpers."""
from __future__ import annotations

import io
import secrets

from PIL import Image, ImageDraw, ImageFont
import pyqrcode

_GUEST_PW_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_UNSAFE_CLI_CHARS = frozenset({'\r', '\n', '"', "'", '\\', ';', '|', '?'})


def validate_wpa_passphrase(passphrase: str) -> str:
    """Validate an 8..63 ASCII WPA2/WPA3 passphrase safe for Aruba REST and SSH CLI."""
    if not isinstance(passphrase, str):
        raise ValueError("WPA passphrase must be a string")
    if len(passphrase) < 8 or len(passphrase) > 63:
        raise ValueError("WPA passphrase must be between 8 and 63 ASCII characters")
    for ch in passphrase:
        code = ord(ch)
        if code < 0x20 or code > 0x7E:
            raise ValueError("WPA passphrase must contain only printable ASCII characters")
        if ch in _UNSAFE_CLI_CHARS:
            raise ValueError(f"WPA passphrase contains unsupported character {ch!r}")
    return passphrase


def generate_guest_passphrase() -> str:
    """Generate an unambiguous 14-character `xxxx-xxxx-xxxx` guest Wi-Fi passphrase."""
    groups = [
        "".join(secrets.choice(_GUEST_PW_ALPHABET) for _ in range(4))
        for _ in range(3)
    ]
    return "-".join(groups)


def escape_wifi_qr_field(value: str) -> str:
    """Escape special characters according to the ZXing Wi-Fi QR specification."""
    out = value.replace("\\", "\\\\")
    for special in (";", ",", '"', ":"):
        out = out.replace(special, f"\\{special}")
    return out


def build_wifi_qr_uri(
    essid: str,
    *,
    auth_type: str = "WPA",
    passphrase: str | None = None,
    hidden: bool = False,
) -> str:
    """Build a standard `WIFI:S:...;T:...;P:...;;` QR payload string."""
    clean_ssid = (essid or "").strip()
    if not clean_ssid:
        raise ValueError("ESSID must not be empty")
    auth_norm = (auth_type or "WPA").strip() or "WPA"
    parts = [
        f"WIFI:S:{escape_wifi_qr_field(clean_ssid)};",
        f"T:{auth_norm};",
    ]
    if auth_norm != "nopass" and passphrase:
        parts.append(f"P:{escape_wifi_qr_field(passphrase)};")
    if hidden:
        parts.append("H:true;")
    parts.append(";")
    return "".join(parts)


def _load_caption_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load a scalable Pillow font with safe fallback across Pillow 9..11+."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        pass
    for ttf_name in (
        "DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(ttf_name, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _measure_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
) -> tuple[int, int]:
    """Measure `(width, height)` of rendered caption text across Pillow versions."""
    try:
        box = draw.textbbox((0, 0), text, font=font)
        return (int(box[2] - box[0]), int(box[3] - box[1]))
    except (ValueError, AttributeError):
        getbbox = getattr(font, "getbbox", None)
        if callable(getbbox):
            fbox = getbbox(text)
            return (int(fbox[2] - fbox[0]), int(fbox[3] - fbox[1]))
        getsize = getattr(font, "getsize", None)
        if callable(getsize):
            w_val, h_val = getsize(text)
            return (int(w_val), int(h_val))
        return (len(text) * 8, 16)


def render_wifi_qr_png(
    essid: str,
    *,
    auth_type: str = "WPA",
    passphrase: str | None = None,
    hidden: bool = False,
    show_password: bool = False,
    scale: int = 8,
) -> bytes:
    """Render a crisp Wi-Fi QR code PNG via Pillow without requiring `pypng`."""
    uri = build_wifi_qr_uri(
        essid,
        auth_type=auth_type,
        passphrase=passphrase,
        hidden=hidden,
    )
    qr = pyqrcode.create(uri, error="M", encoding="utf-8")
    matrix = qr.code
    mod_count = len(matrix)
    quiet_zone = 4
    grid_n = mod_count + quiet_zone * 2
    dark = b"\x11\x18\x27"
    white = b"\xff\xff\xff"
    pad_row = white * grid_n
    side_pad = white * quiet_zone
    rows = [pad_row] * quiet_zone
    for row in matrix:
        rows.append(side_pad + b"".join(dark if cell else white for cell in row) + side_pad)
    rows.extend([pad_row] * quiet_zone)

    pixel_scale = max(2, int(scale))
    qr_size = grid_n * pixel_scale
    nearest = getattr(getattr(Image, "Resampling", Image), "NEAREST")
    qr_img = Image.frombytes("RGB", (grid_n, grid_n), b"".join(rows)).resize(
        (qr_size, qr_size), resample=nearest
    )

    if not show_password:
        plain_buf = io.BytesIO()
        qr_img.save(plain_buf, format="PNG", optimize=True)
        return plain_buf.getvalue()

    qr_w, qr_h = qr_img.size

    title_font = _load_caption_font(16)
    pass_font = _load_caption_font(15)
    line1 = f"Wi-Fi: {essid}"
    line2 = (
        f"Pass: {passphrase}"
        if (auth_type != "nopass" and passphrase)
        else "Open Wi-Fi"
    )

    measure_draw = ImageDraw.Draw(qr_img)
    w1, h1 = _measure_text(measure_draw, line1, title_font)
    w2, h2 = _measure_text(measure_draw, line2, pass_font)

    pad_x = 24
    footer_h = h1 + h2 + 28
    canvas_w = max(qr_w, max(w1, w2) + pad_x * 2)
    canvas_h = qr_h + footer_h

    canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    canvas.paste(qr_img, ((canvas_w - qr_w) // 2, 0))

    draw = ImageDraw.Draw(canvas)
    y1 = qr_h + 4
    y2 = y1 + h1 + 8
    draw.text(((canvas_w - w1) // 2, y1), line1, fill=(17, 24, 39), font=title_font)
    draw.text(((canvas_w - w2) // 2, y2), line2, fill=(55, 65, 81), font=pass_font)

    out_buf = io.BytesIO()
    canvas.save(out_buf, format="PNG", optimize=True)
    return out_buf.getvalue()
