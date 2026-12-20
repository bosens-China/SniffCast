# SniffCast 产品决策

## 设备与播放状态

扩展和网页遥控台只展示浏览器实际嗅探到的内容、网关返回的数据和真实投屏会话。网关无法连接时提示用户检查连接。两端的测试投屏都会向选中的设备发送测试视频。

## YouTube 投屏

悬浮遥控器顶部显示电视上报的播放状态，标题下方展示实际画质、网关缓存量、缓存速度和供给倍率；支持按片源可用档位（1080p / 2K / 4K）手动切换画质并尽量接续播放进度，不做自动降画质或自动切代理。电视可能仍在缓冲，即使网关已经缓存了几分钟的视频。

- 投屏时网关立即向电视发出播放指令，并在 HLS 与 MKV 两种模式下提前拉流；换片、跳转或停止时回收旧任务，保留 SponsorBlock 跳过片头与恰饭片段能力。HLS 分片写完即可交付，起播没有最低缓存秒数要求，单片最多等 45 秒（电视也可能自行提前断开）。
- HLS 目标分片 4 秒，按最后一次请求的分片之后连续可用的分片估算缓存，领先约 180 秒后暂停预取；电视继续读取已缓存分片并在请求下一个未缓存分片时恢复预取。MKV 按实际分辨率限制内存并按需分配。
- 缓存速度显示最近 3 秒网关处理音视频数据的平均速率（HLS 按压缩音视频包字节数计算，MKV 按写入预取队列数据量计算）；无新数据时显示 0 B/s，短时抖动、预取暂停或读取结束不误报持续低速，暂停时保留速度并说明状态。日志记录解析、投屏、首个可用数据、电视请求与反馈（真实出画仍取决于电视）。

