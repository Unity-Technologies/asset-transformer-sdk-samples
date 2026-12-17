"""SGI image (.rgb, .rgba, .bw, .int, .inta, .sgi) to PNG with the standard library only.

OpenFlight models usually ship SGI textures, which the Asset Transformer SDK does not read
(material.getImportImageFormats() lists the formats it does). This decodes 8-bit SGI
images, verbatim or run-length encoded, and writes them as PNG for material.importImage.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

SGI_EXTENSIONS = {".rgb", ".rgba", ".bw", ".int", ".inta", ".sgi"}


def write_png(path, width: int, height: int, channels: int, rows: list[bytes]) -> None:
    """Write 8-bit rows (top to bottom) as PNG: grey, grey+alpha, RGB or RGBA."""
    color_type = {1: 0, 2: 4, 3: 2, 4: 6}[channels]
    raw = b"".join(b"\0" + row for row in rows)      # filter type 0 on every row

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n"
                           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def sgi_to_png(src, dst) -> None:
    data = Path(src).read_bytes()
    magic, rle, bytes_per_channel, _, width, height, channels = struct.unpack_from(">hBBHHHH", data, 0)
    if magic != 474 or bytes_per_channel != 1:
        raise ValueError(f"{src}: not an 8-bit SGI image")
    channels = max(channels, 1)
    planes = []                                       # SGI stores each channel as its own plane
    for z in range(channels):
        rows = []
        for y in range(height):
            if not rle:
                start = 512 + (z * height + y) * width
                rows.append(data[start:start + width])
                continue
            i = struct.unpack_from(">I", data, 512 + 4 * (z * height + y))[0]
            row = bytearray()
            while len(row) < width:
                code = data[i]
                i += 1
                count = code & 0x7F
                if not count:
                    break
                if code & 0x80:                       # a run of literal bytes
                    row += data[i:i + count]
                    i += count
                else:                                 # one byte repeated
                    row += bytes([data[i]]) * count
                    i += 1
            rows.append(bytes(row[:width]).ljust(width, b"\0"))
        planes.append(rows)
    # Interleave the planes, and turn SGI's bottom-up rows into PNG's top-down order.
    out = [bytes(b for pixel in zip(*(planes[z][y] for z in range(channels))) for b in pixel)
           for y in reversed(range(height))]
    write_png(dst, width, height, channels, out)
