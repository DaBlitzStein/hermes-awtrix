"""Tiny PNG generator for clock icons, standard library only.

The panel is 32x8, so an icon is a 32x8 RGBA image. Shapes are drawn on a pixel
grid and encoded as PNG by hand (zlib + CRC), which keeps the plugin free of
Pillow while letting the agent create its own icons.
"""

from __future__ import annotations

import struct
import zlib
from typing import Callable, List, Sequence, Tuple

WIDTH, HEIGHT = 32, 8

RGB = Tuple[int, int, int]


def parse_color(value: str) -> RGB:
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        raise ValueError(f"not a colour: {value}")
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def _blank() -> List[List[Tuple[int, int, int, int]]]:
    return [[(0, 0, 0, 0)] * WIDTH for _ in range(HEIGHT)]


def _put(grid, x: int, y: int, color: RGB, alpha: int = 255) -> None:
    if 0 <= x < WIDTH and 0 <= y < HEIGHT:
        grid[y][x] = (*color, alpha)


def _line(grid, x0: int, y0: int, x1: int, y1: int, color: RGB) -> None:
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    while True:
        _put(grid, x0, y0, color)
        if x0 == x1 and y0 == y1:
            return
        err2 = 2 * err
        if err2 > -dy:
            err -= dy
            x0 += sx
        if err2 < dx:
            err += dx
            y0 += sy


def _rect(grid, x: int, y: int, w: int, h: int, color: RGB, fill: bool = False) -> None:
    if fill:
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                _put(grid, xx, yy, color)
    else:
        _line(grid, x, y, x + w - 1, y, color)
        _line(grid, x, y + h - 1, x + w - 1, y + h - 1, color)
        _line(grid, x, y, x, y + h - 1, color)
        _line(grid, x + w - 1, y, x + w - 1, y + h - 1, color)


def _disc(grid, cx: int, cy: int, r: int, color: RGB) -> None:
    for y in range(cy - r, cy + r + 1):
        for x in range(cx - r, cx + r + 1):
            if (x - cx) ** 2 + (y - cy) ** 2 <= r * r + r:
                _put(grid, x, y, color)


def draw_shape(shape: str, color: RGB) -> List[List[Tuple[int, int, int, int]]]:
    """Draw one of the built-in glyphs, centred on the panel."""
    grid = _blank()
    shape = shape.lower().strip()

    if shape == "check":
        _line(grid, 11, 4, 14, 7, color)
        _line(grid, 14, 7, 21, 0, color)
        _line(grid, 11, 5, 14, 8 - 1, color)
    elif shape == "cross":
        _line(grid, 11, 0, 20, 7, color)
        _line(grid, 20, 0, 11, 7, color)
    elif shape == "alert":
        _line(grid, 16, 0, 10, 7, color)
        _line(grid, 16, 0, 22, 7, color)
        _line(grid, 10, 7, 22, 7, color)
        _line(grid, 16, 2, 16, 5, color)
        _put(grid, 16, 6, color)
    elif shape == "heart":
        rows = [
            "01100110",
            "11111111",
            "11111111",
            "01111110",
            "00111100",
            "00011000",
        ]
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                if ch == "1":
                    _put(grid, 12 + x, 1 + y, color)
    elif shape == "dot":
        _disc(grid, 16, 3, 3, color)
    elif shape in {"arrow_up", "arrow_down", "arrow_left", "arrow_right"}:
        if shape == "arrow_up":
            _line(grid, 16, 0, 16, 7, color)
            _line(grid, 16, 0, 12, 3, color)
            _line(grid, 16, 0, 20, 3, color)
        elif shape == "arrow_down":
            _line(grid, 16, 0, 16, 7, color)
            _line(grid, 16, 7, 12, 4, color)
            _line(grid, 16, 7, 20, 4, color)
        elif shape == "arrow_left":
            _line(grid, 8, 3, 23, 3, color)
            _line(grid, 8, 3, 11, 0, color)
            _line(grid, 8, 3, 11, 6, color)
        else:
            _line(grid, 8, 3, 23, 3, color)
            _line(grid, 23, 3, 20, 0, color)
            _line(grid, 23, 3, 20, 6, color)
    elif shape.startswith("bars"):
        try:
            count = int(shape[4:] or "4")
        except ValueError:
            count = 4
        count = max(1, min(count, 16))
        step = WIDTH // count
        for index in range(count):
            height = 2 + (index * 6) // max(count - 1, 1)
            x = index * step + 1
            _rect(grid, x, HEIGHT - height, max(step - 2, 1), height, color, fill=True)
    elif shape == "border":
        _rect(grid, 0, 0, WIDTH, HEIGHT, color)
    else:
        raise ValueError(
            "unknown shape; use check, cross, alert, heart, dot, arrow_up, "
            "arrow_down, arrow_left, arrow_right, border, or bars<N>"
        )
    return grid


