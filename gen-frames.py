#!/usr/bin/env python3
"""Generate startup animation frames for the fastfetch logo.

Usage:
    ./gen-frames.py                # fade-in (default)
    ./gen-frames.py --style bob    # bobbing
    ./gen-frames.py --style pulse  # scale pulse

Output: ./frames/f00.png ... + frames/meta.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))

CANDIDATES = [
    os.path.join(HERE, "assets", "chibi.png"),
    os.path.expanduser("~/Downloads/Chibi_Bochi-removebg-preview.png"),
]

DURATION_MS = {"fade": 25, "bob": 70, "pulse": 70}


def find_source(explicit: str | None) -> str:
    if explicit:
        if not os.path.isfile(explicit):
            sys.exit(f"sumber gambar tidak ada: {explicit}")
        return explicit
    for path in CANDIDATES:
        if os.path.isfile(path):
            return path
    sys.exit("sumber gambar tidak ditemukan (pakai --source <path>)")


def with_alpha(img: Image.Image, factor: float) -> Image.Image:
    if factor >= 1.0:
        return img
    r, g, b, a = img.split()
    a = a.point(lambda v: int(round(v * factor)))
    return Image.merge("RGBA", (r, g, b, a))


def build_frames(style: str, base: Image.Image, count: int) -> list[Image.Image]:
    frames: list[Image.Image] = []

    for i in range(count):
        x = (i + 1) / count  # 0 < x <= 1, so frame 0 is never fully invisible

        if style == "fade":
            # smoothstep, but never fully invisible: no dead time at the start
            smooth = x * x * (3.0 - 2.0 * x)
            frames.append(with_alpha(base, 0.25 + 0.75 * smooth))

        elif style == "bob":
            amp = 8
            dy = round(amp * math.sin(2 * math.pi * i / count))
            canvas = Image.new("RGBA", (base.width, base.height + 2 * amp), (0, 0, 0, 0))
            canvas.paste(base, (0, amp + dy), base)
            frames.append(canvas)

        elif style == "pulse":
            s = 0.96 + 0.04 * x
            w = max(1, round(base.width * s))
            h = max(1, round(base.height * s))
            small = base.resize((w, h), Image.LANCZOS)
            canvas = Image.new("RGBA", base.size, (0, 0, 0, 0))
            canvas.paste(small, ((base.width - w) // 2, (base.height - h) // 2), small)
            frames.append(canvas)

        else:
            sys.exit(f"style tidak dikenal: {style}")

    return frames


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", help="PNG sumber (default: assets/chibi.png)")
    ap.add_argument("--out", default=os.path.join(HERE, "frames"))
    ap.add_argument("--style", default="fade", choices=["fade", "bob", "pulse"])
    ap.add_argument("--count", type=int, default=12)
    ap.add_argument("--height", type=int, default=320, help="tinggi frame dalam piksel")
    ap.add_argument("--duration", type=int, help="durasi per frame (ms)")
    args = ap.parse_args()

    src = find_source(args.source)
    img = Image.open(src).convert("RGBA")

    scale = args.height / img.height
    base = img.resize((max(1, round(img.width * scale)), args.height), Image.LANCZOS)

    os.makedirs(args.out, exist_ok=True)
    for name in os.listdir(args.out):
        if name.startswith("f") and name.endswith(".png"):
            os.remove(os.path.join(args.out, name))

    frames = build_frames(args.style, base, args.count)
    total = 0
    for i, frame in enumerate(frames):
        path = os.path.join(args.out, f"f{i:02d}.png")
        frame.save(path, optimize=True)
        total += os.path.getsize(path)

    meta = {
        "style": args.style,
        "count": len(frames),
        "duration_ms": args.duration or DURATION_MS[args.style],
        "source": os.path.basename(src),
        "width": base.width,
        "height": base.height,
    }
    with open(os.path.join(args.out, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
        fh.write("\n")

    print(f"sumber : {src}")
    print(f"gaya   : {meta['style']} ({meta['count']} frame, {meta['duration_ms']} ms)")
    print(f"ukuran : {base.width}x{base.height} px")
    print(f"total  : {total / 1024:.1f} KiB -> {args.out}")


if __name__ == "__main__":
    main()
