#!/usr/bin/env python3
"""Generate synthetic 60 fps A/V sync test clips with a known audio offset (ms).

Examples:
  python3 scripts/generate_test_clips.py --offset-ms 150 --output /tmp/test_late_150ms.mp4
  python3 scripts/generate_test_clips.py --offset-ms -80 --output /tmp/test_early_80ms.mp4
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def generate_clip(output: Path, offset_ms: float, duration_s: int = 5, fps: int = 60) -> None:
    """Create a 60 fps video with white flashes every 1.0s (starting at t=1.0s)
    and 1 kHz audio beeps shifted by offset_ms (+ = audio late, - = audio early).
    """
    flash_times = [t for t in range(1, duration_s)]
    v_expr = "+".join(rf"between(t,{t:.3f},{t + 0.050:.3f})" for t in flash_times)
    v_filter = (
        f"color=c=black:s=640x360:r={fps}:d={duration_s},"
        f"drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='{v_expr}'"
    )

    offset_s = offset_ms / 1000.0
    a_terms = []
    for t in flash_times:
        start = t + offset_s
        end = start + 0.050
        if start >= 0:
            a_terms.append(f"between(t,{start:.4f},{end:.4f})")
    a_gate = "+".join(a_terms)
    a_filter = f"aevalsrc=exprs='0.8*sin(2*PI*1000*t)*gt({a_gate},0)':s=48000:d={duration_s}"

    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-f", "lavfi", "-i", v_filter,
        "-f", "lavfi", "-i", a_filter,
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        "-c:a", "aac",
        "-b:a", "128k",
        str(output),
    ]
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic A/V sync test video.")
    parser.add_argument("--offset-ms", type=float, required=True, help="Audio offset in ms (+ late, - early)")
    parser.add_argument("--output", type=Path, required=True, help="Output .mp4 path")
    parser.add_argument("--duration", type=int, default=5, help="Duration in seconds (default: 5)")
    parser.add_argument("--fps", type=int, default=60, help="Frame rate (default: 60)")
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    generate_clip(args.output, offset_ms=args.offset_ms, duration_s=args.duration, fps=args.fps)
    print(f"Generated {args.output} (offset={args.offset_ms:+.1f} ms, {args.fps} fps, {args.duration}s)")


if __name__ == "__main__":
    main()
