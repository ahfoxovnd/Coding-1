"""Generate icon.ico / icon.png for the TFT Augment Overlay exe.

Drawn from scratch (no game assets): a gold chess pawn in front of a
prismatic augment hexagon on a dark navy rounded square.
Run before PyInstaller:  python make_icon.py
"""
import math
import os

from PIL import Image, ImageDraw

S = 1024


def build() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([32, 32, S - 32, S - 32], radius=200,
                        fill=(10, 20, 40, 255), outline=(200, 170, 110, 255), width=28)
    cx, cy = S // 2, S // 2 - 40

    def hexpts(r, rot=-90):
        return [(cx + r * math.cos(math.radians(rot + 60 * i)),
                 cy + r * math.sin(math.radians(rot + 60 * i))) for i in range(6)]

    d.polygon(hexpts(330), fill=(18, 52, 86, 255), outline=(242, 184, 75, 255), width=18)
    d.polygon(hexpts(270), fill=(24, 78, 120, 255))
    top = (cx, cy - 270)
    left = (cx - 234, cy + 135)
    right = (cx + 234, cy + 135)
    mid = (cx, cy + 40)
    d.polygon([top, left, mid], fill=(64, 190, 220, 255))
    d.polygon([top, mid, right], fill=(150, 90, 220, 255))
    d.polygon([left, (cx, cy + 270), mid], fill=(30, 130, 190, 255))
    d.polygon([right, mid, (cx, cy + 270)], fill=(110, 60, 180, 255))
    # chess pawn
    d.ellipse([cx - 95, cy - 230, cx + 95, cy - 40],
              fill=(245, 230, 200, 255), outline=(120, 85, 30, 255), width=10)
    d.rounded_rectangle([cx - 140, cy - 55, cx + 140, cy + 15], radius=30,
                        fill=(242, 184, 75, 255), outline=(120, 85, 30, 255), width=8)
    d.polygon([(cx - 85, cy + 15), (cx + 85, cy + 15),
               (cx + 150, cy + 215), (cx - 150, cy + 215)],
              fill=(245, 230, 200, 255), outline=(120, 85, 30, 255), width=10)
    d.rounded_rectangle([cx - 185, cy + 215, cx + 185, cy + 295], radius=35,
                        fill=(242, 184, 75, 255), outline=(120, 85, 30, 255), width=8)
    for (x, y, r) in [(200, 220, 28), (824, 260, 22), (790, 760, 26), (230, 790, 18)]:
        d.polygon([(x, y - r), (x + r // 3, y - r // 3), (x + r, y),
                   (x + r // 3, y + r // 3), (x, y + r), (x - r // 3, y + r // 3),
                   (x - r, y), (x - r // 3, y - r // 3)], fill=(255, 220, 130, 255))
    return img


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    img = build()
    img.save(os.path.join(here, "icon.png"))
    img.resize((256, 256), Image.LANCZOS).save(
        os.path.join(here, "icon.ico"), format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print("icon.ico / icon.png written")


if __name__ == "__main__":
    main()
