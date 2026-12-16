"""Frame DOM collection and safe muted play-trigger scripts for PlaywrightChromeProvider."""

from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import urljoin, urlparse

from backend.sniff.models import (
    SSRF_ERROR_MESSAGE,
    SsrfBlockedError,
    default_video_summary,
    is_private_or_local_ip,
    validate_public_http_url_async,
)
from backend.sniff.providers.helpers import (
    dedupe_magnets,
    extract_magnets_from_text,
    parse_magnet_uri,
    should_capture_media_request,
)

FRAME_COLLECT_JS = """() => {
  const queryDeep = (root, selector, maxDepth = 4) => {
    const out = [];
    const visit = (node, depth) => {
      try {
        out.push(...Array.from(node.querySelectorAll(selector)));
      } catch (_) {
        return;
      }
      if (depth >= maxDepth) return;
      try {
        for (const el of node.querySelectorAll('*')) {
          if (el.shadowRoot) visit(el.shadowRoot, depth + 1);
        }
      } catch (_) {}
    };
    visit(root, 0);
    return out;
  };

  let noReferrer = false;
  try {
    const metas = Array.from(document.querySelectorAll('meta[name="referrer" i]'));
    noReferrer = metas.some((m) => {
      const v = (m.getAttribute('content') || '').trim().toLowerCase();
      return v === 'never' || v === 'no-referrer' || v === 'none';
    });
  } catch (_) {}

  const videos = queryDeep(document, 'video');
  let hasBlobVideo = false;
  let durationSec = null;
  let resolution = null;
  let bestArea = 0;
  let posterUrl = null;
  let isDrmSuspected = false;
  const discovered = [];

  for (const v of videos) {
    const cur = v.currentSrc || '';
    const src = v.getAttribute('src') || v.src || '';
    if (cur.startsWith('blob:') || src.startsWith('blob:')) hasBlobVideo = true;
    if (cur && !cur.startsWith('blob:')) discovered.push({ url: cur, mimeType: '' });
    if (src && !src.startsWith('blob:')) discovered.push({ url: src, mimeType: '' });
    for (const s of Array.from(v.querySelectorAll('source'))) {
      const su = s.getAttribute('src') || s.src || '';
      if (su.startsWith('blob:')) hasBlobVideo = true;
      else if (su) discovered.push({ url: su, mimeType: s.type || '' });
    }
    if (v.mediaKeys) isDrmSuspected = true;
    if (Number.isFinite(v.duration) && v.duration > 0) {
      durationSec = Math.max(durationSec || 0, Math.floor(v.duration));
    }
    if (v.videoWidth > 0 && v.videoHeight > 0) {
      const area = v.videoWidth * v.videoHeight;
      if (area > bestArea) {
        bestArea = area;
        resolution = `${v.videoWidth}x${v.videoHeight}`;
      }
    }
    if (v.poster && !posterUrl) posterUrl = v.poster;
  }

  if (!posterUrl) {
    try {
      const coverSelectors = [
        'meta[property="og:image:secure_url" i]',
        'meta[property="og:image" i]',
        'meta[name="twitter:image" i]',
        'meta[name="twitter:image:src" i]',
        'meta[itemprop="thumbnailUrl" i]',
        'link[rel="image_src" i]',
      ];
      for (const sel of coverSelectors) {
        const el = document.querySelector(sel);
        const raw = (el && (el.getAttribute('content') || el.getAttribute('href')) || '').trim();
        if (raw && !raw.startsWith('data:') && !raw.startsWith('blob:')) {
          posterUrl = raw;
          break;
        }
      }
    } catch (_) {}
  }

  const perfUrls = [];
  try {
    for (const entry of performance.getEntriesByType('resource')) {
      if (entry && typeof entry.name === 'string' && entry.name.startsWith('http')) {
        perfUrls.push(entry.name);
      }
    }
  } catch (_) {}

  const magnetHrefs = [];
  try {
    for (const a of queryDeep(document, 'a[href^="magnet:" i], a[data-magnet^="magnet:" i]')) {
      const href = a.getAttribute('href') || a.getAttribute('data-magnet') || '';
      if (href) magnetHrefs.push(href);
    }
  } catch (_) {}

  let bodyText = '';
  try {
    bodyText = (document.body && document.body.innerText ? document.body.innerText : '').slice(0, 200000);
  } catch (_) {}

  let hasPasswordInput = false;
  try {
    hasPasswordInput = Boolean(document.querySelector('input[type="password"]'));
  } catch (_) {}

  return {
    frameUrl: location.href,
    title: document.title || '',
    noReferrer,
    videoCount: videos.length,
    hasBlobVideo,
    durationSec,
    resolution,
    posterUrl,
    isDrmSuspected,
    discovered,
    perfUrls,
    magnetHrefs,
    bodyText,
    hasPasswordInput,
  };
}"""

