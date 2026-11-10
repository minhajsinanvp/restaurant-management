"""Shop logo on bills (agent 1.2.7, print-agent.md § 1.2.7 extras; server: print-jobs.md
§ Printer setup checklist + 1.2.7 extras, 7). BILL payload ``logo: {url, width_px}``.

The agent downloads a logo once (on its own thread, 10 s timeout, <= 1 MB), keeps the file in
``<support>/logo-cache/<sha1 of url>.img`` and turns it into a 1-bit raster no wider than the
paper (384 dots on 58 mm, 576 on 80 mm), at most 240 dots tall. Until the file is there, or if
anything fails (no Pillow, bad image, network), bills print without a logo; never fail a bill.
"""
from __future__ import annotations

import hashlib
import io
import threading
import time
from pathlib import Path
from typing import Any, Callable

MAX_DOWNLOAD_BYTES = 1024 * 1024
DOWNLOAD_TIMEOUT = 10.0
RETRY_AFTER_SECONDS = 600.0  # a failed URL is tried again after 10 min
MAX_HEIGHT_DOTS = 240  # ~30 mm
PAPER_DOTS = {58: 384, 80: 576}

Raster = tuple  # (width_bytes, height, data)


def paper_dots(paper_mm: int) -> int:
    return PAPER_DOTS.get(int(paper_mm or 58), 384)


def image_to_raster(raw: bytes, max_dots: int, width_px: Any = None,
                    max_height: int = MAX_HEIGHT_DOTS) -> Raster | None:
    """Image bytes → ``(width_bytes, height, data)`` for ``GS v 0`` (1 = black), or None."""
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            white = Image.new("RGBA", img.size, (255, 255, 255, 255))
            white.alpha_composite(img)
            img = white
        img = img.convert("L")
        try:
            want = int(width_px) if width_px else img.width
        except (TypeError, ValueError):
            want = img.width
        width = max(8, min(want, max_dots, img.width * 4))
        height = max(1, round(img.height * width / img.width))
        if height > max_height:
            width = max(8, round(width * max_height / height))
            height = max_height
        img = img.resize((width, height))
        bw = img.point(lambda v: 255 if v < 128 else 0).convert("1")  # dark → 1 bit (black dot)
        data = bw.tobytes()  # rows packed MSB first, padded to whole bytes
        width_bytes = (width + 7) // 8
        if len(data) != width_bytes * height:
            return None
        return width_bytes, height, data
    except Exception:
        return None


class LogoCache:
    """``raster(logo, paper_mm)`` → a raster when the file is cached, else None (and starts a
    download in the background). Thread-safe enough for one agent loop + one download thread."""

    def __init__(self, folder: Path | None, *, fetch: Callable[[str], bytes] | None = None,
                 spawn: Callable[[Callable[[], None]], None] | None = None,
                 clock: Callable[[], float] = time.monotonic, log: Callable[[str], None] = lambda m: None):
        self.folder = Path(folder) if folder else None
        self.fetch = fetch or _download
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, name="logo", daemon=True).start())
        self.clock = clock
        self.log = log
        self._busy: set[str] = set()
        self._failed: dict[str, float] = {}
        self._rasters: dict[tuple, Raster | None] = {}

    def path(self, url: str) -> Path | None:
        if self.folder is None:
            return None
        return self.folder / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".img")

    def raster(self, logo: Any, paper_mm: int) -> Raster | None:
        try:
            if not isinstance(logo, dict) or not str(logo.get("url") or "").startswith(("http://", "https://")):
                return None
            url = str(logo["url"])
            key = (url, int(paper_mm or 58), logo.get("width_px"))
            if key in self._rasters:
                return self._rasters[key]
            path = self.path(url)
            if path is None:
                return None
            if not path.exists():
                self._start(url, path)
                return None
            raster = image_to_raster(path.read_bytes(), paper_dots(paper_mm), logo.get("width_px"))
            if raster is None:
                self.log("logo: can't read the image (bill prints without it)")
            self._rasters[key] = raster
            return raster
        except Exception:
            return None

    def _start(self, url: str, path: Path) -> None:
        if url in self._busy or self.clock() - self._failed.get(url, -1e9) < RETRY_AFTER_SECONDS:
            return
        self._busy.add(url)

        def run():
            try:
                data = self.fetch(url)
                if not data or len(data) > MAX_DOWNLOAD_BYTES:
                    raise ValueError(f"{len(data or b'')} bytes")
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + ".tmp")
                tmp.write_bytes(data)
                tmp.replace(path)
                self.log(f"logo downloaded ({len(data) // 1024} KB)")
            except Exception as exc:
                self._failed[url] = self.clock()
                self.log(f"logo download failed: {str(exc)[:120]}")
            finally:
                self._busy.discard(url)

        try:
            self.spawn(run)
        except Exception:
            self._busy.discard(url)


def _download(url: str) -> bytes:
    import requests

    with requests.get(url, timeout=(5, DOWNLOAD_TIMEOUT), stream=True) as res:
        res.raise_for_status()
        out = bytearray()
        for chunk in res.iter_content(65536):
            out += chunk
            if len(out) > MAX_DOWNLOAD_BYTES:
                raise ValueError("logo file too big")
        return bytes(out)
