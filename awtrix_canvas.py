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


def _quantise(pixel: Tuple[int, int, int, int]) -> Tuple[int, int, int]:
    return (pixel[0] // 32 * 32, pixel[1] // 32 * 32, pixel[2] // 32 * 32)


def _gif_palette(grids: Sequence[Sequence[Sequence[Tuple[int, int, int, int]]]]):
    colours: List[Tuple[int, int, int]] = []
    for grid in grids:
        for row in grid:
            for pixel in row:
                if pixel[3]:
                    value = _quantise(pixel)
                    if value not in colours:
                        colours.append(value)
    return colours[:7]          # index 0 is the transparent slot


def _lzw(indices: Sequence[int], min_code: int) -> bytes:
    """Uncompressed LZW: a clear code every two pixels keeps the width fixed."""
    clear, end = 1 << min_code, (1 << min_code) + 1
    width = min_code + 1
    bits: List[int] = []

    def emit(code: int) -> None:
        for shift in range(width):
            bits.append((code >> shift) & 1)

    emit(clear)
    for position in range(0, len(indices), 2):
        emit(indices[position])
        if position + 1 < len(indices):
            emit(indices[position + 1])
        emit(clear)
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
    return bytes(blocks)


def encode_gif_frames(grids: Sequence[Sequence[Sequence[Tuple[int, int, int, int]]]],
                      delay_cs: int = 6, loop: bool = True) -> bytes:
    """Encode one or more grids as a GIF89a, optionally animated.

    AWTRIX accepts GIF or JPEG for icons and rejects PNG, so this is the format
    that matters. Colours are quantised to at most seven plus a transparent slot:
    a 32x8 panel has no use for a 256-colour table.
    """
    if not grids:
        raise ValueError("nothing to encode")
    height = len(grids[0])
    width = len(grids[0][0])
    palette = _gif_palette(grids)

    entries_bits = 1
    while (1 << (entries_bits + 1)) < len(palette) + 1:
        entries_bits += 1
    entries = 1 << (entries_bits + 1)
    min_code = max(2, entries_bits + 1)

    table = bytearray(b"\x00\x00\x00")
    for colour in palette:
        table.extend(bytes(colour))
    table.extend(b"\x00\x00\x00" * (entries - len(palette) - 1))

    out = bytearray(b"GIF89a")
    out += struct.pack("<HH", width, height)
    out += bytes([0x80 | 0x70 | entries_bits, 0, 0])
    out += table
    if loop and len(grids) > 1:
        out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00"

    lookup = {colour: index + 1 for index, colour in enumerate(palette)}
    for grid in grids:
        out += b"\x21\xF9\x04\x01" + struct.pack("<H", delay_cs) + b"\x00\x00"
        out += b"\x2C" + struct.pack("<HHHH", 0, 0, width, height) + b"\x00"
        out += bytes([min_code])
        indices = []
        for row in grid:
            for pixel in row:
                indices.append(lookup.get(_quantise(pixel), 0) if pixel[3] else 0)
        out += _lzw(indices, min_code)
    out += b"\x3B"
    return bytes(out)


def encode_gif(grid: Sequence[Sequence[Tuple[int, int, int, int]]]) -> bytes:
    """Single-frame GIF, kept for the simple shapes."""
    return encode_gif_frames([grid])


def draw_flames(frame: int = 0, total: int = 8) -> List[List[Tuple[int, int, int, int]]]:
    """A frame of fire: taller in the middle, licking with a per-column phase."""
    import math
    import random

    grid = _blank()
    rng = random.Random(20261212)
    heights = [rng.uniform(0.45, 1.0) for _ in range(WIDTH)]
    phases = [rng.uniform(0.0, 6.28) for _ in range(WIDTH)]

    for x in range(WIDTH):
        wobble = 0.62 + 0.38 * math.sin((frame / max(total, 1)) * 2 * math.pi + phases[x])
        column = heights[x] * wobble
        top = HEIGHT - max(1, int(round(column * HEIGHT)))
        for y in range(top, HEIGHT):
            depth = (y - top) / max(1, HEIGHT - top)
            if depth < 0.4:
                colour = (255, 200, 40)
            elif depth < 0.75:
                colour = (255, 110, 20)
            else:
                colour = (200, 30, 10)
            _put(grid, x, y, colour)
    return grid


def draw_confetti(frame: int = 0, total: int = 8) -> List[List[Tuple[int, int, int, int]]]:
    """A frame of confetti falling at different speeds."""
    import random

    grid = _blank()
    colours = [(255, 215, 0), (255, 64, 64), (64, 200, 255), (120, 255, 120)]
    rng = random.Random(99)
    pieces = [(rng.randrange(WIDTH), rng.uniform(0.4, 1.6), rng.choice(colours))
              for _ in range(26)]
    for x, speed, colour in pieces:
        y = int((frame * speed + x * 0.7) % HEIGHT)
        _put(grid, x, y, colour)
    return grid


def preview(grid: Sequence[Sequence[Tuple[int, int, int, int]]], on: str = "#", off: str = ".") -> str:
    """Text preview of the icon, for the tool's answer."""
    lines = []
    for row in grid:
        lines.append("".join(on if pixel[3] else off for pixel in row))
    return "\n".join(lines)
