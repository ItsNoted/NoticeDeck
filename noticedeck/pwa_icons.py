"""Same-origin PWA icon URLs and bounded PNG rendering."""

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from .branding import MAX_LOGO_SIDE, SUPPORTED_FORMATS

APPLE_ICON_SIZE = 180
MANIFEST_ICON_SIZES = (192, 512)
ICON_SIZES = (APPLE_ICON_SIZE, *MANIFEST_ICON_SIZES)
STATIC = Path(__file__).resolve().parent / "static"


def icon_url(
    size: int, logo_url: str | None, fallback: tuple[bytes, str] | None
) -> str:
    if logo_url is None:
        return f"/static/pwa-{192 if size == APPLE_ICON_SIZE else size}.png"
    # branding_context only supplies app-owned /team-logo URLs. Admin uploads
    # already have a stored content hash; a configured file gets the same treatment.
    _, _, version = logo_url.partition("?v=")
    if not version and fallback is not None:
        version = sha256(fallback[0]).hexdigest()[:16]
    return f"/pwa-icons/{size}.png?v=1-{version}"


def _square_png(data: bytes, size: int) -> bytes:
    with Image.open(BytesIO(data), formats=SUPPORTED_FORMATS) as image:
        if max(image.size) > MAX_LOGO_SIDE or getattr(image, "is_animated", False):
            raise ValueError("An icon must be a small still image.")
        ratio = size / max(image.size)
        dimensions = tuple(max(1, round(side * ratio)) for side in image.size)
        mark = image.convert("RGBA").resize(dimensions, Image.Resampling.LANCZOS)
    icon = Image.new("RGBA", (size, size))
    icon.paste(mark, ((size - mark.width) // 2, (size - mark.height) // 2))
    output = BytesIO()
    icon.save(output, "PNG")
    return output.getvalue()


@lru_cache(maxsize=12)
def png_icon(size: int, logo: bytes | None) -> bytes:
    if logo is not None:
        try:
            return _square_png(logo, size)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            pass
    stock = (STATIC / f"pwa-{192 if size == APPLE_ICON_SIZE else size}.png").read_bytes()
    return _square_png(stock, size) if size == APPLE_ICON_SIZE else stock
