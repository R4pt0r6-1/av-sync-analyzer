# A/V Sync Analyzer

A lightweight, self-hosted web app for measuring audio/video lip-sync delay (in milliseconds) from phone-recorded A/V sync test clips. Built with FastAPI + `ffmpeg`/`ffprobe` + `numpy` and designed for mobile use over Tailscale / Caddy on Unraid.

## Features

- **Handles phone recordings natively** — iPhone `.mov` (HEVC), `.mp4`, `.webm`, `.mkv`, and 60 / 120 / 240 fps clips via `ffmpeg`.
- **Automatic flash & beep onset detection** — extracts mono 48 kHz PCM audio (1 ms RMS envelope) and center-ROI per-frame luminance, then pairs each visual flash with its nearest audio beep.
- **Multi-hit & jitter reporting** — reports average, median, min, max, and spread/jitter across multiple flashes so you can spot inconsistent eARC/ARC delay.
- **Interactive dual-trace chart + manual override** — click on the waveform/luminance plot or scrub the local video frame-by-frame to manually place/nudge visual and audio markers (great for clapper or bouncing-ball tests).
- **Zero persistent storage** — uploaded clips are analyzed in a temporary directory (or `tmpfs`) and deleted immediately after analysis.
- **AV troubleshooting guidance** — gives actionable next steps based on whether audio is **Late** (positive ms, fix upstream TV/eARC/format) or **Early** (negative ms, add delay in Sonos TV Dialog Sync / AVR).

## Offset Convention

`offset_ms = audio_ms - visual_ms`

- **Positive (`+150 ms`) = Audio Late (Behind Video)** — sound arrives after the flash.
- **Negative (`-80 ms`) = Audio Early (Ahead of Video)** — sound arrives before the flash.
- **Within `±25 ms` = In Sync** — generally imperceptible.

## Tips for Shooting a Test Clip

1. Play a sharp flash-and-beep A/V sync test on the target source (e.g., Apple TV 4K YouTube/test video).
2. Record the TV screen with your phone at **60 fps** (or 120/240 fps slo-mo for tighter precision) for 5–10 seconds so you capture 4–8 hits.
3. Keep the flashing box near the center of the frame (or adjust **Center ROI** in Advanced Settings).

## Deploy on Unraid (Docker Compose Manager)

1. Clone this repo onto your Unraid server (for example under `/mnt/user/appdata/av-sync-analyzer`):

   ```bash
   git clone https://github.com/R4pt0r6-1/av-sync-analyzer.git /mnt/user/appdata/av-sync-analyzer
   ```

2. In Unraid **Docker Compose Manager**, create a new stack pointing to `/mnt/user/appdata/av-sync-analyzer` (or paste `docker-compose.yml`) and click **Compose Up**:

   ```yaml
   services:
     av-sync-analyzer:
       build: .
       container_name: av-sync-analyzer
       restart: unless-stopped
       ports:
         - "8095:8095"
       environment:
         - PORT=8095
         - MAX_UPLOAD_MB=250
       tmpfs:
         - /tmp:size=512m
   ```

3. Open `http://<unraid-ip>:8095` (health check at `/health`).

### Sample Caddy Reverse Proxy Block

```caddyfile
avsync.your-domain.example {
    reverse_proxy 192.168.0.250:8095
}
```

## Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8095 --reload
```

### Generate Synthetic Verification Clips

```bash
python3 scripts/generate_test_clips.py --offset-ms 150 --output /tmp/test_late_150ms.mp4
python3 scripts/generate_test_clips.py --offset-ms -80 --output /tmp/test_early_80ms.mp4
```
