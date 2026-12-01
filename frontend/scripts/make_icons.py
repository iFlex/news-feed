"""Generate the PWA icons (no image libraries needed): a rounded indigo tile with a white 'N'.

Run from the repo root:  python frontend/scripts/make_icons.py
"""

import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "public"
BG = (79, 70, 229)  # indigo, matches the app's accent
FG = (255, 255, 255)


def png(width: int, height: int, pixels: list[list[tuple[int, int, int, int]]]) -> bytes:
    raw = b"".join(b"\x00" + b"".join(struct.pack("BBBB", *px) for px in row) for row in pixels)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def inside_rounded(x: float, y: float, size: int, radius: float) -> bool:
    cx = min(max(x, radius), size - radius)
    cy = min(max(y, radius), size - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius**2


def inside_n(x: float, y: float, size: int, inset: float) -> bool:
    """A geometric 'N': two vertical bars joined by a diagonal."""
    left, right = size * inset, size * (1 - inset)
    top, bottom = size * inset, size * (1 - inset)
    if not (top <= y <= bottom and left <= x <= right):
        return False
    bar = (right - left) * 0.22
    if x <= left + bar or x >= right - bar:
        return True
    t = (y - top) / (bottom - top)  # diagonal from top-left to bottom-right
    diag_x = left + bar / 2 + t * (right - left - bar)
    return abs(x - diag_x) <= bar * 0.62


def icon(size: int, maskable: bool = False) -> bytes:
    radius = 0 if maskable else size * 0.22  # maskable icons are cropped by the OS, so fill the square
    inset = 0.3 if maskable else 0.24
    rows = []
    for py in range(size):
        row = []
        for px in range(size):
            # 4x supersampling for smooth edges.
            cover_bg = cover_fg = 0
            for sy in (0.125, 0.375, 0.625, 0.875):
                for sx in (0.125, 0.375, 0.625, 0.875):
                    x, y = px + sx, py + sy
                    if maskable or inside_rounded(x, y, size, radius):
                        if inside_n(x, y, size, inset):
                            cover_fg += 1
                        else:
                            cover_bg += 1
            total = cover_bg + cover_fg
            if total == 0:
                row.append((0, 0, 0, 0))
                continue
            mix = cover_fg / total
            color = tuple(round(BG[i] * (1 - mix) + FG[i] * mix) for i in range(3))
            row.append((*color, round(255 * total / 16)))
        rows.append(row)
    return png(size, size, rows)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size, maskable in [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("icon-maskable-512.png", 512, True),
        ("apple-touch-icon.png", 180, True),  # iOS rounds the corners itself
        ("favicon-32.png", 32, False),
    ]:
        (OUT / name).write_bytes(icon(size, maskable))
        print("wrote", OUT / name)
