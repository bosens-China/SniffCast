// Event bindings
$("btnScan").addEventListener("click", scanDevices);

$("deviceSelect").addEventListener("change", async (e) => {
  const target = e.target.value;
  if (!target) return;
  try {
    const res = await api("/api/devices/select", {
      method: "POST",
      body: JSON.stringify({ target }),
    });
    renderStatus(res.status);
    showToast(`已切换到 ${res.selected.name}`);
  } catch (err) {
    showToast(err.message);
  }
});

$("btnManualConnect").addEventListener("click", async () => {
  const target = $("manualLocation").value.trim();
  if (!target) return;
  try {
    const res = await api("/api/devices/select", {
      method: "POST",
      body: JSON.stringify({ target }),
    });
    renderStatus(res.status);
    await loadDevices();
    showToast(`直连成功：${res.selected.name}`);
  } catch (err) {
    showToast(err.message);
  }
});

$("btnPlay").addEventListener("click", async () => {
  try { renderStatus(await api("/api/control/play", { method: "POST" })); }
  catch (e) { showToast(e.message); }
});

$("btnPause").addEventListener("click", async () => {
  try { renderStatus(await api("/api/control/pause", { method: "POST" })); }
  catch (e) { showToast(e.message); }
});

$("btnStop").addEventListener("click", async () => {
  try { renderStatus(await api("/api/control/stop", { method: "POST" })); }
  catch (e) { showToast(e.message); }
});

document.querySelectorAll("[data-delta]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const delta = Number(btn.dataset.delta);
    try {
      renderStatus(
        await api("/api/control/seek_relative", {
          method: "POST",
          body: JSON.stringify({ delta }),
        })
      );
    } catch (e) {
      showToast(e.message);
    }
  });
});

$("seekBar").addEventListener("input", () => {
  isSeeking = true;
  $("posText").textContent = fmtTime($("seekBar").value);
});
$("seekBar").addEventListener("change", async () => {
  const sec = Number($("seekBar").value);
  isSeeking = false;
  try {
    renderStatus(
      await api("/api/control/seek", {
        method: "POST",
        body: JSON.stringify({ seconds: sec }),
      })
    );
  } catch (e) {
    showToast(e.message);
  }
});

$("volBar").addEventListener("input", () => {
  isAdjustingVol = true;
  $("volText").textContent = `${$("volBar").value}%`;
});
$("volBar").addEventListener("change", async () => {
  const volume = Number($("volBar").value);
  isAdjustingVol = false;
  try {
    renderStatus(
      await api("/api/control/volume", {
        method: "POST",
        body: JSON.stringify({ volume }),
      })
    );
  } catch (e) {
    showToast(e.message);
  }
});

$("btnMute").addEventListener("click", async () => {
  const nextMute = !(currentStatus && currentStatus.muted);
  try {
    renderStatus(
      await api("/api/control/mute", {
        method: "POST",
        body: JSON.stringify({ muted: nextMute }),
      })
    );
  } catch (e) {
    showToast(e.message);
  }
});

$("btnCastUrl").addEventListener("click", async () => {
  const url = $("castUrl").value.trim();
  const title = $("castTitle").value.trim();
  if (!url) {
    showToast("请先输入视频链接");
    return;
  }
  $("btnCastUrl").disabled = true;
  try {
    const st = await api("/api/cast/url", {
      method: "POST",
      body: JSON.stringify({ url, title }),
    });
    renderStatus(st);
    loadHistory();
    showToast("已推送至电视播放");
  } catch (e) {
    showToast(e.message);
  } finally {
    $("btnCastUrl").disabled = false;
  }
});

document.querySelectorAll("[data-test]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const mode = btn.dataset.test;
    btn.disabled = true;
    showToast("正在准备测试视频并推向电视...");
    try {
      const st = await api("/api/cast/test", {
        method: "POST",
        body: JSON.stringify({ mode }),
      });
      renderStatus(st);
      loadHistory();
      showToast("测试视频已发出，请观察雷鸟电视画面与字幕");
    } catch (e) {
      showToast(e.message);
    } finally {
      btn.disabled = false;
    }
  });
});

$("btnRefreshHistory").addEventListener("click", loadHistory);

// Capabilities Modal
$("btnCaps").addEventListener("click", async () => {
  $("capsModal").classList.add("open");
  $("capsBody").innerHTML = `<div class="empty">正在向电视查询 GetProtocolInfo...</div>`;
  try {
    const data = await api("/api/devices/capabilities?refresh=true");
    const labels = {
      mp4: "MP4 容器",
      mkv: "MKV (Matroska)",
      hls_m3u8: "HLS (.m3u8)",
      mpeg_ts: "MPEG-TS",
      webm: "WebM",
      flv: "FLV",
      hevc_h265: "H.265 / HEVC",
      vp9: "VP9",
      av1: "AV1",
      subtitle_srt: "SRT 字幕声明",
      subtitle_ass: "ASS/SSA 字幕声明",
      subtitle_vtt: "WebVTT 字幕声明",
    };
    const pills = Object.entries(labels)
      .map(([k, text]) => {
        const ok = data.summary && data.summary[k];
        return `<div class="cap-pill"><span>${text}</span><span style="color:${ok ? "var(--ok)" : "var(--muted)"}">${ok ? "✓ 支持" : "— 未声明"}</span></div>`;
      })
      .join("");
    $("capsBody").innerHTML = `
      <div style="font-size:13px;color:var(--muted);">设备：${escapeHtml(data.device?.name || "")}（共 ${data.sink_count} 条 Sink 协议）</div>
      <div class="cap-grid">${pills}</div>
      <div style="font-size:12px;color:var(--muted);margin-bottom:6px;">原始 Sink 列表（部分电视未声明但实际硬解支持，以实测为准）：</div>
      <pre class="raw-box">${escapeHtml((data.sink || []).join("\n"))}</pre>
    `;
  } catch (e) {
    $("capsBody").innerHTML = `<div class="empty">${escapeHtml(e.message)}</div>`;
  }
});
$("btnCloseCaps").addEventListener("click", () => $("capsModal").classList.remove("open"));

// Settings Modal
$("btnSettings").addEventListener("click", async () => {
  $("settingsModal").classList.add("open");
  try {
    const data = await api("/api/config");
    const sel = $("cfgLanSelect");
    const curIp = data.config.lan_ip || "";
    const opts = [
      `<option value="">自动探测（当前：${data.resolved_lan_ip}）</option>`,
      ...(data.network_candidates || []).map(
        (c) =>
          `<option value="${c.ip}" ${curIp === c.ip ? "selected" : ""}>${c.ip} (${c.interface}${c.virtual ? " · 虚拟网卡" : ""})</option>`
      ),
    ];
    sel.innerHTML = opts.join("");
    $("cfgCache").value = data.config.torrserver_cache_mb || 1024;
  } catch (e) {
    showToast(e.message);
  }
});
$("btnCloseSettings").addEventListener("click", () => $("settingsModal").classList.remove("open"));
$("btnSaveSettings").addEventListener("click", async () => {
  try {
    await api("/api/config", {
      method: "POST",
      body: JSON.stringify({
        lan_ip: $("cfgLanSelect").value,
        torrserver_cache_mb: Number($("cfgCache").value) || 1024,
      }),
    });
    $("settingsModal").classList.remove("open");
    showToast("设置已保存");
    renderStatus(await api("/api/status"));
  } catch (e) {
    showToast(e.message);
  }
});

// Init
(async () => {
  try { renderStatus(await api("/api/status")); } catch {}
  loadDevices();
  loadHistory();
  connectWS();
})();