def draw_dots(color: RGB, count: int) -> List[List[Tuple[int, int, int, int]]]:
    grid = _blank()
    count = max(1, min(count, 8))
    gap = WIDTH // (count + 1)
    for index in range(count):
        _disc(grid, gap * (index + 1), 3, 1, color)
    return grid


def encode_png(grid: Sequence[Sequence[Tuple[int, int, int, int]]]) -> bytes:
    height = len(grid)
    width = len(grid[0]) if height else 0
    raw = bytearray()
    for row in grid:
        raw.append(0)  # filter: none
        for pixel in row:
            raw.extend(pixel)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def encode_gif(grid: Sequence[Sequence[Tuple[int, int, int, int]]]) -> bytes:
    """Encode the grid as a 2-colour GIF89a with a transparent index.

    AWTRIX answers "expected GIF or JPEG" to a PNG icon, so GIF is the format
    that actually lands in /ICONS. The LZW stream is emitted uncompressed — a
    clear code every two pixels keeps the code width at three bits — which is
    valid and far smaller than a full compressor here.
    """
    height = len(grid)
    width = len(grid[0]) if height else 0

    # Index 0: transparent. Index 1: the shape's colour (first lit pixel wins).
    colour = (255, 255, 255)
    for row in grid:
        for pixel in row:
            if pixel[3]:
                colour = (pixel[0], pixel[1], pixel[2])
                break
        else:
            continue
        break

    palette = bytes([0, 0, 0, colour[0], colour[1], colour[2]])
    indices = [1 if pixel[3] else 0 for row in grid for pixel in row]

    clear, end = 4, 5
    bits: List[int] = []

    def emit(code: int) -> None:
        for shift in range(3):          # 2^2 colours -> 3-bit codes
            bits.append((code >> shift) & 1)

    emit(clear)
    for position in range(0, len(indices), 2):
        emit(indices[position])
        if position + 1 < len(indices):
            emit(indices[position + 1])
        emit(clear)                      # resets the dictionary: codes stay 3 bits
    emit(end)

    packed = bytearray()
    byte = 0
    for index, bit in enumerate(bits):
        byte |= bit << (index % 8)
        if index % 8 == 7:
            packed.append(byte)
            byte = 0
    if len(bits) % 8:
        packed.append(byte)

    blocks = bytearray()
    for start in range(0, len(packed), 255):
        chunk = packed[start:start + 255]
        blocks.append(len(chunk))
        blocks.extend(chunk)
    blocks.append(0)

    return (b"GIF89a"
            + struct.pack("<HH", width, height)
            + bytes([0xF0, 0, 0])                    # GCT present, 2 entries
            + palette
            + b"\x21\xF9\x04\x01\x00\x00\x00\x00"     # transparent index 0
            + b"\x2C" + struct.pack("<HHHH", 0, 0, width, height) + b"\x00"
            + b"\x02"                                  # LZW minimum code size
            + bytes(blocks)
            + b"\x3B")


def preview(grid: Sequence[Sequence[Tuple[int, int, int, int]]], on: str = "#", off: str = ".") -> str:
    """Text preview of the icon, for the tool's answer."""
    lines = []
    for row in grid:
        lines.append("".join(on if pixel[3] else off for pixel in row))
    return "\n".join(lines)
