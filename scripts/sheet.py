"""Contact sheet of a run's screenshots: python scripts/sheet.py results/<run>/screens out.jpg [columns] [name filter]"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

src, out, n = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3
files = sorted(p for p in src.glob("*.png") if len(sys.argv) < 5 or sys.argv[4] in p.name)
W, H = 1920 // n, 1080 // n
im = Image.new("RGB", (W * n, (H + 14) * -(-len(files) // n)))
d = ImageDraw.Draw(im)
for i, p in enumerate(files):
    x, y = i % n * W, i // n * (H + 14)
    im.paste(Image.open(p).convert("RGB").resize((W, H)), (x, y + 14))
    d.text((x + 4, y + 1), p.stem, fill="yellow")
im.save(out, quality=80)
