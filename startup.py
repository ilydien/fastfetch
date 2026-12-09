#!/usr/bin/env python3
"""Animated fastfetch startup: fading logo + typewriter text.

Intended to be called from the shell rc as:

    script -qec "fastfetch -c ~/.config/fastfetch/config.jsonc --logo none" /dev/null \\
        | ~/.config/fastfetch/startup.py

The shell does the `script` call on purpose: that way fastfetch's parent chain
still ends at the real terminal, so the `terminal` module reports kitty (and not
"python3"). Falls back to a plain fastfetch run whenever animation is not
possible (non-kitty terminal, tmux, small window, missing frames, ...).

Usage:
    ./startup.py                 # animate (reads text from stdin if piped)
    ./startup.py --dry-run       # print diagnostics only
    ./startup.py --plain         # force the static fallback
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_CONFIG = os.path.join(HERE, "config.jsonc")
DEFAULT_FRAMES = os.path.join(HERE, "frames")

IMAGE_ID = 777001
PLACEMENT_ID = 1

# Escapes (CSI) must never be split in half while "typing".
ANSI_RE = re.compile(r"(\x1b\[[0-9;?]*[ -/]*[@-~])")

MIN_ROWS = 16  # keep a margin below the info box


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def is_kitty() -> bool:
    if os.environ.get("TMUX") or os.environ.get("STY"):
        return False  # needs passthrough, not worth it for a startup splash
    if not os.environ.get("KITTY_WINDOW_ID") and os.environ.get("TERM") != "xterm-kitty":
        return False
    return shutil.which("fastfetch") is not None


def terminal_rows() -> int:
    try:
        return os.get_terminal_size(sys.stdout.fileno()).lines
    except OSError:
        return 0


def fallback(config: str) -> None:
    exe = shutil.which("fastfetch")
    if exe is None:
        return
    try:
        os.execv(exe, [exe, "-c", config])
    except OSError:
        pass


def clean_text(raw: str) -> str:
    text = raw.replace("\r", "")
    # terminal queries sometimes leak into a pty capture
    for junk in ("\x1b[18t", "\x1b[14t", "\x1b[?25l", "\x1b[?25h"):
        text = text.replace(junk, "")
    return text


def fetch_text(config: str) -> str | None:
    """Get fastfetch output (without logo) while keeping ANSI colors."""
    if shutil.which("fastfetch") is None:
        return None

    # Preferred: the shell already piped a colored pty capture into us.
    if not sys.stdin.isatty():
        try:
            piped = sys.stdin.read()
        except (OSError, UnicodeDecodeError):
            piped = ""
        if piped.strip():
            return clean_text(piped)

    plain_cmd = ["fastfetch", "-c", config, "--logo", "none"]
    data = b""

    if shutil.which("script"):
        cmd = " ".join(shlex.quote(part) for part in plain_cmd)
        try:
            proc = subprocess.run(
                ["script", "-qec", cmd, "/dev/null"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            data = proc.stdout
        except (OSError, subprocess.SubprocessError):
            data = b""

    if not data:
        try:
            data = subprocess.run(
                plain_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return None

    return clean_text(data.decode("utf-8", "replace"))


def pad_lines(text: str, pad: int) -> str:
    prefix = " " * pad
    out = []
    for line in text.split("\n"):
        out.append(prefix + line if line else line)
    return "\n".join(out)


def chunks_of(text: str, count: int) -> list[str]:
    tokens = [tok for tok in ANSI_RE.split(text) if tok]
    if not tokens:
        return []
    size = max(1, -(-len(tokens) // count))
    return ["".join(tokens[i : i + size]) for i in range(0, len(tokens), size)]


def image_escape(path: str, cols: int, rows: int) -> str:
    payload = base64.b64encode(path.encode()).decode()
    return (
        f"\x1b_Ga=T,f=100,t=f,i={IMAGE_ID},p={PLACEMENT_ID},"
        f"c={cols},r={rows},z=-1,q=2;{payload}\x1b\\"
    )


def load_frames(directory: str) -> tuple[list[str], int]:
    if not os.path.isdir(directory):
        return [], 0
    frames = sorted(
        os.path.join(directory, name)
        for name in os.listdir(directory)
        if name.startswith("f") and name.endswith(".png")
    )
    duration = 55
    meta_path = os.path.join(directory, "meta.json")
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as fh:
                duration = int(json.load(fh).get("duration_ms", duration))
        except (OSError, ValueError, TypeError):
            pass
    return frames, duration


def png_size(path: str) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def cell_size() -> tuple[float, float] | None:
    """Cell size in pixels, asked from kitty itself."""
    try:
        cols, rows = os.get_terminal_size(sys.stdout.fileno())
    except OSError:
        return None
    kitten = shutil.which("kitty")
    if not kitten or cols <= 0 or rows <= 0:
        return None
    try:
        out = subprocess.run(
            [kitten, "+kitten", "icat", "--print-window-size"],
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout.strip()
        px_w, px_h = (int(value) for value in out.lower().split("x"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if px_w <= 0 or px_h <= 0:
        return None
    return px_w / cols, px_h / rows



# --------------------------------------------------------------------------- #
# render
# --------------------------------------------------------------------------- #
def render(text: str, frames: list[str], duration_ms: int, cols: int, rows: int) -> None:
    steps = max(len(frames), 1)
    parts = chunks_of(text, steps)
    delay = max(0.0, duration_ms / 1000)

    out = sys.stdout
    try:
        out.write("\x1b[?25l")  # hide cursor
        out.write("\x1b[H\x1b[2J")  # home + clear

        for step in range(steps):
            if frames:
                frame = frames[min(step, len(frames) - 1)]
                # place every frame at the top-left corner, independent of
                # where the typewriter cursor currently is
                out.write("\x1b7\x1b[H")
                out.write(image_escape(frame, cols, rows))
                out.write("\x1b8")
            if step < len(parts):
                out.write(parts[step])
            out.flush()
            if step < steps - 1:
                time.sleep(delay)

        if len(parts) > steps:
            out.write("".join(parts[steps:]))
        out.write("\x1b[?25h")  # show cursor
        out.flush()
    except (BrokenPipeError, KeyboardInterrupt):
        try:
            out.write("\x1b[?25h")
            out.flush()
        except OSError:
            pass


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--frames", default=DEFAULT_FRAMES)
    ap.add_argument("--pad", type=int, default=None, help="kolom teks dari kiri (auto)")
    ap.add_argument("--logo-cols", type=int, default=None, help="lebar logo (auto)")
    ap.add_argument("--logo-rows", type=int, default=9)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--plain", action="store_true", help="langsung fastfetch statis")
    args = ap.parse_args()

    if args.plain:
        fallback(args.config)
        return
    if not args.dry_run and not is_kitty():
        fallback(args.config)
        return

    text = fetch_text(args.config)
    frames, duration = load_frames(args.frames)

    if text is None or not frames:
        fallback(args.config)
        return

    # --- geometry -----------------------------------------------------------
    size = png_size(frames[0]) or (1, 1)
    cells = cell_size()
    if cells:
        cell_w, cell_h = cells
    else:
        cell_w, cell_h = 9.0, 20.0  # sane default: 1:2.2 cells

    logo_rows = max(1, args.logo_rows)
    if args.logo_cols:
        logo_cols = args.logo_cols
    else:
        # width so the image keeps its aspect ratio at `logo_rows` tall
        logo_cols = max(1, round(logo_rows * (cell_h / cell_w) * (size[0] / size[1])))
    pad = args.pad if args.pad is not None else logo_cols + 4

    text = pad_lines(text, pad)
    rows_needed = text.count("\n")
    available = terminal_rows()

    if args.dry_run:
        print(f"config   : {args.config}")
        print(f"frames   : {len(frames)} @ {duration} ms")
        print(f"teks     : {rows_needed} baris, {len(text)} byte")
        print(f"cell     : {cell_w:.2f} x {cell_h:.2f} px")
        print(f"logo     : {logo_cols} x {logo_rows} sel (pad {pad})")
        print(f"terminal : {available} baris (butuh >= {MIN_ROWS})")
        print(f"chunks   : {len(chunks_of(text, max(len(frames), 1)))}")
        print(f"escape   : {image_escape(frames[0], logo_cols, logo_rows)!r}")
        print("--- teks ---")
        print(text)
        return

    if available and (available < MIN_ROWS or rows_needed + 4 > available):
        fallback(args.config)
        return

    render(text, frames, duration, logo_cols, logo_rows)


if __name__ == "__main__":
    main()
