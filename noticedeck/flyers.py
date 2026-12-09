"""Render a local, print-ready deck flyer without sending data to any provider."""

import ipaddress
import re
from io import BytesIO
from urllib.parse import urlsplit, urlunsplit

import qrcode
from PIL import Image, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_M

DPI = 300
LETTER = (2550, 3300)
INK = "#172033"
SECONDARY = "#37445a"
MAX_PUBLIC_URL_LENGTH = 320
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
PATH = re.compile(r"(?:/[A-Za-z0-9._~-]+)*/?", re.ASCII)


def public_base_url(value: str) -> str:
    """Accept only an HTTP(S) address with a hostname and optional mount path."""
    if (
        not value
        or len(value) > MAX_PUBLIC_URL_LENGTH
        or "?" in value
        or "#" in value
        or "\\" in value
        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise ValueError("Use an HTTP(S) public URL with no credentials, query, or fragment.")
    address = urlsplit(value)
    host = address.hostname
    if (
        address.scheme not in {"http", "https"}
        or not host
        or address.username is not None
        or not PATH.fullmatch(address.path)
        or {".", ".."} & set(address.path.split("/"))
        or "%" in host
        or address.netloc.endswith(":")
        or (
            address.netloc.startswith("[")
            and not re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", address.netloc)
        )
    ):
        raise ValueError("Use an HTTP(S) public URL with no credentials, query, or fragment.")
    port = address.port
    if port == 0:
        raise ValueError("The public URL port must be between 1 and 65535.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        host = host.encode("idna").decode("ascii")
        if len(host) > 253 or not all(
            DNS_LABEL.fullmatch(label) for label in host.rstrip(".").split(".")
        ):
            raise ValueError("The public URL must have a valid hostname.") from None
    else:
        host = f"[{ip.compressed}]" if ip.version == 6 else str(ip)
    authority = f"{host}:{port}" if port is not None else host
    normalized = urlunsplit((address.scheme, authority, address.path.rstrip("/"), "", ""))
    if len(normalized) > MAX_PUBLIC_URL_LENGTH:
        raise ValueError("The public URL is too long.")
    return normalized


def deck_public_url(base: str, *, slug: str, is_default: bool) -> str:
    return base + ("/" if is_default else f"/decks/{slug}")


def _font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default(size=size)


def _wrap(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int
) -> list[str]:
    """Wrap without ellipsis, preserving characters even in a long unbroken URL."""
    lines = []
    start = 0
    end = 1
    while end <= len(text):
        if draw.textlength(text[start:end], font=font) <= width:
            end += 1
            continue
        space = text.rfind(" ", start + 1, end - 1)
        boundary = space + 1 if space > start else end - 1
        lines.append(text[start:boundary].rstrip())
        start = boundary
        end = start + 1
    if start < len(text):
        lines.append(text[start:].rstrip())
    return lines


def _artwork(*, name: str, url: str, protected: bool) -> Image.Image:
    page = Image.new("RGB", LETTER, "#ffffff")
    draw = ImageDraw.Draw(page)
    center = LETTER[0] // 2
    draw.text((center, 375), "NOTICEDECK", font=_font(51, bold=True), fill=SECONDARY, anchor="mm")
    for size in range(150, 60, -10):
        title_font = _font(size, bold=True)
        title = _wrap(draw, name, title_font, 2070)
        if len(title) <= 2:
            break
    draw.multiline_text(
        (center, 615),
        "\n".join(title),
        font=title_font,
        fill=INK,
        anchor="mm",
        align="center",
        spacing=28,
    )
    draw.text(
        (center, 884),
        "Scan to read the latest notices",
        font=_font(64),
        fill=SECONDARY,
        anchor="mm",
    )
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=1, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    grid = qr.get_matrix()
    module = 1240 // len(grid)
    edge = module * len(grid)
    x0, y0 = center - edge // 2, 1060
    for y, row in enumerate(grid):
        for x, enabled in enumerate(row):
            if enabled:
                left, top = x0 + x * module, y0 + y * module
                draw.rectangle((left, top, left + module - 1, top + module - 1), fill="#000000")
    link_font = _font(55)
    link = "\n".join(_wrap(draw, url, link_font, 2030))
    draw.multiline_text(
        (center, y0 + edge + 125),
        link,
        font=link_font,
        fill=INK,
        anchor="ma",
        align="center",
        spacing=18,
    )
    if protected:
        draw.text(
            (center, 2950),
            "Ask the organizer for the deck password.",
            font=_font(50),
            fill=SECONDARY,
            anchor="mm",
        )
    return page


def render_flyer(*, name: str, url: str, protected: bool, file_type: str) -> bytes:
    page = _artwork(name=name, url=url, protected=protected)
    with BytesIO() as output:
        if file_type == "png":
            page.save(output, "PNG", dpi=(DPI, DPI))
        elif file_type == "pdf":
            page.save(output, "PDF", resolution=DPI, quality=98, title="NoticeDeck flyer")
        else:
            raise ValueError("Unsupported flyer format")
        return output.getvalue()
