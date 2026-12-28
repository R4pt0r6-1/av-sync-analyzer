(() => {
  const dropZone = document.getElementById("dropZone");
  const fileInput = document.getElementById("fileInput");
  const dropTitle = document.getElementById("dropTitle");
  const dropHint = document.getElementById("dropHint");
  const analyzeBtn = document.getElementById("analyzeBtn");
  const spinner = document.getElementById("spinner");
  const statusText = document.getElementById("statusText");
  const resultsSection = document.getElementById("resultsSection");

  const audioThresh = document.getElementById("audioThresh");
  const visualThresh = document.getElementById("visualThresh");
  const windowMs = document.getElementById("windowMs");
  const roiFraction = document.getElementById("roiFraction");

  const audioThreshVal = document.getElementById("audioThreshVal");
  const visualThreshVal = document.getElementById("visualThreshVal");
  const windowMsVal = document.getElementById("windowMsVal");
  const roiVal = document.getElementById("roiVal");

  const verdictBanner = document.getElementById("verdictBanner");
  const verdictBadge = document.getElementById("verdictBadge");
  const verdictOffset = document.getElementById("verdictOffset");
  const verdictSub = document.getElementById("verdictSub");
  const statsGrid = document.getElementById("statsGrid");
  const hitsBody = document.getElementById("hitsBody");
  const guidanceList = document.getElementById("guidanceList");

  const canvas = document.getElementById("syncCanvas");
  const ctx = canvas.getContext("2d");
  const chartTooltip = document.getElementById("chartTooltip");

  const zoomInBtn = document.getElementById("zoomInBtn");
  const zoomOutBtn = document.getElementById("zoomOutBtn");
  const zoomResetBtn = document.getElementById("zoomResetBtn");

  const modeVisualBtn = document.getElementById("modeVisualBtn");
  const modeAudioBtn = document.getElementById("modeAudioBtn");
  const clearManualBtn = document.getElementById("clearManualBtn");
  const manVisualVal = document.getElementById("manVisualVal");
  const manAudioVal = document.getElementById("manAudioVal");
  const manOffsetVal = document.getElementById("manOffsetVal");
  const nudgeRow = document.getElementById("nudgeRow");
  const nudgeTargetLabel = document.getElementById("nudgeTargetLabel");

  const videoPreview = document.getElementById("videoPreview");
  const videoTimeLabel = document.getElementById("videoTimeLabel");
  const stepBack5 = document.getElementById("stepBack5");
  const stepBack1 = document.getElementById("stepBack1");
  const stepFwd1 = document.getElementById("stepFwd1");
  const stepFwd5 = document.getElementById("stepFwd5");
  const setVisualFromVideo = document.getElementById("setVisualFromVideo");

  const themeToggle = document.getElementById("themeToggle");
  const themeIcon = document.getElementById("themeIcon");

  let selectedFile = null;
  let videoUrl = null;
  let lastResult = null;
  let viewStartMs = 0;
  let viewEndMs = 1000;
  let selectedHitIdx = null;

  let manualMode = null;
  let manualVisualMs = null;
  let manualAudioMs = null;
  let lastNudgeTarget = "visual";

  themeToggle.addEventListener("click", () => {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
    html.setAttribute("data-theme", next);
    themeIcon.textContent = next === "dark" ? "☀️" : "🌙";
    drawChart();
  });

  audioThresh.addEventListener("input", () => (audioThreshVal.textContent = Number(audioThresh.value).toFixed(2)));
  visualThresh.addEventListener("input", () => (visualThreshVal.textContent = Number(visualThresh.value).toFixed(2)));
  windowMs.addEventListener("input", () => (windowMsVal.textContent = windowMs.value));
  roiFraction.addEventListener("input", () => (roiVal.textContent = roiFraction.value));

  function handleFile(file) {
    if (!file) return;
    selectedFile = file;
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    dropTitle.textContent = file.name;
    dropHint.textContent = `${sizeMb} MB • Ready to analyze`;
    analyzeBtn.disabled = false;
    statusText.textContent = "";
    statusText.classList.remove("error");

    if (videoUrl) URL.revokeObjectURL(videoUrl);
    videoUrl = URL.createObjectURL(file);
    videoPreview.src = videoUrl;
  }

  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => handleFile(fileInput.files[0]));
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("drag-over");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drag-over"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("drag-over");
    if (e.dataTransfer.files.length) handleFile(e.dataTransfer.files[0]);
  });

  function fmtOffset(ms) {
    if (ms === null || ms === undefined) return "--";
    const sign = ms > 0 ? "+" : "";
    return `${sign}${ms.toFixed(1)} ms`;
  }

  function fmtStatus(status) {
    if (status === "in_sync") return "In Sync";
    if (status === "audio_late") return "Audio Late";
    if (status === "audio_early") return "Audio Early";
    return status;
  }

  analyzeBtn.addEventListener("click", async () => {
    if (!selectedFile) return;
    analyzeBtn.disabled = true;
    spinner.hidden = false;
    statusText.textContent = "Uploading and analyzing frames + audio…";
    statusText.classList.remove("error");

    const form = new FormData();
    form.append("file", selectedFile);
    form.append("audio_threshold", audioThresh.value);
    form.append("visual_threshold", visualThresh.value);
    form.append("max_window_ms", windowMs.value);
    form.append("roi_fraction", (Number(roiFraction.value) / 100).toFixed(2));

    try {
      const resp = await fetch("/api/analyze", { method: "POST", body: form });
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.detail || `Server error (${resp.status})`);
      }
      lastResult = data;
      selectedHitIdx = null;
      manualVisualMs = null;
      manualAudioMs = null;
      updateManualReadout();
      renderResults(data);
      statusText.textContent = `Done — analyzed ${(data.media.duration_ms / 1000).toFixed(2)}s at ${data.media.decode_fps.toFixed(2)} fps.`;
    } catch (err) {
      statusText.textContent = err.message || "Analysis failed.";
      statusText.classList.add("error");
    } finally {
      analyzeBtn.disabled = false;
      spinner.hidden = true;
    }
  });

  function renderResults(data) {
    resultsSection.hidden = false;
    const { summary, media, hits } = data;

    verdictBanner.className = `card verdict-card ${summary.verdict}`;
    verdictBadge.textContent = summary.verdict_label;

    if (summary.avg_offset_ms !== null) {
      verdictOffset.textContent = fmtOffset(summary.avg_offset_ms);
      const dir =
        summary.verdict === "audio_late"
          ? "Audio arrives after video"
          : summary.verdict === "audio_early"
          ? "Audio arrives before video"
          : "Within ±25 ms tolerance";
      verdictSub.textContent = `${dir} across ${summary.hit_count} matched hit${summary.hit_count === 1 ? "" : "s"}`;
    } else {
      verdictOffset.textContent = "No pairs";
      verdictSub.textContent = `Detected ${summary.visual_onset_count} visual flash(es) and ${summary.audio_onset_count} audio peak(s)`;
    }

    const stats = [
      { label: "Median Offset", value: fmtOffset(summary.median_offset_ms) },
      { label: "Min / Max", value: summary.min_offset_ms !== null ? `${fmtOffset(summary.min_offset_ms)} / ${fmtOffset(summary.max_offset_ms)}` : "--" },
      { label: "Jitter (Spread)", value: summary.jitter_ms !== null ? `${summary.jitter_ms.toFixed(1)} ms` : "--" },
      { label: "Matched Hits", value: `${summary.hit_count} (V:${summary.visual_onset_count} / A:${summary.audio_onset_count})` },
      { label: "Video FPS", value: `${media.fps.toFixed(2)} fps (${media.frame_duration_ms} ms/f)` },
      { label: "Streams", value: `${media.video_codec.toUpperCase()} / ${media.audio_codec.toUpperCase()}` },
    ];
    statsGrid.innerHTML = stats
      .map(
        (s) => `<div class="stat-box"><div class="stat-label">${s.label}</div><div class="stat-value">${s.value}</div></div>`
      )
      .join("");

    if (!hits.length) {
      hitsBody.innerHTML = `<tr><td colspan="5" class="hint">No matched hits. Try lowering thresholds or setting manual markers.</td></tr>`;
    } else {
      hitsBody.innerHTML = hits
        .map(
          (h, idx) => `
          <tr data-idx="${idx}">
            <td>#${h.index}</td>
            <td>${(h.visual_ms / 1000).toFixed(3)} s</td>
            <td>${(h.audio_ms / 1000).toFixed(3)} s</td>
            <td><strong>${fmtOffset(h.offset_ms)}</strong></td>
            <td><span class="pill ${h.status}">${fmtStatus(h.status)}</span></td>
          </tr>`
        )
        .join("");

      hitsBody.querySelectorAll("tr[data-idx]").forEach((row) => {
        row.addEventListener("click", () => {
          const idx = Number(row.dataset.idx);
          focusHit(idx);
        });
      });
    }

    guidanceList.innerHTML = (summary.guidance || []).map((g) => `<li>${g}</li>`).join("");

    viewStartMs = 0;
    viewEndMs = Math.max(100, media.duration_ms);
    resizeAndDraw();
  }

  function focusHit(idx) {
    if (!lastResult || !lastResult.hits[idx]) return;
    selectedHitIdx = idx;
    hitsBody.querySelectorAll("tr").forEach((r) => r.classList.remove("selected"));
    const activeRow = hitsBody.querySelector(`tr[data-idx="${idx}"]`);
    if (activeRow) activeRow.classList.add("selected");

    const hit = lastResult.hits[idx];
    const center = (hit.visual_ms + hit.audio_ms) / 2;
    const span = Math.max(600, Math.abs(hit.offset_ms) * 3 + 300);
    const dur = lastResult.media.duration_ms;
    viewStartMs = Math.max(0, center - span / 2);
    viewEndMs = Math.min(dur, viewStartMs + span);
    drawChart();

    if (videoPreview.readyState >= 1) {
      videoPreview.currentTime = hit.visual_ms / 1000;
    }
  }

  zoomInBtn.addEventListener("click", () => {
    if (!lastResult) return;
    const mid = (viewStartMs + viewEndMs) / 2;
    const half = Math.max(100, (viewEndMs - viewStartMs) * 0.3);
    viewStartMs = Math.max(0, mid - half);
    viewEndMs = Math.min(lastResult.media.duration_ms, mid + half);
    drawChart();
  });

  zoomOutBtn.addEventListener("click", () => {
    if (!lastResult) return;
    const mid = (viewStartMs + viewEndMs) / 2;
    const half = Math.min(lastResult.media.duration_ms / 2, (viewEndMs - viewStartMs) * 0.85);
    viewStartMs = Math.max(0, mid - half);
    viewEndMs = Math.min(lastResult.media.duration_ms, mid + half);
    drawChart();
  });

  zoomResetBtn.addEventListener("click", () => {
    if (!lastResult) return;
    viewStartMs = 0;
    viewEndMs = lastResult.media.duration_ms;
    drawChart();
  });

  function setManualMode(mode) {
    manualMode = manualMode === mode ? null : mode;
    modeVisualBtn.classList.toggle("active", manualMode === "visual");
    modeAudioBtn.classList.toggle("active", manualMode === "audio");
    if (manualMode) {
      lastNudgeTarget = manualMode;
      nudgeTargetLabel.textContent = manualMode === "visual" ? "Visual" : "Audio";
    }
  }

  modeVisualBtn.addEventListener("click", () => setManualMode("visual"));
  modeAudioBtn.addEventListener("click", () => setManualMode("audio"));
  clearManualBtn.addEventListener("click", () => {
    manualVisualMs = null;
    manualAudioMs = null;
    setManualMode(null);
    updateManualReadout();
    drawChart();
  });

  document.querySelectorAll(".nudge-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const delta = Number(btn.dataset.delta);
      if (lastNudgeTarget === "visual" && manualVisualMs !== null) {
        manualVisualMs = Math.max(0, manualVisualMs + delta);
      } else if (lastNudgeTarget === "audio" && manualAudioMs !== null) {
        manualAudioMs = Math.max(0, manualAudioMs + delta);
      }
      updateManualReadout();
      drawChart();
    });
  });

  function updateManualReadout() {
    manVisualVal.textContent = manualVisualMs !== null ? `${manualVisualMs.toFixed(1)} ms` : "--";
    manAudioVal.textContent = manualAudioMs !== null ? `${manualAudioMs.toFixed(1)} ms` : "--";
    if (manualVisualMs !== null && manualAudioMs !== null) {
      const diff = manualAudioMs - manualVisualMs;
      const dir = Math.abs(diff) <= 25 ? "In Sync" : diff > 0 ? "Audio Late" : "Audio Early";
      manOffsetVal.textContent = `${fmtOffset(diff)} (${dir})`;
    } else {
      manOffsetVal.textContent = "--";
    }
    nudgeRow.hidden = manualVisualMs === null && manualAudioMs === null;
  }

  videoPreview.addEventListener("timeupdate", () => {
    videoTimeLabel.textContent = `${(videoPreview.currentTime * 1000).toFixed(1)} ms`;
    drawChart();
  });

  function stepFrames(deltaFrames) {
    const fps = lastResult ? lastResult.media.decode_fps : 60;
    const stepSec = deltaFrames / fps;
    videoPreview.pause();
    videoPreview.currentTime = Math.max(0, Math.min(videoPreview.duration || 9999, videoPreview.currentTime + stepSec));
  }

  stepBack5.addEventListener("click", () => stepFrames(-5));
  stepBack1.addEventListener("click", () => stepFrames(-1));
  stepFwd1.addEventListener("click", () => stepFrames(1));
  stepFwd5.addEventListener("click", () => stepFrames(5));
  setVisualFromVideo.addEventListener("click", () => {
    manualVisualMs = Math.round(videoPreview.currentTime * 10000) / 10;
    lastNudgeTarget = "visual";
    nudgeTargetLabel.textContent = "Visual";
    updateManualReadout();
    drawChart();
  });

  function xToMs(clientX) {
    const rect = canvas.getBoundingClientRect();
    const padL = 44;
    const padR = 14;
    const w = rect.width - padL - padR;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left - padL) / w));
    return viewStartMs + ratio * (viewEndMs - viewStartMs);
  }

  canvas.addEventListener("mousemove", (e) => {
    if (!lastResult) return;
    const t = xToMs(e.clientX);
    chartTooltip.hidden = false;
    chartTooltip.textContent = `t = ${t.toFixed(1)} ms (${(t / 1000).toFixed(3)} s)`;
  });

  canvas.addEventListener("mouseleave", () => {
    chartTooltip.hidden = true;
  });

  canvas.addEventListener("click", (e) => {
    if (!lastResult) return;
    const t = Math.round(xToMs(e.clientX) * 10) / 10;
    if (manualMode === "visual") {
      manualVisualMs = t;
      lastNudgeTarget = "visual";
      nudgeTargetLabel.textContent = "Visual";
      updateManualReadout();
      drawChart();
    } else if (manualMode === "audio") {
      manualAudioMs = t;
      lastNudgeTarget = "audio";
      nudgeTargetLabel.textContent = "Audio";
      updateManualReadout();
      drawChart();
    } else if (videoPreview.readyState >= 1) {
      videoPreview.currentTime = t / 1000;
    }
  });

  function resizeAndDraw() {
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawChart();
  }

  window.addEventListener("resize", resizeAndDraw);

  function drawChart() {
    if (!lastResult) return;
    const rect = canvas.getBoundingClientRect();
    const W = rect.width;
    const H = rect.height;
    if (!W || !H) return;

    const styles = getComputedStyle(document.documentElement);
    const borderCol = styles.getPropertyValue("--border").trim();
    const mutedCol = styles.getPropertyValue("--muted").trim();
    const amberCol = styles.getPropertyValue("--amber").trim();
    const cyanCol = styles.getPropertyValue("--cyan").trim();

    ctx.clearRect(0, 0, W, H);

    const padL = 44;
    const padR = 14;
    const padT = 18;
    const padB = 26;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const midY = padT + plotH / 2;

    const msToX = (t) => padL + ((t - viewStartMs) / Math.max(1, viewEndMs - viewStartMs)) * plotW;

    ctx.strokeStyle = borderCol;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padL, midY);
    ctx.lineTo(W - padR, midY);
    ctx.stroke();

    ctx.fillStyle = mutedCol;
    ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.fillText("VIS", 8, padT + 14);
    ctx.fillText("AUD", 8, midY + 14);

    const ticks = 5;
    for (let i = 0; i <= ticks; i++) {
      const t = viewStartMs + (i / ticks) * (viewEndMs - viewStartMs);
      const x = msToX(t);
      ctx.strokeStyle = borderCol;
      ctx.globalAlpha = 0.45;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, H - padB);
      ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.fillStyle = mutedCol;
      ctx.fillText(`${(t / 1000).toFixed(2)}s`, Math.min(W - 46, Math.max(padL, x - 16)), H - 8);
    }

    for (const h of lastResult.hits) {
      if (Math.max(h.visual_ms, h.audio_ms) < viewStartMs || Math.min(h.visual_ms, h.audio_ms) > viewEndMs) continue;
      const x1 = msToX(h.visual_ms);
      const x2 = msToX(h.audio_ms);
      ctx.fillStyle = h.offset_ms > 25 ? "rgba(239, 68, 68, 0.14)" : h.offset_ms < -25 ? "rgba(168, 85, 247, 0.14)" : "rgba(34, 197, 94, 0.14)";
      ctx.fillRect(Math.min(x1, x2), padT, Math.max(2, Math.abs(x2 - x1)), plotH);
    }

    const vPts = lastResult.curves.visual;
    ctx.strokeStyle = amberCol;
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    let started = false;
    for (const p of vPts) {
      if (p.t < viewStartMs - 50 || p.t > viewEndMs + 50) continue;
      const x = msToX(p.t);
      const y = midY - 6 - p.v * (plotH / 2 - 12);
      if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); }
    }
    ctx.stroke();

    const aPts = lastResult.curves.audio;
    ctx.strokeStyle = cyanCol;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    started = false;
    for (const p of aPts) {
      if (p.t < viewStartMs - 50 || p.t > viewEndMs + 50) continue;
      const x = msToX(p.t);
      const y = H - padB - 4 - p.v * (plotH / 2 - 12);
      if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); }
    }
    ctx.stroke();

    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = amberCol;
    ctx.lineWidth = 1.2;
    for (const vt of lastResult.visual_onsets_ms) {
      if (vt < viewStartMs || vt > viewEndMs) continue;
      const x = msToX(vt);
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, H - padB);
      ctx.stroke();
    }

    ctx.strokeStyle = cyanCol;
    for (const at of lastResult.audio_onsets_ms) {
      if (at < viewStartMs || at > viewEndMs) continue;
      const x = msToX(at);
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, H - padB);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    if (manualVisualMs !== null && manualVisualMs >= viewStartMs && manualVisualMs <= viewEndMs) {
      const x = msToX(manualVisualMs);
      ctx.strokeStyle = amberCol;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, H - padB);
      ctx.stroke();
    }

    if (manualAudioMs !== null && manualAudioMs >= viewStartMs && manualAudioMs <= viewEndMs) {
      const x = msToX(manualAudioMs);
      ctx.strokeStyle = cyanCol;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, H - padB);
      ctx.stroke();
    }

    const playMs = (videoPreview.currentTime || 0) * 1000;
    if (playMs > 0 && playMs >= viewStartMs && playMs <= viewEndMs) {
      const x = msToX(playMs);
      ctx.strokeStyle = "#ffffff";
      ctx.globalAlpha = 0.65;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, H - padB);
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
  }
})();
