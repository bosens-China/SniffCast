# SniffCast 嗅投

将网页视频流、YouTube 4K 和磁力资源投屏到局域网智能电视的浏览器扩展与本地网关。

## 背景与痛点

在局域网内把网页视频投到客厅智能电视，往往比想象中麻烦。普通 DLNA 投屏只支持公开直链，但真实网页里的视频源大多藏在 `blob:` 媒体流、防盗链 `.m3u8` 切片列表和音画分离的 YouTube 高清流背后。

传统方案依赖桌面浏览器扩展，换到手机或平板后难以复用。遇到磁力链接或需要登录的站点时，手动转链、下载和切设备也会打断观影体验。

SniffCast 嗅投通过“浏览器扩展 / 网页遥控台 + 本地网关”的分层方式解决这些问题，把嗅探、反代预取、实时混流和 DLNA 控播收拢到同一条局域网链路中。

```mermaid
flowchart LR
  A["电脑 Chrome 扩展 / 手机与平板遥控台"] --> B["本地网关（无头嗅探 · 防盗链反代 · 实时混流）"]
  B --> C["局域网智能电视 / DLNA 设备"]
```

## 核心能力

- **电脑扩展与局域网网页端能力对齐**：电脑端 Chrome 扩展支持弹窗、侧边栏和页内悬浮遥控器；手机和平板在局域网浏览器打开网关地址，即可使用同等的链接解析、设备切换、播放历史和紧凑小遥控器。
- **网页视频嗅探与防盗链反代**：自动识别普通网页中的 `blob:` 底层源、HLS（`.m3u8`）多清晰度列表和直链，过滤短时贴片广告与小体积装饰片段；播放时由本地网关附带原始请求头反代并预取切片，保障智能电视稳定解码。
- **YouTube 多画质加速与在线切换**：支持 720p 至 4K 画质解析、本地分块并发拉流和 SponsorBlock 跳过片头广告，播放过程中可直接切换清晰度并尽量接续进度。
- **磁力边下边播与字幕处理**：提取网页或手动粘贴的 `magnet:?` 磁力链接，支持多集列表选播，并可选内嵌字幕、外挂无损封装 MKV 和硬字幕烧录三种策略。
- **按需弹窗持久化登录**：普通免登录页面全程后台无窗口静默解析；遇到需登录站点时，可在网关电脑按需弹出独立 Chrome 窗口完成扫码或账号登录，关闭后自动复用登录态，不影响日常浏览器。

## 快速上手（AI 协作优先）

如果你使用 Claude Code、Codex、Cursor 和 Antigravity 等 AI 编程助手，可以直接发送下面这段指令完成环境检查、构建和启动：

```text
请阅读当前仓库的 AGENTS.md 和 package.json，检查本机 Node.js 24+、pnpm、uv、FFmpeg 和 Google Chrome 是否就绪；如缺失外部依赖请先给出安装指引，否则执行 pnpm install、pnpm run setup:gateway 和 pnpm run build，确认无报错后以 pnpm run start 启动本地网关，最后告诉我局域网网页遥控台地址和扩展加载目录。
```

### 外部前提

- **FFmpeg**：需位于系统 `PATH` 中，用于 YouTube 实时混流和磁力字幕封装。
- **TorrServer**：仅磁力播放需要，可通过 `pnpm --filter @sniffcast/gateway download:torrserver` 下载。
- **Google Chrome**：仅局域网网页端的后台网页嗅探和按需登录窗口需要，复用本机正式版 Chrome。

### 常用手动命令

```bash
pnpm run build   # 构建 Chrome 扩展与局域网网页遥控台
pnpm run start   # 启动本地网关（默认端口 8000）
pnpm run check   # 运行全仓代码检查、类型校验和单元测试
```

- **加载 Chrome 扩展**：在 `chrome://extensions` 开启开发者模式，加载已构建的 `apps/extension/.output/chrome-mv3` 目录。
- **打开局域网网页遥控台**：在同局域网的手机、平板和电脑上访问 `http://<网关局域网 IP>:8000/`。

## 延伸文档与说明

详细产品决策与进度文档见 [docs/PRD.md](docs/PRD.md)、[docs/index.md](docs/index.md) 和 [AGENTS.md](AGENTS.md)。

当前仓库未附带开源许可证文件（`package.json` 标记为 `private`），仅限个人学习与家庭局域网自用；如需对外开源分发，请先补充对应的 `LICENSE` 文件。
