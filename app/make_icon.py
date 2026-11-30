# -*- coding: utf-8 -*-
from pathlib import Path
from PIL import Image

src = Path(__file__).resolve().parent / "web" / "icon.png"
dst = Path(__file__).resolve().parent / "web" / "icon.ico"
img = Image.open(src).convert("RGBA")
img.save(dst, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(dst, dst.stat().st_size)
