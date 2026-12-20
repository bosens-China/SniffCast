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

### Windows 后台常驻与开机自恢复（仅 Windows）

日常在本机使用时，无需保留终端窗口，也无需安装 Docker 或第三方进程管理器。构建一次 `pnpm run build` 后，可执行以下命令通过 Windows 原生「任务计划程序」与 `pythonw.exe` 在后台无窗口托管网关和 H5 网页遥控台（此套 `service:*` 命令仅面向 Windows 实现，macOS 与 Linux 请继续使用 `pnpm run start`）：

```bash
pnpm run service:install       # 注册当前用户登录自启计划任务，并立即在后台启动
pnpm run service:status        # 查看运行状态、PID、开机自启状态与手机 H5 地址
pnpm run service:logs          # 查看最近 100 行运行日志（sniffcast.log）
pnpm run service:logs:follow   # 实时滚动追踪新增日志（Ctrl+C 退出）
pnpm run service:restart       # 修改 Python 后端代码后平滑重启后台网关
pnpm run service:stop          # 临时停止后台网关（释放 8000 端口供 pnpm run dev 使用）
pnpm run service:start         # 重新拉起后台网关
pnpm run service:uninstall     # 停止后台网关并移除开机自启计划任务
```

修改 `apps/remote` 前端代码后执行 `pnpm run build:remote` 即可直接刷新 H5 页面生效；修改 `apps/gateway` 后端代码后执行 `pnpm run service:restart` 即可重新加载。

### 第一次投屏

- **用手机或平板投屏**时，在浏览器打开 `http://<网关电脑的局域网 IP>:8000/`。例如，电脑的 IP 是 `192.168.1.10`，就打开 `http://192.168.1.10:8000/`。选择电视，粘贴视频页面链接，解析后选择视频投屏。
- **用电脑投屏**时，在 Chrome 打开 `chrome://extensions/`，开启“开发者模式”，点击“加载已解压的扩展程序”，选择 `apps/extension/.output/chrome-mv3`。打开视频页面并开始播放，再从扩展中选择电视和视频投屏。

### 在网页遥控台投本地音视频

选好电视后，点击搜索框旁的「本地投屏」；手机端（`< 768px`）请先点击顶栏搜索图标，在展开的两行下拉面板中点击「本地投屏 · 电脑片库」。

- **选择本机文件**。64 MB 以内的音视频完整上传后自动投屏。更大的文件默认按需播放，先传首尾，随后按电视的读取请求补传并少量预读。拖动进度条会优先传输目标位置的数据。播放时可以收起面板使用遥控器，再次打开「本地投屏」入口（传输进行中会显示实时进度或「按需」）即可返回。
- **电脑媒体库**。在网关电脑上打开 [本机遥控台](http://127.0.0.1:8000/)，依次点击「本地投屏」和「管理共享」。选择系统推荐的目录或粘贴完整文件夹路径，核对后点击「共享」。Windows 会列出“视频”和“音乐”文件夹及这两个库中可识别的本地目录。用手机打开局域网遥控台，即可逐层打开文件夹、查看「全部媒体」，或直接按文件名搜索。点击文件后电视从电脑读取，支持从观看历史续播。

**想锁屏观看时**，请先选「上传剩余部分」或「上传完整视频」，等到页面提示可以锁屏。传输期间请手动保持亮屏，并让网页留在前台。

- 「上传剩余部分」适合从当前进度看到结尾。回看尚未上传的片段需要手机返回原网页。结束手机传输后，回看缺失的内容需要重新选文件。这一选项依赖视频索引，主要支持常规 MP4、MOV。无法定位时请选完整上传。
- 「上传完整视频」会补齐所有缺失的分块，继续当前播放。完成后可以关闭网页、随意回看，网关重启后也可从「历史」续播。

**手机视频**默认开启「自动适配电视」。常见的横屏 H.264 + AAC MP4 直接播放。竖屏视频等比居中、左右留黑。MOV、带旋转标记的手机视频和 HEVC 编码的 MP4 由电脑按需转换为 720p HLS，最高 30 帧/秒。识别到 HLG 或 PQ 时，网关将画面转换为 SDR，不保留杜比视界效果。

自动适配需要网关电脑安装 FFprobe 和 FFmpeg，HDR 转换还需要 `zscale` 和 `tonemap` 滤镜。如果电视支持原片或无法播放 HLS，可取消勾选「自动适配电视」再投屏。

上传文件保存在网关电脑的系统临时目录（Windows 下为 `%TEMP%\SniffCast-uploads`）。完整缓存从首次上传起最多保留 7 天，系统可能提前清理。部分缓存只服务于当前传输与播放，不保证重启后可用。临时文件共用 20 GB 空间，网关预留 1 GB 磁盘空间。清理缓存不影响手机或电脑上的原文件。

共享默认关闭。开启后，能访问遥控台的局域网设备都可浏览和投屏共享目录下的音视频，请仅在可信网络中使用。点击「停止共享」可撤销访问，原文件保留，已生成的观看记录可在「历史」中单独删除。

## CI 与发布（GitHub Actions）

- **持续集成（`.github/workflows/ci.yml`）**：在 `main` 分支推送与 PR 时自动执行 `pnpm run check`、`pnpm run build` 与 Chrome 扩展打包（`pnpm run zip:ext`）。
- **自动发布（`.github/workflows/release.yml`）**：
  - 推送至 `main` 时通过 Release Please 自动汇总提交并生成版本发布 PR，合并后同步更新三包版本号、打标签并创建 GitHub Release；
  - 自动构建 Chrome 扩展 `.zip` 安装包及 `SHA256SUMS.txt` 并附带上传至对应的 GitHub Release（也支持通过 `v*` 标签或手动触发 workflow 填写 `release_tag` 发布）。

## 本地开发

安装依赖后，在仓库根目录运行 `pnpm run dev`，同时启动 Chrome 扩展、H5 网页遥控台和网关。按 Vite 终端输出的实际地址（默认 `http://127.0.0.1:5173/`，端口被占用时会自动递增）打开即可预览 H5，修改代码后自动热更新；开发模式下 8000 端口仅作为纯后端 API / 流媒体网关，不再返回旧静态构建页。端口占用时以 Vite 输出的地址为准。

也可以用 `pnpm run dev:ext`、`pnpm run dev:remote` 或 `pnpm run dev:gateway` 分别启动扩展、H5 或网关。H5 的接口请求和实时状态更新需要本机网关运行在 8000 端口。

网页遥控台位于 [apps/remote](apps/remote)。单独运行 `pnpm run test:remote` 可检查 H5 逻辑，运行 `pnpm run build:remote` 可更新网关提供给手机的页面，无需重新构建扩展。

## 文档与许可

[产品设计](docs/PRD.md) · [文档索引与开发进度](docs/index.md) · [开发规范](AGENTS.md)

本项目仅供个人学习和家庭局域网自用。仓库尚未提供开源许可证。
