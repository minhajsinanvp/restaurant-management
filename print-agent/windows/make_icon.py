"""build.ps1: the app / installer icon (.ico) from the MeelMate logo, or a drawn printer."""
import sys
from pathlib import Path

from PIL import Image

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.parent.mkdir(parents=True, exist_ok=True)
if src.is_file():
    img = Image.open(src).convert("RGBA")
    side = max(img.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    img = square
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core"))
    from meelmate_print.win_app import tray_image

    img = tray_image("online").resize((256, 256))
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(f"icon -> {out}")
