"""Core A/V sync analysis engine using ffprobe, ffmpeg, and numpy."""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

import numpy as np


class AnalysisError(RuntimeError):
    """Raised when media probing or decoding fails."""


@dataclass
class MediaInfo:
    duration_ms: float
    fps: float
    fps_raw: str
    frame_count: int
    width: int
    height: int
    video_codec: str
    audio_codec: str
    sample_rate: int
    channels: int


def _parse_rate(rate_str: str | None) -> float:
    if not rate_str or rate_str in ("0/0", "N/A"):
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return float(num) / d if d != 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return float(rate_str)
    except ValueError:
        return 0.0


def probe_media(video_path: Path) -> MediaInfo:
    """Inspect video and audio stream metadata with ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise AnalysisError(f"ffprobe failed: {proc.stderr.strip() or 'unreadable media file'}")

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AnalysisError(f"Failed to parse ffprobe output: {exc}") from exc

    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if v_stream is None:
        raise AnalysisError("No video stream found in uploaded file.")
    if a_stream is None:
        raise AnalysisError("No audio stream found in uploaded file.")

    fmt = data.get("format", {})
    duration_s = 0.0
    for candidate in (
        fmt.get("duration"),
        v_stream.get("duration"),
        a_stream.get("duration"),
    ):
        if candidate and candidate != "N/A":
            try:
                duration_s = float(candidate)
                if duration_s > 0:
                    break
            except ValueError:
                pass

    avg_fps = _parse_rate(v_stream.get("avg_frame_rate"))
    r_fps = _parse_rate(v_stream.get("r_frame_rate"))
    fps = avg_fps if 1.0 <= avg_fps <= 1000.0 else (r_fps if 1.0 <= r_fps <= 1000.0 else 30.0)
    fps_raw = v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or f"{fps:.3f}"

    nb_frames = 0
    if v_stream.get("nb_frames") and str(v_stream["nb_frames"]).isdigit():
        nb_frames = int(v_stream["nb_frames"])
    elif duration_s > 0:
        nb_frames = int(round(duration_s * fps))

    return MediaInfo(
        duration_ms=round(duration_s * 1000.0, 2),
        fps=round(fps, 4),
        fps_raw=fps_raw,
        frame_count=nb_frames,
        width=int(v_stream.get("width") or 0),
        height=int(v_stream.get("height") or 0),
        video_codec=str(v_stream.get("codec_name") or "unknown"),
        audio_codec=str(a_stream.get("codec_name") or "unknown"),
        sample_rate=int(a_stream.get("sample_rate") or 48000),
        channels=int(a_stream.get("channels") or 1),
    )


def extract_audio_pcm(video_path: Path, target_sr: int = 48000) -> np.ndarray:
    """Extract mono 16-bit signed PCM audio normalized to [-1.0, 1.0]."""
    cmd = [
        "ffmpeg",
        "-v", "error",
        "-i", str(video_path),
        "-vn",
        "-ac", "1",
        "-ar", str(target_sr),
        "-f", "s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=120)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AnalysisError(f"Audio extraction failed: {err}")
    if not proc.stdout:
        raise AnalysisError("Extracted audio stream was empty.")

    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    return samples


def extract_visual_luminance(
    video_path: Path,
    fps: float,
    roi_fraction: float = 0.5,
) -> tuple[np.ndarray, float]:
    """Extract per-frame center-ROI mean luminance (0..255) at CFR aligned with audio t=0."""
    roi = max(0.1, min(1.0, roi_fraction))
    # Cap decoding CFR to 240 fps to bound memory on high-speed clips
    decode_fps = min(max(fps, 10.0), 240.0)
    size = 32
    vf = f"crop=iw*{roi:.3f}:ih*{roi:.3f},scale={size}:{size},format=gray"

    cmd = [
        "ffmpeg",
        "-v", "error",
        "-i", str(video_path),
        "-an",
        "-vf", vf,
        "-fps_mode", "cfr",
        "-r", f"{decode_fps:.6f}",
        "-f", "rawvideo",
        "-pix_fmt", "gray",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=120)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AnalysisError(f"Video luminance extraction failed: {err}")

    frame_bytes = size * size
    n_frames = len(proc.stdout) // frame_bytes
    if n_frames == 0:
        raise AnalysisError("Extracted video stream contained 0 frames.")

    raw = np.frombuffer(proc.stdout[: n_frames * frame_bytes], dtype=np.uint8)
    frames = raw.reshape((n_frames, frame_bytes))
    luma = frames.mean(axis=1).astype(np.float32)
    return luma, decode_fps


def compute_audio_envelope(samples: np.ndarray, sr: int = 48000) -> tuple[np.ndarray, float]:
    """Compute 1 ms hop (2 ms window) RMS envelope. Returns (env, hop_ms)."""
    hop = max(1, int(round(sr * 0.001)))  # 1 ms = 48 samples
    win = hop * 2  # 2 ms = 96 samples
    if len(samples) < win:
        return np.abs(samples), 1000.0 / sr

    n_frames = (len(samples) - win) // hop + 1
    # Fast strided RMS calculation
    strides = (samples.strides[0] * hop, samples.strides[0])
    windows = np.lib.stride_tricks.as_strided(samples, shape=(n_frames, win), strides=strides)
    env = np.sqrt(np.mean(windows * windows, axis=1, dtype=np.float32))
    hop_ms = (hop / sr) * 1000.0
    return env, hop_ms


def detect_audio_onsets(
    env: np.ndarray,
    hop_ms: float,
    threshold_ratio: float = 0.35,
    refractory_ms: float = 250.0,
) -> list[float]:
    """Detect sharp audio beep/pop onset timestamps in milliseconds."""
    if len(env) < 5:
        return []

    floor = float(np.percentile(env, 20))
    peak = float(np.max(env))
    span = peak - floor
    if span < 0.015:
        return []

    thresh = floor + max(0.05, min(0.95, threshold_ratio)) * span
    refractory_steps = max(1, int(round(refractory_ms / hop_ms)))

    onsets: list[float] = []
    i = 1
    n = len(env)
    while i < n:
        if env[i] >= thresh and env[i - 1] < thresh:
            # Look ahead slightly (up to 25 ms) to find local peak for precise onset backtrack
            look_ahead = min(n, i + max(1, int(round(25.0 / hop_ms))))
            local_peak = float(np.max(env[i:look_ahead]))
            onset_level = floor + 0.12 * (local_peak - floor)

            # Backtrack up to 15 ms to find where the rising edge actually starts
            back_limit = max(0, i - max(1, int(round(15.0 / hop_ms))))
            j = i
            while j > back_limit and env[j - 1] >= onset_level:
                j -= 1

            # Linear interpolation between j-1 and j if possible
            t_ms = j * hop_ms
            if j > 0 and env[j] > env[j - 1]:
                frac = (onset_level - float(env[j - 1])) / float(env[j] - env[j - 1])
                frac = max(0.0, min(1.0, frac))
                t_ms = (j - 1 + frac) * hop_ms

            onsets.append(round(t_ms, 2))
            i += refractory_steps
        else:
            i += 1

    return onsets


def detect_visual_onsets(
    luma: np.ndarray,
    fps: float,
    threshold_ratio: float = 0.45,
    refractory_ms: float = 250.0,
) -> list[float]:
    """Detect sharp visual flash onset timestamps in milliseconds."""
    if len(luma) < 3:
        return []

    baseline = float(np.median(luma))
    peak = float(np.max(luma))
    span = peak - baseline
    if span < 12.0:
        return []

    thresh = baseline + max(0.1, min(0.95, threshold_ratio)) * span
    frame_ms = 1000.0 / fps
    refractory_frames = max(1, int(round(refractory_ms / frame_ms)))

    onsets: list[float] = []
    i = 1
    n = len(luma)
    while i < n:
        if luma[i] >= thresh and luma[i - 1] < thresh:
            onsets.append(round(i * frame_ms, 2))
            i += refractory_frames
        else:
            i += 1

    return onsets


def pair_onsets(
    visual_ms: list[float],
    audio_ms: list[float],
    max_window_ms: float = 500.0,
) -> list[dict[str, Any]]:
    """Pair visual flash onsets with nearest audio onsets within +-max_window_ms."""
    candidates: list[tuple[float, int, int]] = []
    for vi, v in enumerate(visual_ms):
        for ai, a in enumerate(audio_ms):
            diff = abs(a - v)
            if diff <= max_window_ms:
                candidates.append((diff, vi, ai))

    candidates.sort(key=lambda x: x[0])
    used_v: set[int] = set()
    used_a: set[int] = set()
    matched: list[tuple[float, float]] = []

    for _, vi, ai in candidates:
        if vi in used_v or ai in used_a:
            continue
        used_v.add(vi)
        used_a.add(ai)
        matched.append((visual_ms[vi], audio_ms[ai]))

    matched.sort(key=lambda pair: pair[0])

    hits: list[dict[str, Any]] = []
    for idx, (v_t, a_t) in enumerate(matched, start=1):
        offset = round(a_t - v_t, 1)
        if abs(offset) <= 25.0:
            status = "in_sync"
        elif offset > 0:
            status = "audio_late"
        else:
            status = "audio_early"
        hits.append({
            "index": idx,
            "visual_ms": round(v_t, 1),
            "audio_ms": round(a_t, 1),
            "offset_ms": offset,
            "status": status,
        })
    return hits


def _downsample_max_pool(values: np.ndarray, step_ms: float, max_points: int = 1200) -> list[dict[str, float]]:
    """Downsample a 1D curve preserving peaks (max-pooling per bucket), normalized 0..1."""
    n = len(values)
    if n == 0:
        return []

    vmin = float(np.min(values))
    vmax = float(np.max(values))
    span = vmax - vmin if vmax > vmin else 1.0
    norm = (values - vmin) / span

    if n <= max_points:
        return [
            {"t": round(i * step_ms, 1), "v": round(float(norm[i]), 4)}
            for i in range(n)
        ]

    bucket = n / max_points
    out: list[dict[str, float]] = []
    for b in range(max_points):
        start = int(math.floor(b * bucket))
        end = max(start + 1, int(math.floor((b + 1) * bucket)))
        seg = norm[start:end]
        local_idx = int(np.argmax(seg))
        t = (start + local_idx) * step_ms
        out.append({"t": round(t, 1), "v": round(float(seg[local_idx]), 4)})
    return out


def _build_verdict(hits: list[dict[str, Any]]) -> dict[str, Any]:
    if not hits:
        return {
            "verdict": "no_hits",
            "verdict_label": "No Flash/Beep Pairs Detected",
            "avg_offset_ms": None,
            "median_offset_ms": None,
            "min_offset_ms": None,
            "max_offset_ms": None,
            "jitter_ms": None,
            "std_ms": None,
            "guidance": [
                "No paired visual flash + audio beep hits were found automatically.",
                "If you used a non-flash test (clapper, bouncing ball, or dim room), use the manual marker tools below on the waveform chart or video scrubber.",
                "You can also lower the Visual or Audio sensitivity thresholds in Advanced Settings and re-run.",
            ],
        }

    offsets = [h["offset_ms"] for h in hits]
    avg = round(float(np.mean(offsets)), 1)
    med = round(float(np.median(offsets)), 1)
    mn = round(float(min(offsets)), 1)
    mx = round(float(max(offsets)), 1)
    jitter = round(mx - mn, 1)
    std = round(float(np.std(offsets)), 1)

    if abs(avg) <= 25.0:
        verdict = "in_sync"
        label = "In Sync"
        guidance = [
            "Measured offset is within ±25 ms (imperceptible to most viewers).",
            "If the customer still notices intermittent lag, capture a clip during a 5.1/Atmos stream (e.g. Netflix or Apple TV+) vs stereo (YouTube) to check for format-dependent delay.",
        ]
    elif avg > 25.0:
        verdict = "audio_late"
        label = "Audio Late (Behind Video)"
        guidance = [
            f"Audio is lagging video by ~{abs(avg):.0f} ms. Soundbar/AVR lip-sync delay sliders (like Sonos TV Dialog Sync) can only delay audio further—make sure they are set to 0.",
            "On the TV: set eARC Mode to Auto, Pass-Through Mode to Auto/Prioritize Pass-Through, and test toggling TV A/V Sync Off.",
            "On Apple TV 4K: if the TV is ARC-only or still transcoding Dolby MAT/LPCM, set Audio Format → Change Format: On → Dolby Digital 5.1 (removes Atmos but typically eliminates ARC lag).",
            "If the customer needs Atmos on an ARC-only TV without delay, insert an eARC extractor (e.g. HDFury Arcana) between the source and the TV/soundbar.",
        ]
    else:
        verdict = "audio_early"
        label = "Audio Early (Ahead of Video)"
        guidance = [
            f"Audio is arriving ~{abs(avg):.0f} ms before the picture (video processing latency on the TV is higher than the audio path).",
            f"Add ~{abs(avg):.0f} ms of audio delay in the soundbar/AVR (e.g. Sonos app → TV Dialog Sync, or receiver Lip-Sync Delay).",
            "On the TV: check if Game Mode or disabling extra motion/noise processing reduces video latency.",
        ]

    if len(hits) >= 2 and jitter > 40.0:
        guidance.append(
            f"High jitter detected ({jitter:.0f} ms spread across {len(hits)} hits). Check for variable frame rate playback, Match Frame Rate switching, or an unstable ARC/eARC handshake."
        )

    return {
        "verdict": verdict,
        "verdict_label": label,
        "avg_offset_ms": avg,
        "median_offset_ms": med,
        "min_offset_ms": mn,
        "max_offset_ms": mx,
        "jitter_ms": jitter,
        "std_ms": std,
        "guidance": guidance,
    }


def analyze_video(
    video_path: Path,
    audio_threshold: float = 0.35,
    visual_threshold: float = 0.45,
    max_window_ms: float = 500.0,
    roi_fraction: float = 0.5,
) -> dict[str, Any]:
    """Run full A/V sync analysis and return JSON-serializable results."""
    info = probe_media(video_path)
    samples = extract_audio_pcm(video_path, target_sr=48000)
    luma, decode_fps = extract_visual_luminance(video_path, fps=info.fps, roi_fraction=roi_fraction)

    env, hop_ms = compute_audio_envelope(samples, sr=48000)
    audio_onsets = detect_audio_onsets(env, hop_ms=hop_ms, threshold_ratio=audio_threshold)
    visual_onsets = detect_visual_onsets(luma, fps=decode_fps, threshold_ratio=visual_threshold)

    hits = pair_onsets(visual_onsets, audio_onsets, max_window_ms=max_window_ms)
    summary = _build_verdict(hits)

    frame_ms = 1000.0 / decode_fps
    duration_ms = info.duration_ms
    if duration_ms <= 0:
        duration_ms = round(max(len(luma) * frame_ms, len(env) * hop_ms), 1)

    return {
        "media": {
            **asdict(info),
            "duration_ms": round(duration_ms, 1),
            "decode_fps": round(decode_fps, 4),
            "frame_duration_ms": round(frame_ms, 2),
        },
        "settings": {
            "audio_threshold": audio_threshold,
            "visual_threshold": visual_threshold,
            "max_window_ms": max_window_ms,
            "roi_fraction": roi_fraction,
        },
        "summary": {
            "hit_count": len(hits),
            "visual_onset_count": len(visual_onsets),
            "audio_onset_count": len(audio_onsets),
            **summary,
        },
        "hits": hits,
        "visual_onsets_ms": [round(t, 1) for t in visual_onsets],
        "audio_onsets_ms": [round(t, 1) for t in audio_onsets],
        "curves": {
            "visual": _downsample_max_pool(luma, step_ms=frame_ms, max_points=1200),
            "audio": _downsample_max_pool(env, step_ms=hop_ms, max_points=1200),
        },
    }
