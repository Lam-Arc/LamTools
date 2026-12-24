"""Complete the existing Sunday Windows ICO, retaining the original artwork.

The packaged ICO's 256-pixel light frame is the canonical Windows design.
Other PNG/SVG assets include a different dark theme and must not replace it.
Only missing small Windows frames are created; every original 64+ PNG payload
is copied without decoding or re-encoding. Run from anywhere with Pillow.
"""
from __future__ import annotations

import argparse
import io
import struct
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
FILES = (
    ROOT / "core/desktop/src-tauri/icons/icon.ico",
    ROOT / "core/desktop/app-icon.ico",
    ROOT / "core/desktop/ui/public/app-icon.ico",
    ROOT / "core/ui/public/app-icon.ico",
)
SMALL = (16, 20, 24, 32, 40, 48)
MASTER = (64, 80, 96, 128, 192, 256)
HEADER = struct.Struct("<HHH")
ENTRY = struct.Struct("<BBBBHHII")
PNG = b"\x89PNG\r\n\x1a\n"


def read_frames(data: bytes) -> dict[int, tuple[tuple[int, ...], bytes]]:
    reserved, kind, count = HEADER.unpack_from(data)
    if reserved != 0 or kind != 1 or count == 0:
        raise ValueError("Invalid Windows ICO header")
    frames = {}
    minimum_offset = HEADER.size + count * ENTRY.size
    for index in range(count):
        w, h, colors, reserved, planes, depth, length, offset = ENTRY.unpack_from(
            data, HEADER.size + index * ENTRY.size
        )
        size = w or 256
        if (h or 256) != size or size in frames or planes != 1 or depth != 32:
            raise ValueError(f"Invalid or duplicate {size}px icon frame")
        if offset < minimum_offset or offset + length > len(data):
            raise ValueError(f"Invalid {size}px icon payload bounds")
        payload = data[offset : offset + length]
        if not payload.startswith(PNG):
            raise ValueError(f"Expected original 32-bit PNG frame at {size}px")
        with Image.open(io.BytesIO(payload)) as image:
            if image.size != (size, size) or image.mode != "RGBA":
                raise ValueError(f"Unexpected image geometry or mode at {size}px")
        frames[size] = ((w, h, colors, reserved, planes, depth), payload)
    return frames


def complete(data: bytes) -> bytes:
    frames = read_frames(data)
    if not set(MASTER).issubset(frames):
        raise ValueError("Original full-size Windows artwork is missing")
    if set(frames) - set(MASTER + SMALL):
        raise ValueError("Unexpected icon sizes; inspect artwork before updating")
    with Image.open(io.BytesIO(frames[256][1])) as image:
        master = image.convert("RGBA")
    for size in SMALL:
        if size in frames:
            continue
        # Downsample the same light-mark frame; RGBA resampling keeps its
        # premultiplied edges and does not add padding or alter proportions.
        pixels = master.resize((size, size), Image.Resampling.LANCZOS)
        payload = io.BytesIO()
        pixels.save(payload, format="PNG", compress_level=9)
        frames[size] = ((size, size, 0, 0, 1, 32), payload.getvalue())

    descriptors = []
    payloads = []
    offset = HEADER.size + len(frames) * ENTRY.size
    for size, (metadata, payload) in sorted(frames.items()):
        descriptors.append(ENTRY.pack(*metadata, len(payload), offset))
        payloads.append(payload)
        offset += len(payload)
    result = HEADER.pack(0, 1, len(frames)) + b"".join(descriptors + payloads)
    assert all(read_frames(result)[size][1] == frames[size][1] for size in MASTER)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify resources without writing")
    args = parser.parse_args()
    original = FILES[0].read_bytes()
    expected = complete(original)
    if args.check:
        if any(path.read_bytes() != expected for path in FILES):
            raise SystemExit("Windows icon containers incomplete or divergent")
    else:
        # Never change either ICNS or the distinct PNG/SVG surface assets.
        for path in FILES:
            path.write_bytes(expected)
    print("Windows ICO frames:", ", ".join(map(str, sorted(read_frames(expected)))))


if __name__ == "__main__":
    main()
