const $ = (id) => document.getElementById(id);

let currentStatus = null;
let isSeeking = false;
let isAdjustingVol = false;
let ws = null;
let toastTimer = null;

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

function fmtTime(sec) {
  sec = Math.max(0, Math.floor(Number(sec) || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

function renderStatus(st) {
  currentStatus = st;
  $("lanInfo").textContent = `局域网入口: ${st.base_url || window.location.origin}`;

  const dot = $("connDot");
  dot.className = "dot " + (st.connected ? "ok" : st.device ? "warn" : "err");
  if (st.connected && st.device) {
    $("connText").textContent = `已连接 · ${st.device.name}`;
  } else if (st.device) {
    $("connText").textContent = `离线 · ${st.device.name}`;
  } else {
    $("connText").textContent = "未发现电视";
  }

  const state = st.transport_state || "IDLE";
  $("stateBadge").textContent = state;
  $("nowTitle").textContent = (st.media && st.media.title) || "等待投屏...";
  $("nowSub").textContent = st.error
    ? `⚠ ${st.error}`
    : (st.media && st.media.url) || "粘贴直链或点击下方「测试投屏」验证雷鸟电视播放";

  const dur = Number(st.duration) || 0;
  const pos = Number(st.position) || 0;
  if (!isSeeking) {
    $("seekBar").max = dur > 0 ? Math.floor(dur) : 100;
    $("seekBar").value = dur > 0 ? Math.min(Math.floor(pos), Math.floor(dur)) : 0;
    $("posText").textContent = fmtTime(pos);
  }
  $("durText").textContent = fmtTime(dur);

  if (!isAdjustingVol) {
    const vol = Number(st.volume) || 0;
    $("volBar").value = vol;
    $("volText").textContent = `${vol}%`;
  }
  $("btnMute").textContent = st.muted ? "🔇" : "🔊";
}

function renderDevices(data) {
  const sel = $("deviceSelect");
  const devices = data.devices || [];
  const selectedLoc = data.selected ? data.selected.location : "";

  if (!devices.length) {
    sel.innerHTML = `<option value="">未发现 DLNA 电视（请确认电视已开机并连同一 Wi-Fi）</option>`;
    return;
  }

  sel.innerHTML = devices
    .map((d) => {
      const star = d.preferred ? "★ " : "";
      const label = `${star}${d.name}${d.model_name ? " (" + d.model_name + ")" : ""} - ${d.ip}`;
      const isSel = d.location === selectedLoc ? "selected" : "";
      return `<option value="${d.location}" ${isSel}>${label}</option>`;
    })
    .join("");
}

async function loadDevices() {
  try {
    const data = await api("/api/devices");
    renderDevices(data);
  } catch (e) {
    showToast(e.message);
  }
}

async function scanDevices() {
  $("btnScan").disabled = true;
  $("btnScan").textContent = "扫描中...";
  try {
    const data = await api("/api/devices/scan", { method: "POST" });
    renderDevices(data);
    showToast(`发现 ${data.devices.length} 台 DLNA 设备`);
  } catch (e) {
    showToast("扫描失败: " + e.message);
  } finally {
    $("btnScan").disabled = false;
    $("btnScan").textContent = "扫描";
  }
}

async function loadHistory() {
  try {
    const { items } = await api("/api/history");
    const box = $("historyList");
    if (!items || !items.length) {
      box.innerHTML = `<div class="empty">暂无播放记录</div>`;
      return;
    }
    box.innerHTML = items
      .map(
        (it) => `
      <div class="history-item">
        <div class="history-meta">
          <div class="history-title">${escapeHtml(it.title || it.url)}</div>
          <div class="history-sub">
            上次看到 ${fmtTime(it.position)}${it.duration ? " / " + fmtTime(it.duration) : ""} · ${escapeHtml(it.source_type || "direct")}
          </div>
        </div>
        <div class="row">
          <button class="btn-sm btn-primary" data-resume="${it.id}">续播</button>
          <button class="btn-sm btn-danger" data-del="${it.id}">删</button>
        </div>
      </div>`
      )
      .join("");

    box.querySelectorAll("[data-resume]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const item = items.find((x) => x.id === btn.dataset.resume);
        if (!item) return;
        try {
          const st = await api("/api/cast/url", {
            method: "POST",
            body: JSON.stringify({
              url: item.url,
              title: item.title,
              subtitle_url: item.subtitle_url || null,
              source_type: item.source_type || "direct",
              start_position: item.position || 0,
            }),
          });
          renderStatus(st);
          showToast(`正在续播：${item.title}`);
        } catch (e) {
          showToast(e.message);
        }
      });
    });

    box.querySelectorAll("[data-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/history/${btn.dataset.del}`, { method: "DELETE" });
        loadHistory();
      });
    });
  } catch (e) {
    console.error(e);
  }
}

function escapeHtml(s) {
  return String(s || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === "status" && msg.data) {
        renderStatus(msg.data);
      }
    } catch {}
  };
  ws.onclose = () => setTimeout(connectWS, 2000);
  ws.onerror = () => ws.close();
}