相关实现见[YouTube 投屏引擎](../apps/gateway/backend/youtube/engine.py)、[音视频包统计](../apps/gateway/backend/youtube/hls/packets.py)和[悬浮遥控器](../apps/extension/src/components/floating/FloatingRemote.tsx)。分片发布和包大小字段见 FFmpeg 的 [HLS](https://ffmpeg.org/ffmpeg-formats.html#hls-2) 和 [framecrc](https://ffmpeg.org/ffmpeg-formats.html#framecrc) 文档。

## 局域网网页端链接解析与投屏

局域网网页遥控台面向手机 H5 与平板，与电脑端 Chrome 扩展保持能力对齐，同时保持电脑端扩展原样不动。

网页遥控台与扩展分别构建，共用 [UI 组件和主题](../packages/ui)以及[网关客户端和类型](../packages/shared)。[本地开发](../README.md#本地开发)时可同时启动扩展、网页遥控台和网关。前端始终使用根路径 `base: "/"`，后端接口与流媒体固定使用 `/api`、`/proxy`、`/media`、`/ws` 前缀。本地 `pnpm dev` 下 8000 端口仅作为纯 API 网关（不返回旧静态页、不硬编码 Vite 端口），前端按 Vite 终端输出的实际端口访问；本机生产运行（`pnpm run build && pnpm run start`）由网关直接托管构建到 `apps/gateway/backend/static/` 的前端静态页。

- **三端流媒体工作台布局与信息优先级**：
  - **PC 端（`>= 1024px`）**：采用左侧固定导航栏（发现片源 / 链接解析 / 观看历史 + 底部折叠设备状态、设置与主题切换）+ 吸顶全宽「搜片名 / 贴链接」命令栏 + 流式无上限主内容区（海报墙在大屏自适应扩展至 `5~7` 列）+ 底部宽屏控制条。
  - **平板端（`768px ~ 1023px`）**：紧凑顶栏 + 分段导航标签 + 自适应海报墙 + 底部浮层控制条。
  - **手机 H5（`< 768px`）**：紧凑顶栏 + 吸顶搜索/链接栏 + 底部固定三标签导航栏（存在活跃投屏时，迷你遥控条无缝停靠在底部导航上方）。
  - **发现优先与历史后置**：首屏聚焦「搜片名 / 贴链接」与海报墙（`豆瓣高分` 来自磁力熊 Top250 且支持翻页，`近期热播` 来自 4k影视首页）；「继续观看」移至海报墙下方（仅在有记录时展示），同时提供独立「观看历史」视图。粘贴提交视频链接时自动切换至「链接解析」视图。
- **设备检测默认折叠与抽屉式管理**：设备检测与状态区默认折叠为紧凑胶囊/状态条；未自动连接时支持直接展开内联输入框填写智能电视 IP 或描述 XML 地址完成手动配置；完整的设备扫描、切换、移除、联调测试与解码能力入口统一收口于 `Sheet` 抽屉组件（桌面与平板端右侧滑出，手机端底部滑出）。
- **三源聚合检索、按类型详情页与选集观看标记**：关键词搜索并行检索内置的 `4k影视`、`磁力熊` 与 `YouTube`（通过 `yt-dlp` 扁平提取快速返回 `16:9` 横版视频卡片、时长与频道名，并支持「长视频 ≥20 分钟」筛选，点击直接进入 YouTube 解析与画质选择；单源失败互不阻塞，宽屏默认三源分区展示、手机端默认按源标签切换；首页发现页保持「豆瓣高分」与「近期热播」每页 50 条的清爽结构）。详情页统一展示解析自磁力熊 JSON-LD 与 4k影视页面的真实剧情简介（可展开）及年份/评分/主演/标签等元信息，并按内容形态分流：单部电影突出「立即在线播放（4k影视）」与下方「高清磁力」版本列表；多集剧集/动漫/综艺直接解析并呈现「分季切换 + 选集网格」（支持正序/倒序与 50 集分段，磁力降级收口为次要折叠区），同时在网关本地持久化已看与「上次看到」集数标记并跨端同步。仅点选 4k影视播放时按需触发无头 Chrome 嗅探 `.m3u8`；TorrServer 默认不预装，点击磁力资源时若未安装，弹出初始化安装界面并按当前网关系统（macOS / Windows / Linux）自动下载、校验、启动并展示实时进度，就绪后自动继续播放。
- **网关分级解析与安全边界**：先按链接类型分流（YouTube 走 `/api/youtube/inspect` 与多画质/SponsorBlock 投屏，磁力链接直接提取并支持选集与字幕策略，普通网页由网关按需拉起无头 Chrome 嗅探有效视频流与磁力，过滤 `< 30s` 贴片广告与 `< 1 MB` 小文件）。默认拦截本机与内网管理地址（SSRF 防护，涵盖目录抓取与海报反代的逐跳重定向校验），并在对外快照中脱敏 `Cookie` 请求头、仅在网关私有映射中用于反代。
- **独立目录持久化登录**：网关使用独立 Chrome 用户目录持久化网站登录态，日常无窗口静默解析；遇需登录站点时按需在网关电脑弹出纯净可见 Chrome 窗口完成扫码或密码登录，关闭后保存会话并同步导出 Cookie 供后续网页与 YouTube 解析复用，不在手机端流化远程桌面。
- **网关电脑远程电源控制**：网页遥控台顶部与侧边栏提供「电脑电源」入口，支持远程让运行网关的电脑定时**休眠**（macOS 自动映射为低功耗安全**睡眠**）或**关机**。后端统一维护可取消的内存倒计时（默认 30 秒，支持 30 秒 / 15 / 30 / 60 / 90 分钟）并通过 WebSocket 同步多端状态，前端强制二次确认并在顶部展示带实时倒计时与一键取消的横幅；同时按 Windows / macOS / Linux 自动适配系统命令，在 Docker 容器或通过 `SNIFFCAST_DISABLE_HOST_POWER=1` 禁用时明确提示不可用。

- **历史记录封面卡片与封面采集**：播放历史记录支持持久化 `poster_url`，并在影视榜单/搜片、YouTube（`yt-dlp` 缩略图）与普通网页（`<video poster>`、`og:image`、`twitter:image`、`image_src`）投屏时自动采集，统一经网关海报代理接口安全加载，断点续播时保留已有封面。网页遥控台统一以封面卡片展示历史记录（首页搜索框下方全端展示「继续观看」封面卡片区，手机横向滑动、宽屏 3~5 列铺开，历史弹窗为双列卡片网格，无封面条目使用统一占位封面）。

相关实现见[网页遥控台](../apps/remote/src/RemoteApp.tsx)、[电脑电源控制弹窗](../apps/remote/src/modules/power/HostPowerDialog.tsx)、[宿主机电源调度服务](../apps/gateway/backend/power/service.py)、[历史卡片组件](../apps/remote/src/modules/components/HistoryList.tsx)、[影视目录与双源搜索](../apps/gateway/backend/catalog/service.py)、[网关嗅探调度](../apps/gateway/backend/sniff/manager.py)与[持久化登录管理](../apps/gateway/backend/sniff/providers/auth.py)。

## 本地运行与分发

- **宿主机原生运行**：在电脑本机通过 `pnpm run build && pnpm run start` 直接启动网关（监听 `0.0.0.0:8000`），由网关一体托管 `apps/remote` 静态页面与后端 API / 流媒体反代，直接访问局域网 UDP SSDP 组播发现电视，并完整支持本机远程电源控制与独立 Chrome 窗口登录，数据与 TorrServer 持久化在 `apps/gateway/data/` 与 `apps/gateway/bin/`。
- **Windows 后台常驻与开机自恢复（仅 Windows）**：提供零第三方依赖的 `pnpm run service:*` 命令集（[后台服务管理](../apps/gateway/backend/service/manager.py)、[无窗口守护入口](../apps/gateway/backend/service/daemon.py)与[任务计划封装](../apps/gateway/backend/service/scheduler.py)），在当前登录用户会话下通过 Windows 任务计划程序（`AtLogOn` 登录触发 + 异常退出自动重试）配合 `.venv/Scripts/pythonw.exe` 无黑框常驻运行，自动补齐非交互会话下的用户工具 `PATH`（如 `fnm` 默认 Node 与 WinGet），完整保留 DLNA 组播、系统代理读取、独立 Chrome 登录弹窗与宿主机电源控制。停机时通过实例信号触发 FastAPI `lifespan` 优雅清理子进程（`TorrServer` / `FFmpeg`），复用 `apps/gateway/data/logs/sniffcast.log` 提供日志排查与实时追踪，并在 `pnpm run dev` 启动前自动检测后台端口占用并给出切换提示。其他操作系统不在此命令集支持范围内。
- **GitHub Actions CI 与扩展分发**：[CI 工作流](../.github/workflows/ci.yml) 在推送与 PR 时执行仓库全量校验、构建与扩展打包；[发布工作流](../.github/workflows/release.yml) 通过 Release Please 自动维护三包版本号并创建 GitHub Release，将 Chrome 扩展 `.zip` 与 `SHA256SUMS.txt` 上传至 Release 分发。详见[CI 与发布说明](../README.md#ci-与发布github-actions)。