TRIGGER_PLAY_JS = """() => {
  let triggered = false;
  try {
    for (const v of Array.from(document.querySelectorAll('video')).slice(0, 3)) {
      try {
        v.muted = true;
        const p = v.play();
        if (p && typeof p.catch === 'function') p.catch(() => {});
        triggered = true;
      } catch (_) {}
    }
  } catch (_) {}

  const selectors = [
    '.vjs-big-play-button',
    '.dplayer-play-icon',
    '.xgplayer-start',
    '.art-state',
    '.plyr__control--overlaid',
    '.jw-display-icon-container',
    'button[aria-label*="play" i]',
  ];
  for (const sel of selectors) {
    try {
      const el = document.querySelector(sel);
      if (el && typeof el.click === 'function') {
        el.click();
        triggered = true;
        break;
      }
    } catch (_) {}
  }
  return triggered;
}"""

_AUTH_URL_MARKERS = ("/login", "/signin", "/sign-in", "/account/login", "/passport", "/oauth", "/auth")
_AUTH_TEXT_MARKERS = ("请登录", "登录后观看", "扫码登录", "sign in", "log in", "login required", "vip 专享")


async def collect_page_frames_context(page: Any, page_url: str) -> dict[str, Any]:
    """Traverse `page.frames` (including cross-origin iframes) and merge DOM/video/magnet findings."""
    summary = default_video_summary()
    best_area = 0
    magnets: list[dict[str, Any]] = []
    discovered_media: list[dict[str, Any]] = []
    seen_media_urls: set[str] = set()
    page_title = ""
    has_password_input = False
    auth_text_hit = False

    try:
        page_title = (await page.title()) or ""
    except Exception:
        page_title = ""

    frames = list(getattr(page, "frames", []) or [])
    for frame in frames:
        try:
            data = await frame.evaluate(FRAME_COLLECT_JS)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue

        frame_url = str(data.get("frameUrl") or page_url)
        no_referrer = bool(data.get("noReferrer"))
        vcount = int(data.get("videoCount") or 0)
        summary["videoCount"] += vcount
        if vcount > 0:
            summary["hasVideoTag"] = True
        if data.get("hasBlobVideo"):
            summary["hasBlobVideo"] = True
        if data.get("isDrmSuspected"):
            summary["isDrmSuspected"] = True
        if data.get("posterUrl") and not summary["posterUrl"]:
            summary["posterUrl"] = urljoin(frame_url, str(data["posterUrl"]))

        dur = data.get("durationSec")
        if isinstance(dur, (int, float)) and dur > 0:
            cur_dur = summary["durationSec"] or 0
            summary["durationSec"] = max(cur_dur, int(dur))

        res = data.get("resolution")
        if isinstance(res, str) and "x" in res:
            try:
                w, h = (int(part) for part in res.split("x", 1))
                if w * h > best_area:
                    best_area = w * h
                    summary["resolution"] = res
            except ValueError:
                pass

        if data.get("hasPasswordInput"):
            has_password_input = True

        body_text = str(data.get("bodyText") or "")
        low_text = body_text[:4000].lower()
        if any(marker in low_text for marker in _AUTH_TEXT_MARKERS):
            auth_text_hit = True

        for href in data.get("magnetHrefs") or []:
            parsed_mag = parse_magnet_uri(str(href), source="page")
            if parsed_mag is not None:
                magnets.append(parsed_mag)
        magnets.extend(extract_magnets_from_text(body_text))

        candidates: list[tuple[str, str]] = []
        for item in data.get("discovered") or []:
            if isinstance(item, dict) and item.get("url"):
                candidates.append((str(item["url"]), str(item.get("mimeType") or "")))
        for perf_url in data.get("perfUrls") or []:
            candidates.append((str(perf_url), ""))

        for raw_u, mime in candidates:
            resolved = urljoin(frame_url, raw_u.strip())
            if not resolved.startswith(("http://", "https://")) or resolved in seen_media_urls:
                continue
            ok, fmt, _size, _reason = should_capture_media_request(
                resolved,
                content_type=mime,
                page_url=page_url,
            )
            if ok and fmt:
                seen_media_urls.add(resolved)
                discovered_media.append(
                    {"url": resolved, "format": fmt, "mimeType": mime or None, "noReferrer": no_referrer}
                )

    current_url = str(getattr(page, "url", page_url) or page_url).lower()
    url_path = urlparse(current_url).path.lower()
    auth_suspected = (
        has_password_input
        or any(marker in url_path for marker in _AUTH_URL_MARKERS)
        or (auth_text_hit and not summary["hasVideoTag"])
    )

    return {
        "page_title": page_title,
        "video_summary": summary,
        "magnets": dedupe_magnets(magnets),
        "discovered_media": discovered_media,
        "auth_suspected": auth_suspected,
    }


