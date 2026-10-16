"""Menu / category image upload validation — docs/v2/types/catalog.md ("Images").

The file's real format is checked with Pillow (magic bytes + full decode check), never the
extension or the client's content type. Allowed: JPEG, PNG, WebP. Everything else (SVG, GIF,
HTML renamed to .png, …) is rejected with 400 ``validation_error``.

Settings (optional, read with ``getattr``):

* ``CATALOG_IMAGE_MAX_BYTES``  — default 2 MiB
* ``CATALOG_IMAGE_MAX_PIXELS`` — default 25 000 000 (≈ 5000×5000; decompression-bomb guard)
"""
from __future__ import annotations

from django.conf import settings

ALLOWED_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_PIXELS = 25_000_000
TYPE_MESSAGE = "Image must be a JPEG, PNG or WebP file."


class ImageRejected(ValueError):
    """Clear, user-facing reason the upload was refused."""


def max_bytes() -> int:
    return int(getattr(settings, "CATALOG_IMAGE_MAX_BYTES", DEFAULT_MAX_BYTES) or DEFAULT_MAX_BYTES)


def _size_label(n: int) -> str:
    mb = n / (1024 * 1024)
    return f"{mb:g} MB" if mb >= 1 else f"{n // 1024} KB"


def validate_catalog_image(upload) -> str:
    """Raise :class:`ImageRejected` unless ``upload`` is a real JPEG/PNG/WebP within limits.

    On success rewinds the file, renames it to ``image.<ext>`` for the detected format and
    returns that extension.
    """
    from PIL import Image, UnidentifiedImageError

    if upload is None:
        raise ImageRejected("No image file was uploaded (field 'image').")
    limit = max_bytes()
    size = getattr(upload, "size", None)
    if size is not None and size > limit:
        raise ImageRejected(f"Image must be {_size_label(limit)} or smaller.")
    if not size:
        raise ImageRejected("The uploaded image is empty.")

    max_pixels = int(getattr(settings, "CATALOG_IMAGE_MAX_PIXELS", DEFAULT_MAX_PIXELS) or DEFAULT_MAX_PIXELS)
    try:
        upload.seek(0)
        with Image.open(upload) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                raise ImageRejected(TYPE_MESSAGE)
            width, height = img.size
            if width <= 0 or height <= 0 or width * height > max_pixels:
                raise ImageRejected("Image dimensions are too large.")
            img.verify()  # structural check (truncated / corrupt files)
    except ImageRejected:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError):
        raise ImageRejected(TYPE_MESSAGE)
    except Exception:
        raise ImageRejected("The image file is corrupt or unreadable.")
    finally:
        try:
            upload.seek(0)
        except Exception:
            pass

    ext = ALLOWED_FORMATS[fmt]
    upload.name = f"image.{ext}"
    if hasattr(upload, "content_type"):
        upload.content_type = "image/jpeg" if ext == "jpg" else f"image/{ext}"
    return ext
