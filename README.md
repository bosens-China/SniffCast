# SniffCast 嗅投

用 Chrome 扩展或手机上的网页遥控台，把视频投到同一局域网内支持 DLNA 的智能电视上。

![SniffCast 嗅投海报，电脑将视频投到电视上，手机控制播放](docs/assets/sniffcast.jpg)

## 为什么需要嗅投

有些视频在浏览器里能看，把网页链接发给电视却播不了。电视需要能直接读取的视频流，而网页可能要求登录，或将画面和声音分开传输。

嗅投在电脑上运行一个本地网关，负责解析链接、转发视频流，必要时合并音视频。电视从网关读取视频，手机或电脑就能当遥控器。

## 核心功能

- **网页遥控台与内置搜片**：手机打开网页遥控台默认展示“豆瓣高分”与“近期热播”海报墙，支持直接搜片名聚合检索在线流（4k影视优先）与高清磁力（磁力熊托底），也可在设置里随时更换资源站域名。
- **网页视频**支持直链和 HLS（`.m3u8`）播放列表。扩展可识别当前页面的视频，网页遥控台则可解析你粘贴的链接。
- **YouTube** 支持在播放时切换画质。可选清晰度取决于片源，支持 4K。嗅投还可以根据 SponsorBlock 标记跳过赞助片段和片头。
- **磁力链接**可通过 TorrServer 边下边播。多集资源支持选集。你可以保留内嵌字幕、封装外挂字幕，或把字幕直接烧录到画面上。
- **需要登录的网站**可在网关电脑的独立 Chrome 窗口中登录。网页遥控台下次解析时可复用登录状态。
- **电脑电源控制**：看完影片后可在手机 H5 远程让网关电脑定时**休眠**（macOS 为安全睡眠）或**关机**，支持跨平台（Windows / macOS / Linux）、二次确认及倒计时随时取消。

## 快速上手

让网关电脑、电视和用作遥控器的手机或平板连上同一个局域网。投屏期间请保持网关运行。

### 让 AI 助手启动

在仓库根目录打开 Codex、Claude Code 或其他编程助手，发送以下指令。

```text
请阅读 AGENTS.md 和 package.json，检查 Node.js 24+、pnpm、uv、FFmpeg 和 Google Chrome。
如有缺失，请说明安装方法。环境就绪后，依次执行 pnpm install、pnpm run setup:gateway
和 pnpm run build。构建成功后用 pnpm run start 启动网关，确认网页遥控台可以打开，
然后告诉我手机可访问的局域网地址和 Chrome 扩展的加载目录。
```

### 手动启动

准备好 Node.js 24 或更高版本、pnpm 和 uv，在仓库根目录执行以下命令。

```bash
pnpm install
pnpm run setup:gateway
pnpm run build
pnpm run start
```

网关用 Google Chrome 解析普通网页和处理登录，用 FFmpeg 合并 YouTube 音视频和处理字幕。请确保能在终端运行 `ffmpeg`。

磁力播放另需 TorrServer。默认不预装；首次在网页遥控台点击磁力资源时会自动弹出初始化安装界面，按当前电脑系统（macOS / Windows / Linux）自动下载并启动，也可手动执行 `pnpm --filter @sniffcast/gateway download:torrserver`。

### 第一次投屏

- **用手机或平板投屏**时，在浏览器打开 `http://<网关电脑的局域网 IP>:8000/`。例如，电脑的 IP 是 `192.168.1.10`，就打开 `http://192.168.1.10:8000/`。选择电视，粘贴视频页面链接，解析后选择视频投屏。
- **用电脑投屏**时，在 Chrome 打开 `chrome://extensions/`，开启“开发者模式”，点击“加载已解压的扩展程序”，选择 `apps/extension/.output/chrome-mv3`。打开视频页面并开始播放，再从扩展中选择电视和视频投屏。

## Docker Compose 生产部署

生产环境采用前后端独立容器编排：`web` 服务使用 Nginx 托管前端静态页并反向代理 `/api`、`/proxy`、`/media`、`/ws`（镜像 `boses/sniffcast-web:latest`），`gateway` 作为独立 Python 后端服务运行（镜像 `boses/sniffcast-gateway:latest`）：

```bash
cp .env.example .env
docker compose pull
docker compose up -d
```

启动后手机与电脑直接访问 `http://<宿主机局域网 IP>:8080/`（端口可通过 `.env` 中的 `SNIFFCAST_WEB_PORT` 自定义）。如需从源码本地构建，可执行 `docker compose up -d --build`。`gateway` 默认使用 `network_mode: host` 以便在 Linux / NAS 宿主机上通过 SSDP 组播发现局域网电视，并将配置、播放历史、登录态与按需下载的 TorrServer 持久化到 `./data` 与 `./bin`。

### CI 与发布（GitHub Actions）

- **持续集成（`.github/workflows/ci.yml`）**：在 `main` 分支推送与 PR 时自动执行 `pnpm run check`、`pnpm run build`、Chrome 扩展打包（`pnpm run zip:ext`）及前后端 Docker 构建验证。
- **自动发布（`.github/workflows/release.yml`）**：
  - 推送至 `main` 或打 `v*` 版本标签（如 `git tag v0.2.0 && git push --tags`）时，并行构建并推送多架构镜像（`linux/amd64`、`linux/arm64`）至 `boses/sniffcast-web` 与 `boses/sniffcast-gateway`；
  - 打 `v*` 标签或手动触发 workflow 并填写 `release_tag` 时，自动创建 GitHub Release 并附带 Chrome 扩展 `.zip` 安装包及 `SHA256SUMS.txt`。
- **需在 GitHub 仓库 `Settings -> Secrets and variables -> Actions` 配置的密钥**：
  - `DOCKERHUB_TOKEN`：Docker Hub Personal Access Token（具备读写镜像权限）；
  - `DOCKERHUB_USERNAME`：可选，默认 `boses`。

## 本地开发

安装依赖后，在仓库根目录运行 `pnpm run dev`，同时启动 Chrome 扩展、H5 网页遥控台和网关。按 Vite 终端输出的实际地址（默认 `http://127.0.0.1:5173/`，端口被占用时会自动递增）打开即可预览 H5，修改代码后自动热更新；开发模式下 8000 端口仅作为纯后端 API / 流媒体网关，不再返回旧静态构建页。端口占用时以 Vite 输出的地址为准。

也可以用 `pnpm run dev:ext`、`pnpm run dev:remote` 或 `pnpm run dev:gateway` 分别启动扩展、H5 或网关。H5 的接口请求和实时状态更新需要本机网关运行在 8000 端口。

网页遥控台位于 [apps/remote](apps/remote)。单独运行 `pnpm run test:remote` 可检查 H5 逻辑，运行 `pnpm run build:remote` 可更新网关提供给手机的页面，无需重新构建扩展。

## 文档与许可

[产品设计](docs/PRD.md) · [文档索引与开发进度](docs/index.md) · [开发规范](AGENTS.md)

本项目仅供个人学习和家庭局域网自用。仓库尚未提供开源许可证。
