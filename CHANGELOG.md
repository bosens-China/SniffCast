# Changelog

## [0.1.8](https://github.com/bosens-China/SniffCast/compare/v0.1.7...v0.1.8) (2026-12-30)


### 新功能

* **extension:** 支持打开静默扫描、全源续播并修复安全与竞态缺陷 ([6b32a71](https://github.com/bosens-China/SniffCast/commit/6b32a716985ed0ead5c4e6046ae5c47cecca41ca))
* **gateway:** 支持设备自动快探与 WS 同步，加固来源校验与代理配置 ([50119c8](https://github.com/bosens-China/SniffCast/commit/50119c8d63ec36ea8f35c34ac1372726cca3316f))
* **remote:** 支持打开静默扫描、无缝续投并优化 WS 重连退避 ([e1e23be](https://github.com/bosens-China/SniffCast/commit/e1e23be8c1d4ca5698f211a0ad308c78690f548d))
* **shared:** 沉淀设备扫描、历史续播与媒体工具子路径 ([090ed6b](https://github.com/bosens-China/SniffCast/commit/090ed6be512b7544b9b48edb2cdf843bc1d53596))


### 问题修复

* **gateway:** 加固反代与 YouTube 安全边界并优化上传转码并发 ([9349f68](https://github.com/bosens-China/SniffCast/commit/9349f681451f25d4941b1043132ddfb8fd101599))

## [0.1.7](https://github.com/bosens-China/SniffCast/compare/v0.1.6...v0.1.7) (2026-12-22)


### 新功能

* **catalog:** 扩展首页榜单至 6 个并支持详情单源/聚合解析模式 ([6bc905c](https://github.com/bosens-China/SniffCast/commit/6bc905ca7773eceb95967774b53d2420f249a984))
* **playback:** 支持全源历史断点续播与起播保护窗口 ([058f5af](https://github.com/bosens-China/SniffCast/commit/058f5af535d1b9a88782e6ec130b66f8b62518d2))
* **remote:** 统一 SegmentedTabs、YouTube 详情页、极简卡片与全源续播 ([0260cf5](https://github.com/bosens-China/SniffCast/commit/0260cf5f7cf5c7cb516d482cd53f0e88108384fa))


### 问题修复

* **gateway:** 剥离伪装图片头的 HLS MPEG-TS 分片并保持 Range 对齐 ([768477a](https://github.com/bosens-China/SniffCast/commit/768477aaf65be2a76570ec33e25528d6c7b15751))
* **gateway:** 将 Windows 计划任务优先级调整为 Normal ([4647a75](https://github.com/bosens-China/SniffCast/commit/4647a75a4f141dd6280f6bb1149ae06d5acada55))
* **gateway:** 避免冷启动视频页误判需要登录并延长 blob 探测窗口 ([8e34b9c](https://github.com/bosens-China/SniffCast/commit/8e34b9c994c89be555e0242df5796cc21492aaa1))

## [0.1.6](https://github.com/bosens-China/SniffCast/compare/v0.1.5...v0.1.6) (2026-12-21)


### 新功能

* **gateway:** 新增片源域名连通性并发探测接口与单元测试 ([1b4cc66](https://github.com/bosens-China/SniffCast/commit/1b4cc66b77f260a3ed3d3b7e3bb2163f61c41659))
* **remote:** 打开 H5 自动检测片源域名连通性并弱化不可达搜索源 ([d32ec39](https://github.com/bosens-China/SniffCast/commit/d32ec39e40662e468e935a4375a67c98d79a4239))
* **shared:** 新增片源域名连通性检测类型与客户端接口 ([2fe445d](https://github.com/bosens-China/SniffCast/commit/2fe445de2efd7cf73fc17a28d623b9cf10eb7504))


### 问题修复

* **gateway:** 为磁力解析与投屏超时及异常补充告警日志 ([3a7bf2d](https://github.com/bosens-China/SniffCast/commit/3a7bf2d2090e8b4711d420223afaf890ad0a3beb))

## [0.1.5](https://github.com/bosens-China/SniffCast/compare/v0.1.4...v0.1.5) (2026-12-20)


### 新功能

* **gateway:** 新增本地投屏、静默自动连播、搜索历史与按集保留观看历史 ([9485155](https://github.com/bosens-China/SniffCast/commit/94851552688e9e0cba7f64a5a7e921e4eb876d76))
* **remote:** 重构触控优先与 PC 解耦交互、接入真路由保活与本地投屏 ([a258ed5](https://github.com/bosens-China/SniffCast/commit/a258ed53f1c9ed424057be7d744ee85e86931fa4))
* **shared:** 扩展本地投屏、自动连播与搜索历史类型及网关客户端接口 ([c0434ca](https://github.com/bosens-China/SniffCast/commit/c0434ca737b22386767403b30aa58f93669dbcc4))


### 问题修复

* **gateway:** 修复 Linux 下 mypy 对 daemon.py 平台分支 ignore 的误报 ([5255384](https://github.com/bosens-China/SniffCast/commit/5255384f579f1bbcb91cd6eb800ce7a7e59662c2))


### 文档更新

* 同步本地投屏、真路由保活、统一卡片与按集历史规范文档 ([c8ffc5d](https://github.com/bosens-China/SniffCast/commit/c8ffc5d47d879def964664dc7bb1a211308d96e4))

## [0.1.4](https://github.com/bosens-China/SniffCast/compare/v0.1.3...v0.1.4) (2026-12-20)


### 新功能

* **gateway:** 新增 Windows 本地后台常驻、开机自恢复与日志管理服务 ([85d4fca](https://github.com/bosens-China/SniffCast/commit/85d4fcaa392848f3c7d2eabb0d8d024cff3eea9e))


### 文档更新

* 补充 Windows 后台常驻与开机自恢复说明及产品决策 ([0428a7b](https://github.com/bosens-China/SniffCast/commit/0428a7bbb86224f02c3a3035ce0f316187a8cd3e))

## [0.1.3](https://github.com/bosens-China/SniffCast/compare/v0.1.2...v0.1.3) (2026-12-19)


### 文档更新

* 移除 Docker 与局域网 HTTPS 部署说明并同步本机运行文档 ([7d30bec](https://github.com/bosens-China/SniffCast/commit/7d30becbf21e9ea36f9f74ac9c51e39044a7a9c9))

## [0.1.2](https://github.com/bosens-China/SniffCast/compare/v0.1.1...v0.1.2) (2026-12-19)


### 新功能

* **catalog:** 支持 YouTube 扁平搜索、详情简介与分季选集解析及多端观看标记 ([152d18f](https://github.com/bosens-China/SniffCast/commit/152d18f7d9647d6f64a1b13b5f6499ed73ece51f))
* **remote:** 升级三源搜索视图与按内容类型重构详情页及选集观看标记 ([db51551](https://github.com/bosens-China/SniffCast/commit/db515516a33155e392227be3995216f083d2abf2))
* **shared:** 扩展三源搜索、剧集选集与观看标记类型及网关客户端接口 ([6186705](https://github.com/bosens-China/SniffCast/commit/6186705b6763ce668bb38ef0fe0c7e4d5d148ca7))


### 文档更新

* 更新三源聚合检索与按类型详情页产品决策 ([0c0666e](https://github.com/bosens-China/SniffCast/commit/0c0666e6cdf2ba464515267c132e9c4157c30130))

## [0.1.1](https://github.com/bosens-China/SniffCast/compare/v0.1.0...v0.1.1) (2026-12-18)


### 新功能

* **catalog:** 将豆瓣高分与近期热播每页条数提升至 50 并避免降级半页落盘缓存 ([ddee68e](https://github.com/bosens-China/SniffCast/commit/ddee68e5eb754ec5060616c13bea32500dd93de3))
* **catalog:** 榜单接口返回 total_pages 并支持海报墙页码分页 ([0c5a607](https://github.com/bosens-China/SniffCast/commit/0c5a607140dca09c1d5f8d5fa1845d4c670d56d8))
* **docker:** 新增局域网自动 HTTPS 与 Windows 单文件 Compose 编排并修复构建忽略规则 ([5b5e44c](https://github.com/bosens-China/SniffCast/commit/5b5e44cce8e2d33af06e50899d585bd0c8e0c663))
* **gateway:** add Playwright webpage sniffer, persistent Chrome auth, and HLS inspect failover ([c9e48b3](https://github.com/bosens-China/SniffCast/commit/c9e48b34a1045528ca632f2aa9eac07179a8da00))
* **gateway:** 托管 PWA Service Worker 与图标静态资源并补充路径安全测试 ([5320379](https://github.com/bosens-China/SniffCast/commit/53203792c74a2659aa7c340d159d0c6bfd8ffa26))
* **gateway:** 支持投屏历史封面持久化与网页/YouTube 封面自动提取 ([11afbc9](https://github.com/bosens-China/SniffCast/commit/11afbc90fe7c2355bdde989c867801e17bc48aae))
* **gateway:** 支持跨平台按需安装 TorrServer 与实时进度反馈 ([258d76a](https://github.com/bosens-China/SniffCast/commit/258d76ad82d4d345d14f24e8603b0851c3e6c82f))
* **gateway:** 新增 4k影视与磁力熊双源搜索、榜单缓存及安全海报反代 ([76b4020](https://github.com/bosens-China/SniffCast/commit/76b402066fd5b62201f98b4a882675c1f1904141))
* **gateway:** 新增跨平台电脑电源控制接口与可取消倒计时调度 ([795837c](https://github.com/bosens-China/SniffCast/commit/795837cfc1d2c6119b26199975f0726e6c5125d8))
* **gateway:** 移除前端 /static 前缀并在开发模式重定向根路径至 Vite ([ee7191f](https://github.com/bosens-China/SniffCast/commit/ee7191fafc3c3c8433c1af287230c347e3ae32fa))
* initial SniffCast monorepo with multi-tab DLNA casting and quality checks ([a06ebe8](https://github.com/bosens-China/SniffCast/commit/a06ebe829857b0e923af0d9d42cc96769447403b))
* **remote:** upgrade LAN web remote with webpage sniffer, Chrome login assist, and compact player ([598287a](https://github.com/bosens-China/SniffCast/commit/598287a31611ca20710d4a8b896593fac8a324cb))
* **remote:** 升级 H5 历史记录封面卡片并支持网关就绪自动重试加载 ([fd8ec07](https://github.com/bosens-China/SniffCast/commit/fd8ec0735be2eb9d1f3fdcf6c03057c56970b12e))
* **remote:** 升级 H5 首屏海报墙、双源搜索与 TorrServer 一键初始化 ([9bba5ce](https://github.com/bosens-China/SniffCast/commit/9bba5cef813e10b4d9ca54fc75b71487ba7fa28c))
* **remote:** 升级 PWA 资产、Service Worker、渐进式 Hooks 与息屏唤醒同步 ([506eb87](https://github.com/bosens-China/SniffCast/commit/506eb879306e342a07fa0d3f4c4e62ca21c8baab))
* **remote:** 新增固定平板专注遥控模式、安全区适配与 PWA 状态交互 ([c186c42](https://github.com/bosens-China/SniffCast/commit/c186c4247f2f5c958bead36664f93d2d12fb4a1d))
* **remote:** 网页遥控台支持远程关机/休眠、二次确认与倒计时取消 ([30f29a9](https://github.com/bosens-China/SniffCast/commit/30f29a92360baf81745cb501ac5c2d28b6fa6dd0))
* **shared:** add webpage sniff job and persistent browser auth client contracts ([bd46790](https://github.com/bosens-China/SniffCast/commit/bd46790601b739cf5027b821005403c5dfc6257f))
* **ui:** 新增 Sheet 抽屉组件并支持 Input 透传 ref ([439a273](https://github.com/bosens-China/SniffCast/commit/439a273884717c06ae448dbffcf3a4712aea29fd))


### 问题修复

* **ci:** 放宽 Playwright E2E 轮询超时并加速多架构 Docker 前端构建 ([c6283af](https://github.com/bosens-China/SniffCast/commit/c6283af4e053817497f0ddd84ed1cfe24e6f0062))
* **ci:** 补充 Docker 运行时 libatomic1 依赖并允许上传隐藏目录扩展包 ([3ce7a56](https://github.com/bosens-China/SniffCast/commit/3ce7a56bbc46f85fb8fef578a7370df8f15cdc91))
* **gateway:** 修正 dev_server 在 Windows 热重载子进程中的模块路径 ([8c53bc8](https://github.com/bosens-China/SniffCast/commit/8c53bc8a3865cb5546c18928ac170cbe62b2d75d))
* **remote:** 修复移动端主屏底部安全区遮挡分页并优化翻页自动回顶 ([66d79b8](https://github.com/bosens-China/SniffCast/commit/66d79b863098abd2c3cd1b5b35b4e0ce7f69045d))


### 代码重构

* **extension:** 移除模拟预览模式并迁移旧设置 ([3f133d5](https://github.com/bosens-China/SniffCast/commit/3f133d5a954c86b8d7d6db1072d001a02d358f26))
* **gateway:** 开发模式改为纯 API 网关并移除硬编码 Vite 端口 ([993e210](https://github.com/bosens-China/SniffCast/commit/993e2105aca3f8acec2a43eed6e067178ac411bd))
* **remote:** 升级全宽响应式大屏布局并改为全端底部遥控条 ([0362409](https://github.com/bosens-China/SniffCast/commit/0362409d22f72c0c824f0940fc2a0c84fa4ba4a7))
* **remote:** 重构三端响应式工作台布局与抽屉式设备管理 ([e38fc45](https://github.com/bosens-China/SniffCast/commit/e38fc457dc9b9fbb4e334873ee5378d00ca3c01e))
* standardize monorepo structure, deduplicate core logic, and modernize remote & streaming ([4f74e0c](https://github.com/bosens-China/SniffCast/commit/4f74e0c8acacdcf083d99702c550b1e9eeb9a7ae))
* **web:** 拆分 H5 与共享 UI 包，支持根目录同时启动三端 ([d00400c](https://github.com/bosens-China/SniffCast/commit/d00400c841e5d58d66cb11dd30c963ec4a1202d1))
* 统一扩展与网关运行时版本号单一数据源 ([7cbeddc](https://github.com/bosens-China/SniffCast/commit/7cbeddc108fa45c86ecfc99a6ba03eb277136cbd))


### 文档更新

* update README and PRD for LAN web sniffing and persistent browser login ([7141dfa](https://github.com/bosens-China/SniffCast/commit/7141dfa84eedf719dfc50fc0f44e4747db71dcc2))
* 修改 README.md 文件 ([1709136](https://github.com/bosens-China/SniffCast/commit/17091362f9084166e013fad71f6ab9cc79f7f3a5))
* 收口产品 PRD 并补充 Docker 部署与 CI 发布说明 ([f8501a6](https://github.com/bosens-China/SniffCast/commit/f8501a649df5522a1326df280d986c0be0caf1f0))
* 新增局域网 PWA 安装与自动 HTTPS 部署指南 ([632e527](https://github.com/bosens-China/SniffCast/commit/632e5270d2d708dcf23e0c0ea12d5971385a17a9))
* 更新 H5 大屏布局与根路径路由配置说明 ([4ff97eb](https://github.com/bosens-China/SniffCast/commit/4ff97eb8083f967e9f915d27a5f8714f8113a3d7))
* 更新 Nginx 反代编排与纯 API 开发模式说明 ([1e06998](https://github.com/bosens-China/SniffCast/commit/1e06998691e35ad662fe760b3ae851acf3c9e13f))
* 更新 README 与产品 PRD 记录 H5 影视发现和按需安装策略 ([ab0be2a](https://github.com/bosens-China/SniffCast/commit/ab0be2a40cfc377924bd1977054301ec41caa19c))
* 更新三端流媒体工作台布局与抽屉式设备管理 PRD 说明 ([2755486](https://github.com/bosens-China/SniffCast/commit/2755486b4198b50f160a339967f03c545dfb3442))
* 精简 README，补充投屏海报和首次使用步骤 ([58eafd8](https://github.com/bosens-China/SniffCast/commit/58eafd8fd383d6dd83952207b6d2e1486e4d79f0))
* 补充电脑电源控制功能与 PRD 说明 ([fde87aa](https://github.com/bosens-China/SniffCast/commit/fde87aa1dce2241333d79bdfe3e58745561bbd69))
