# SniffCast 嗅投

把网页里的视频投到局域网内的智能电视 / DLNA 设备上。浏览器扩展与局域网网页遥控台均支持网页视频流（含 blob / HLS）、YouTube 页面和磁力链接解析投屏；本地网关负责无头 Chrome 嗅探、持久化登录态复用、解析与反代加速，再通过 DLNA 推送给智能电视。

## 技术栈

| 模块 | 技术 |
|---|---|
| 浏览器扩展 `apps/extension` | WXT（Chrome MV3）、React 19 + React Compiler、shadcn/ui、Tailwind CSS v4、Zustand |
| 网页遥控台 `apps/extension/src/remote` | Vite 单独构建，产物输出到 `apps/gateway/backend/static/` |
| 共享包 `packages/shared` | TypeScript：网关 API 客户端、类型、解析器、常量 |
| 本地网关 `apps/gateway` | Python 3.13、FastAPI + Uvicorn、httpx、Playwright、async-upnp-client、yt-dlp、FFmpeg、TorrServer |
| 工具链 | pnpm workspace、ESLint、TypeScript、uv、Ruff、Mypy、`unittest`、`node --test` |

## 目录结构

```text
.
├── apps/
│   ├── extension/            # 浏览器扩展 (@sniffcast/extension)
│   │   ├── src/
│   │   │   ├── entrypoints/  # background / content / popup / sidepanel
│   │   │   ├── components/   # 扩展 UI；components/ui 为 shadcn 组件
│   │   │   ├── lib/          # 嗅探、后台任务、内容脚本逻辑
│   │   │   ├── store/        # Zustand 状态与动作
│   │   │   ├── remote/       # 局域网网页遥控台（vite.remote.config.ts）
│   │   │   └── styles/       # globals.css：全仓唯一的样式源文件
│   │   └── tests/            # node --test 单测
│   └── gateway/              # 本地网关 (@sniffcast/gateway)
│       ├── backend/          # FastAPI 应用，入口 backend.main:app
│       │   └── static/       # 网页遥控台构建产物（已加入 .gitignore）
│       ├── bin/              # TorrServer.exe（下载得到，已加入 .gitignore）
│       ├── data/             # 运行时配置、缓存、日志（已加入 .gitignore）
│       ├── scripts/          # 电视探测、TorrServer 下载脚本
│       └── tests/            # unittest 单测
├── packages/shared/          # 共享 TS 包 (@sniffcast/shared)
├── docs/                     # 产品决策与进行中的工作文档
└── AGENTS.md                 # 仓库规范与核心约束
```

## 环境要求

- Node.js 24+（`node --test` 直接加载 `.ts` 源码）与 pnpm 12（见 `packageManager`）
- [uv](https://docs.astral.sh/uv/)（Python 版本见 `apps/gateway/.python-version`）
- `PATH` 中有 FFmpeg（YouTube 混流 / HLS 切片、磁力字幕处理）
- 磁力播放需要 TorrServer：`pnpm --filter @sniffcast/gateway download:torrserver`

## 常用命令

```bash
pnpm install              # 安装前端依赖
pnpm run setup:gateway    # uv sync 安装网关依赖

pnpm run dev              # 同时启动扩展 (WXT) 与网关 (uvicorn --reload)
pnpm run dev:ext          # 只启动扩展
pnpm run dev:gateway      # 只启动网关，端口 8000
pnpm run start            # 以生产模式启动网关
pnpm run probe:tv         # 探测局域网 DLNA 电视及其解码能力

pnpm run check            # eslint + ruff + tsc + mypy + 网关 unittest + 扩展 node --test
pnpm run build            # 构建扩展 .output/chrome-mv3 与网页遥控台 backend/static
pnpm run zip:ext          # 打包扩展
```

网关启动后，在同一局域网的手机、平板或电脑上访问 `http://<网关局域网 IP>:8000/` 打开网页遥控台，可直接粘贴网页、YouTube 或磁力链接进行解析、点选投屏与遥控，并可按需在网关电脑弹出独立 Chrome 窗口完成网站登录复用。全新检出后需要先运行 `pnpm run build`，生成遥控台页面。

## 开发约定

提交前必须通过 `pnpm run check` 和 `pnpm run build`。单文件行数上限、样式规范、Shadow DOM 规则以及流媒体核心约束见 [AGENTS.md](AGENTS.md)。
