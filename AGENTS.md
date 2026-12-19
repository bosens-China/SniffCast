---
description: SniffCast 仓库架构规范、前端 UI/样式守则、流媒体与嗅探核心约束及交付校验流程。
---

# SniffCast 项目规范

## 1. 代码模块化与产品文案
- **单文件 400 行上限与目录 `<= 5` 文件规范**：
  - 所有生产源码文件（`apps/extension/src/**`、`apps/remote/src/**`、`packages/shared/src/**`、`packages/ui/src/**`、`apps/gateway/backend/**` 不含构建产物 `static/`、`apps/gateway/scripts/**`）必须严格保持在 `<= 400` 行以内。文件增长接近上限时应主动按职责拆分为高内聚子模块或 Mixin，禁止堆叠成超大文件。
  - 所有代码目录（含测试目录与 Python `__init__.py`）保持 `<= 5` 个文件，按领域拆分为子包/子目录。**唯一明确例外**：`packages/ui/src/components/ui/`（遵循 shadcn/ui CLI `components.json` 扁平约定，当前 9 个基础组件）以及构建产物/运行时目录（`apps/gateway/backend/static/`、`apps/gateway/data/`、`apps/gateway/bin/`）。
- **去品牌化的通用投屏文案**：保留产品名 `SniffCast 嗅投`，所有界面文案、错误提示、联调测试字幕及测试数据统一使用通用表述（`智能电视`、`投屏设备`、`DLNA 设备`）。禁止在面向用户的文案中硬编码单一电视品牌或型号（如 `雷鸟`、`75R69A`）；`backend/core/config.py` 中的 `preferred_device_keywords` 保持覆盖主流电视品牌。

## 2. 前端技术栈、主题配色与布局（`apps/extension` 与 `apps/remote`）
- 两端各自维护入口、业务 Hook 和测试，通过 `@sniffcast/shared` 共用网关客户端和类型，通过 `@sniffcast/ui` 共用组件与主题。扩展 API 和 WXT 代码留在 `apps/extension`。
- **纯 React 19 + shadcn/ui + Tailwind v4 原子化样式**：
  - 禁止新增原始 `.css` 样式文件、自定义 `.class` 选择器块或多属性内联 `style={{...}}`（仅拖拽动态坐标 `translate3d` 与 Shadow DOM 外部宿主 `shadowHost` 容器重置例外）。
  - `packages/ui/src/styles/globals.css` 是全仓唯一的样式源文件（仅包含 `@import "tailwindcss"`、`@custom-variant dark`、shadcn 主题 CSS 变量、`@theme inline` 及 `@layer base` 规则）。两端均在 Tailwind 插件前调用 `@sniffcast/ui/tailwindSources` 的预转换插件，通过 `@source` 扫描共享组件与各自应用的 `src/`。
  - **Shadow DOM 隔离规范（`entrypoints/content.ts`、`components/floating/**`、`lib/content/magnetDom.ts`）**：通过 `createShadowRootUi` / `adoptedStyleSheets` 将编译后的 Tailwind 样式注入 ShadowRoot，并在容器节点同步明暗主题类。Shadow DOM 内严禁使用会挂载到 `document.body` 的 Radix Portal 组件（如 `Dialog`、`SelectContent`），应使用无 Portal 组件（`Slider`、`Button`、`Badge`、`Card` 或 Tailwind 样式的原生 `<select>`）。
  - **局域网网页遥控台（`apps/remote`）** 通过 `apps/remote/vite.config.ts` 直接构建到 `apps/gateway/backend/static/`（开发与生产统一 `base: "/"`，后端接口固定使用 `/api`、`/proxy`、`/media`、`/ws` 前缀，静态资源按 `/`、`/manifest.json`、`/icon.svg` 与 `/assets/*` 托管）。此目录已加入 `.gitignore`。未构建时，网关对 `/` 与 `/manifest.json` 返回 HTTP 503 提示；`pnpm dev` 开发模式下网关以纯 API 模式运行（`SNIFFCAST_DEV_MODE=1`，不返回旧静态页也不硬编码 Vite 端口）；本机生产运行（`pnpm run build && pnpm run start`）由网关直接托管构建后的静态前端。开发服务器仅监听本机，向网关转发 `/api`、`/proxy`、`/media` 与 `/ws`。
