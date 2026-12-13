import {
  dedupeMagnets,
  extractMagnetsFromText,
  isDefaultMagnetName,
  parseMagnetUri,
  type MagnetCandidate,
} from "@sniffcast/shared";

const INJECTED_ATTR = "data-sniffcast-enhanced";
const BTN_ATTR = "data-sniffcast-magnet-btn";
const MAGNET_DATA_ATTRS = [
  "data-magnet",
  "data-clipboard-text",
  "data-url",
  "data-href",
] as const;

const GENERIC_MAGNET_LABEL_RE =
  /^(magnet(\s+link)?|download|copy(\s+magnet)?|get\s+this\s+torrent|磁力(链接|下载)?|复制(磁力|链接)?|下载|点击复制|复制)$/i;

export function extractElementMagnetLabel(el: Element): string | null {
  const candidates = [
    el.getAttribute("title"),
    el.getAttribute("aria-label"),
    el.textContent,
  ];
  for (const raw of candidates) {
    const text = (raw || "").replace(/\s+/g, " ").trim();
    if (!text || text.length < 4) continue;
    if (/^magnet:/i.test(text)) continue;
    if (GENERIC_MAGNET_LABEL_RE.test(text)) continue;
    return text.slice(0, 120);
  }
  return null;
}

export function getElementMagnetUri(el: Element): string | null {
  if (el instanceof HTMLAnchorElement && /^magnet:\?/i.test(el.href)) {
    return el.href;
  }
  const hrefAttr = el.getAttribute("href");
  if (hrefAttr && /^magnet:\?/i.test(hrefAttr.trim())) {
    return hrefAttr.trim();
  }
  for (const attr of MAGNET_DATA_ATTRS) {
    const val = el.getAttribute(attr);
    if (val && /^magnet:\?/i.test(val.trim())) {
      return val.trim();
    }
  }
  return null;
}

export function collectMagnetsFromPage(): MagnetCandidate[] {
  const collected: MagnetCandidate[] = [];

  const anchors = Array.from(
    document.querySelectorAll<HTMLAnchorElement>('a[href^="magnet:" i]')
  );
  for (const a of anchors) {
    const parsed = parseMagnetUri(a.href, "page");
    if (!parsed) continue;
    if (isDefaultMagnetName(parsed.displayName, parsed.infoHash)) {
      const label = extractElementMagnetLabel(a);
      if (label) parsed.displayName = label;
    }
    collected.push(parsed);
  }

  const attrSelector = MAGNET_DATA_ATTRS.map((a) => `[${a}]`).join(", ");
  const attrElements = Array.from(document.querySelectorAll(attrSelector));
  for (const el of attrElements) {
    const uri = getElementMagnetUri(el);
    if (!uri) continue;
    const parsed = parseMagnetUri(uri, "page");
    if (!parsed) continue;
    if (isDefaultMagnetName(parsed.displayName, parsed.infoHash)) {
      const label = extractElementMagnetLabel(el);
      if (label) parsed.displayName = label;
    }
    collected.push(parsed);
  }

  const bodyText = document.body?.innerText || "";
  if (/magnet:\?/i.test(bodyText)) {
    collected.push(...extractMagnetsFromText(bodyText));
  }

  return dedupeMagnets(collected);
}

function createMagnetCastButton(parsed: MagnetCandidate): HTMLButtonElement {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.setAttribute(BTN_ATTR, parsed.infoHash);
  btn.textContent = "⚡ 雷鸟秒播";
  btn.title = "通过 SniffCast 推送到电视边下边播";
  Object.assign(btn.style, {
    display: "inline-flex",
    alignItems: "center",
    marginLeft: "6px",
    padding: "2px 8px",
    fontSize: "11px",
    fontWeight: "600",
    lineHeight: "1.4",
    color: "#ffffff",
    background: "linear-gradient(135deg, #0ea5e9, #10b981)",
    border: "none",
    borderRadius: "999px",
    cursor: "pointer",
    verticalAlign: "middle",
    boxShadow: "0 1px 4px rgba(14,165,233,0.35)",
  });

  btn.addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    btn.textContent = "⚡ 推送中...";
    btn.disabled = true;
    chrome.runtime.sendMessage(
      {
        type: "CAST_MAGNET_FROM_PAGE",
        magnetUri: parsed.magnetUri,
        title: parsed.displayName,
      },
      (resp) => {
        btn.disabled = false;
        if (resp?.ok) {
          btn.textContent = "✓ 已推电视";
          setTimeout(() => {
            btn.textContent = "⚡ 雷鸟秒播";
          }, 2500);
        } else {
          btn.textContent = "⚠ 请先连电视";
          setTimeout(() => {
            btn.textContent = "⚡ 雷鸟秒播";
          }, 2500);
        }
      }
    );
  });

  return btn;
}

export function injectMagnetButtons(): void {
  const selector = [
    'a[href^="magnet:" i]',
    "[data-magnet]",
    "[data-clipboard-text]",
  ].join(", ");

  const candidates = document.querySelectorAll(selector);
  candidates.forEach((el) => {
    if (el.getAttribute(INJECTED_ATTR) === "1") return;
    if (el.hasAttribute(BTN_ATTR)) return;
    if (el.parentElement?.closest(`[${INJECTED_ATTR}="1"]`)) return;
    if (el.nextElementSibling?.hasAttribute(BTN_ATTR)) {
      el.setAttribute(INJECTED_ATTR, "1");
      return;
    }

    const uri = getElementMagnetUri(el);
    if (!uri) return;
    const parsed = parseMagnetUri(uri, "page");
    if (!parsed) return;

    if (isDefaultMagnetName(parsed.displayName, parsed.infoHash)) {
      const label = extractElementMagnetLabel(el);
      if (label) parsed.displayName = label;
    }

    el.setAttribute(INJECTED_ATTR, "1");
    const btn = createMagnetCastButton(parsed);
    el.insertAdjacentElement("afterend", btn);
  });
}
