import {
  dedupeMagnets,
  extractMagnetsFromText,
  extractSizeFromMagnetLabel,
  isDefaultMagnetName,
  parseMagnetUri,
  type MagnetCandidate,
} from "@sniffcast/shared";
import { sendMessage } from "@/lib/runtime/messaging";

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

const AT_PROPERTY_BLOCKS = /(\s*@(property|font-face)[\s\S]*?{[\s\S]*?})/gm;

let sharedMagnetSheet: CSSStyleSheet | null = null;
let magnetSheetInitialized = false;

function getMagnetShadowSheet(): CSSStyleSheet | null {
  if (typeof CSSStyleSheet === "undefined") return null;
  if (!sharedMagnetSheet) {
    sharedMagnetSheet = new CSSStyleSheet();
  }
  if (!magnetSheetInitialized) {
    magnetSheetInitialized = true;
    void (async () => {
      try {
        if (typeof chrome === "undefined" || !chrome.runtime?.getURL) return;
        const url = chrome.runtime.getURL("/content-scripts/content.css");
        const rawCss = await (await fetch(url)).text();
        const normalized = rawCss.replaceAll(":root", ":host");
        const docRules = Array.from(
          normalized.matchAll(AT_PROPERTY_BLOCKS),
          (m) => m[0]
        )
          .join("")
          .trim();
        const shadowCss = normalized.replace(AT_PROPERTY_BLOCKS, "").trim();
        sharedMagnetSheet?.replaceSync(shadowCss);

        if (
          docRules &&
          !document.querySelector(
            "style[wxt-shadow-root-document-styles], style[data-sniffcast-tw-props]"
          )
        ) {
          const styleEl = document.createElement("style");
          styleEl.setAttribute("data-sniffcast-tw-props", "1");
          styleEl.textContent = docRules;
          (document.head ?? document.body)?.append(styleEl);
        }
      } catch {
        // Ignore if stylesheet cannot be fetched in invalidated or test contexts
      }
    })();
  }
  return sharedMagnetSheet;
}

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

function parseMagnetFromElement(el: Element, uri: string): MagnetCandidate | null {
  const parsed = parseMagnetUri(uri, "page");
  if (!parsed) return null;
  if (isDefaultMagnetName(parsed.displayName, parsed.infoHash)) {
    const label = extractElementMagnetLabel(el);
    if (label) parsed.displayName = label;
  }
  if (!parsed.sizeText) {
    parsed.sizeText = extractSizeFromMagnetLabel(parsed.displayName);
  }
  return parsed;
}

export function collectMagnetsFromPage(
  rootDoc: Document = document
): MagnetCandidate[] {
  const collected: MagnetCandidate[] = [];

  const anchors = Array.from(
    rootDoc.querySelectorAll<HTMLAnchorElement>('a[href^="magnet:" i]')
  );
  for (const a of anchors) {
    const parsed = parseMagnetFromElement(a, a.href);
    if (parsed) collected.push(parsed);
  }

  const attrSelector = MAGNET_DATA_ATTRS.map((a) => `[${a}]`).join(", ");
  const attrElements = Array.from(rootDoc.querySelectorAll(attrSelector));
  for (const el of attrElements) {
    const uri = getElementMagnetUri(el);
    if (!uri) continue;
    const parsed = parseMagnetFromElement(el, uri);
    if (parsed) collected.push(parsed);
  }

  const bodyText = rootDoc.body?.innerText || "";
  if (/magnet:\?/i.test(bodyText)) {
    collected.push(...extractMagnetsFromText(bodyText));
  }

  return dedupeMagnets(collected);
}

function createMagnetCastButton(parsed: MagnetCandidate): HTMLSpanElement {
  const host = document.createElement("span");
  host.setAttribute(BTN_ATTR, parsed.infoHash);
  const shadow = host.attachShadow({ mode: "closed" });
  const sheet = getMagnetShadowSheet();
  if (sheet && "adoptedStyleSheets" in shadow) {
    shadow.adoptedStyleSheets = [sheet];
  }

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className =
    "ml-1.5 inline-flex cursor-pointer items-center rounded-full border border-zinc-700/80 bg-zinc-900 px-2 py-0.5 align-middle font-sans text-[11px] leading-snug font-semibold tracking-normal whitespace-nowrap text-zinc-50 normal-case no-underline shadow-xs transition-colors select-none hover:bg-zinc-800 active:scale-95 disabled:cursor-wait disabled:opacity-70";
  btn.textContent = "⚡ 电视秒播";
  btn.title = "通过 SniffCast 推送到电视边下边播";

  const flashLabel = (label: string) => {
    btn.disabled = false;
    btn.textContent = label;
    window.setTimeout(() => {
      btn.textContent = "⚡ 电视秒播";
    }, 2500);
  };

  btn.addEventListener("click", (ev) => {
    if (!ev.isTrusted) return;
    ev.preventDefault();
    ev.stopPropagation();
    btn.textContent = "⚡ 推送中...";
    btn.disabled = true;
    void sendMessage("CAST_MAGNET_FROM_PAGE", {
      magnetUri: parsed.magnetUri,
      title: parsed.displayName,
    })
      .then((resp) => flashLabel(resp?.ok ? "✓ 已推电视" : "⚠ 请先连电视"))
      .catch(() => flashLabel("⚠ 请先连电视"));
  });

  shadow.append(btn);
  return host;
}

const MAGNET_INJECT_SELECTOR = [
  'a[href^="magnet:" i]',
  "[data-magnet]",
  '[data-clipboard-text^="magnet:" i]',
].join(", ");

function injectMagnetCandidate(el: Element): void {
  if (el.getAttribute(INJECTED_ATTR) === "1") return;
  if (el.hasAttribute(BTN_ATTR)) return;
  if (el.parentElement?.closest(`[${INJECTED_ATTR}="1"]`)) return;
  if (el.nextElementSibling?.hasAttribute(BTN_ATTR)) {
    el.setAttribute(INJECTED_ATTR, "1");
    return;
  }

  const uri = getElementMagnetUri(el);
  if (!uri) return;
  const parsed = parseMagnetFromElement(el, uri);
  if (!parsed) return;

  el.setAttribute(INJECTED_ATTR, "1");
  const btnHost = createMagnetCastButton(parsed);
  el.insertAdjacentElement("afterend", btnHost);
}

export function injectMagnetButtons(root: ParentNode = document): void {
  if (root instanceof Element && root.matches(MAGNET_INJECT_SELECTOR)) {
    injectMagnetCandidate(root);
  }
  const candidates = root.querySelectorAll(MAGNET_INJECT_SELECTOR);
  candidates.forEach(injectMagnetCandidate);
}