async def trigger_muted_playback(page: Any) -> bool:
    """Attempt muted `<video>.play()` or common play button click across frames."""
    triggered = False
    for frame in list(getattr(page, "frames", []) or []):
        try:
            if await frame.evaluate(TRIGGER_PLAY_JS):
                triggered = True
        except Exception:
            continue
    return triggered


PRIVATE_LITERAL_URL_RE = re.compile(
    r"^https?://("
    r"localhost|[^/]*\.localhost|[^/]*\.local|"
    r"127\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"192\.168\.\d{1,3}\.\d{1,3}|"
    r"172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|"
    r"169\.254\.\d{1,3}\.\d{1,3}|"
    r"198\.1[89]\.\d{1,3}\.\d{1,3}|"
    r"0\.0\.0\.0|"
    r"\[::1\]|\[::\]|\[fe[89ab][0-9a-f]:|\[f[cd][0-9a-f]{2}:"
    r")(?::\d+)?(?:/|\?|$)",
    re.IGNORECASE,
)


class PageSsrfGuard:
    """Per-page SSRF guard: aborts private literals, checks unique request hosts, and checks response IPs."""

    def __init__(self, page: Any, pending_tasks: set[asyncio.Task[Any]]) -> None:
        self._page = page
        self._pending = pending_tasks
        self._validated_hosts: set[str] = set()
        self.error: SsrfBlockedError | None = None

    @staticmethod
    async def _abort_all(route: Any) -> None:
        await route.abort("blockedbyclient")

    async def install(self) -> None:
        await self._page.route(PRIVATE_LITERAL_URL_RE, self._abort_all)
        self._page.on("request", lambda req: self._schedule_host_check(str(getattr(req, "url", "") or "")))
        self._page.on("framenavigated", lambda frame: self._schedule_host_check(str(getattr(frame, "url", "") or "")))

    def _schedule_host_check(self, raw_url: str) -> None:
        if not raw_url.startswith(("http://", "https://")) or self.error is not None:
            return
        host = (urlparse(raw_url).hostname or "").strip().lower()
        if not host or host in self._validated_hosts:
            return
        self._validated_hosts.add(host)
        t = asyncio.create_task(self._validate_and_block(raw_url, host))
        self._pending.add(t)
        t.add_done_callback(self._pending.discard)

    async def _validate_and_block(self, raw_url: str, host: str) -> None:
        try:
            await validate_public_http_url_async(raw_url, allow_local_urls=False)
        except SsrfBlockedError as exc:
            await self.trip(exc, blocked_host=host)

    async def check_response_server_addr(self, response: Any) -> bool:
        """Return True if response peer IP is private/local/loopback and trip the SSRF guard."""
        try:
            addr = await response.server_addr()
        except Exception:
            return False
        ip = str(addr.get("ipAddress") or "") if isinstance(addr, dict) else ""
        if ip and is_private_or_local_ip(ip, allow_fake_ip_tun=True):
            host = (urlparse(str(getattr(response, "url", "") or "")).hostname or "").strip().lower()
            await self.trip(SsrfBlockedError(SSRF_ERROR_MESSAGE), blocked_host=host or None)
            return True
        return False

    async def trip(self, exc: SsrfBlockedError, *, blocked_host: str | None = None) -> None:
        if self.error is None:
            self.error = exc
        if blocked_host:
            for pattern in (f"**://{blocked_host}/**", f"**://{blocked_host}:*/**"):
                try:
                    await self._page.route(pattern, self._abort_all)
                except Exception:
                    pass
        try:
            await self._page.goto("about:blank", timeout=2000)
        except Exception:
            pass
