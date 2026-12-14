# SniffCast 产品决策

## YouTube 投屏

悬浮遥控器顶部显示电视上报的播放状态。标题下方显示网关的缓存量和速度。电视可能仍在缓冲，即使网关已经缓存了几分钟的视频。

- 投屏时网关立即向电视发出播放指令。HLS 分片写完即可交付，起播没有最低缓存秒数要求。单片最多等 45 秒，电视也可能自行提前断开。
- 网关按最后一次请求的分片之后连续可用的分片数估算缓存，每片按 10 秒计算。领先约 18 片后暂停预取。电视可以继续读取已缓存的分片，请求下一个未缓存的分片时恢复预取。
- 缓存速度显示最近 3 秒网关处理音视频数据的平均速率。HLS 按压缩音视频包的字节数计算，MKV 按写入预取队列的数据量计算。没有新数据时显示 0 B/s。预取暂停时保留速度并说明状态。

相关实现见[网关分片交付](../apps/gateway/backend/youtube_engine.py)、[音视频包统计](../apps/gateway/backend/youtube_packets.py)和[悬浮遥控器](../apps/extension/src/components/floating/FloatingRemote.tsx)。分片发布和包大小字段见 FFmpeg 的 [HLS](https://ffmpeg.org/ffmpeg-formats.html#hls-2) 和 [framecrc](https://ffmpeg.org/ffmpeg-formats.html#framecrc) 文档。

## 局域网网页端链接解析与投屏

局域网网页遥控台面向手机 H5 与平板，与电脑端 Chrome 扩展保持能力对齐，同时保持电脑端扩展原样不动。

网页遥控台与扩展分别构建，共用 [UI 组件和主题](../packages/ui)以及[网关客户端和类型](../packages/shared)。[本地开发](../README.md#本地开发)时可同时启动扩展、网页遥控台和网关。支持热更新的遥控台仅供本机联调，局域网设备通过网关访问构建版。

- **输入优先与紧凑遥控**：顶部以胶囊展示当前投屏设备，点击按需打开设备切换、联调测试、解码能力、播放历史与设置弹窗；首屏聚焦万能链接解析框与资源卡片。发起投屏或存在活跃播放时，手机端弹出可收起为底部迷你胶囊的紧凑小遥控器，平板端采用左右双栏固定停靠。
- **网关分级解析与安全边界**：先按链接类型分流（YouTube 走 `/api/youtube/inspect` 与多画质/SponsorBlock 投屏，磁力链接直接提取并支持选集与字幕策略，普通网页由网关按需拉起无头 Chrome 嗅探有效视频流与磁力，过滤 `< 30s` 贴片广告与 `< 1 MB` 小文件）。默认拦截本机与内网管理地址（SSRF 防护），并在对外快照中脱敏 `Cookie` 请求头、仅在网关私有映射中用于反代。
- **独立目录持久化登录**：网关使用独立 Chrome 用户目录持久化网站登录态，日常无窗口静默解析；遇需登录站点时按需在网关电脑弹出纯净可见 Chrome 窗口完成扫码或密码登录，关闭后保存会话并同步导出 Cookie 供后续网页与 YouTube 解析复用，不在手机端流化远程桌面。

相关实现见[网页遥控台](../apps/remote/src/RemoteApp.tsx)、[网关嗅探调度](../apps/gateway/backend/sniff/manager.py)与[持久化登录管理](../apps/gateway/backend/sniff/providers/auth.py)。