- **主题色规范（shadcn 默认黑灰 + 现代纯黑深色模式）**：
  - `:root` 浅色模式使用无色度（`0` chroma）中性黑灰配色；`.dark` 深色模式使用现代纯黑配色（`--background: oklch(0.141 0 0)`、`--card: oklch(0.178 0 0)`、`--border: oklch(0.269 0 0)`、`--primary: oklch(0.922 0 0)`）。
  - 避免使用蓝/青/绿/红等装饰性彩色渐变或霓虹发光阴影，仅保留克制的语义状态指示（`emerald-500` 在线/播放小圆点、`amber-500` 缓冲/警告、`destructive` 停止/报错）。
- **零多余滚动条**：
  - 禁止在浏览器扩展 `popup` 根节点写死受限固定高度（如 `h-[520px]`），应让弹窗在 Chrome `600px` 原生上限内随内容自然撑开（`w-[400px] max-h-[600px]`，仅在打开 `SettingsDialog` 时补充 `min-h-[540px]`）。
  - YouTube 专属模式、`TvSetupGate`、默认态 `SettingsDialog` 以及 1~2 条内容的视频嗅探/磁力页必须保持紧凑排版，确保无纵向或横向多余滚动条（`overflow == 0`）。

## 3. 流媒体加速、路由缓存与嗅探核心不变量
- **域名路由 24 小时落盘缓存与遇错自动重测**：`backend/network/router.py` + `backend/network/cache.py` 将各域名的「直连 vs 系统代理」竞速结果持久化缓存 24 小时（`86400s`，落盘于 `apps/gateway/data/route_cache.json`，默认路径跳过 RFC-2606 测试域名）。当上游请求发生超时、连接异常或返回 `403/502/503/504` 时，调用 `invalidate_http_route()` 自动清除该域名缓存并重新探测切线。
- **YouTube 解析与本地分块加速**：
  - `backend/youtube/extract/extractor.py` 中必须始终开启 `"js_runtimes"`（无 Cookie 时解算 YouTube `n` 限速挑战所必需）并保持 `"check_formats": False`（避免 30~60 秒 HLS 测试分片阻塞），同时保留 `socket_timeout: 15` 与 `retries: 2`。
  - `googlevideo.com` 音视频流统一经 `YouTubeChunkRelay`（`backend/youtube/relay/server.py` + `backend/youtube/relay/pool.py`）使用有界 `&range=` 并发分块、预热 `_SHARED_SSL_CONTEXT` 及 `403` 坏连接淘汰机制拉取。
- **HLS 反代预取、磁力二进制与浏览器嗅探**：
  - `ProxyManager`（`backend/proxy/`）在解析 `.m3u8` 时将 `#EXT-X-KEY` / `#EXT-X-MAP` 密钥与初始化段同开场切片一并预热进有界 LRU 内存缓存（`INITIAL_PLAYLIST_PREFETCH_SEGMENTS = 4`、`PREFETCH_AHEAD_SEGMENTS = 6`）。
  - 磁力运行时二进制位于 `apps/gateway/bin/TorrServer.exe`（已加入 `.gitignore`，与 Python 源码 `backend/` 分离）。
  - `lib/content/pageCollector.ts` 递归扫描同源 `<iframe>` 的 DOM 与 `performance` 资源记录，并传递 `<meta name="referrer" content="never">`（`noReferrer`）。
  - `lib/background/sniff/tabSniffStore.ts` 对页面历史 `performance` 补充条目赋予低优先级递增时序 `detectedAt: idx + 1`，确保绝不覆盖 `webRequest` 最新捕获的自动换源地址（如 `?avoid=...`）；`lib/background/sniff/hlsInspector.ts` 支持最长 `15s` / `1 MB` 的长电影 `.m3u8` 列表缓存。

## 4. 交付前必跑校验
- 完成代码修改后，必须执行 `pnpm run check`（涵盖 `eslint --max-warnings 0`、`ruff check`、`tsc --noEmit`、`mypy`、网关 `unittest` 单测与扩展、网页遥控台的 `node --test` 单测）以及 `pnpm run build`（同时编译 WXT `.output/chrome-mv3` 与网页遥控台 `apps/gateway/backend/static`），确保全部零警告、零错误通过。
