# SniffCast 嗅投 · 局域网 HTTPS 与手机/平板 PWA 安装指南

本指南介绍如何为家庭局域网内的 SniffCast 嗅投配置**免手动装根证书、全自动续签**的正式 HTTPS 域名，并把遥控台以原生 App 形态安装到 iPad、iPhone、Android 平板与手机上。

> **工作原理（域名内网 A 记录 + DNS-01 自动签发）**  
> 只需一个普通域名，将子域名（如 `cast.yourdomain.com`）的 `A` 记录直接指向家庭内网主机 IP（如 `192.168.31.100`），再通过 DNS API 完成 Let's Encrypt 的 **DNS-01** 验证。  
> **无需公网 IP、无需端口转发、不暴露家庭服务到公网**，移动/联通/电信 CGNAT 大内网宽带同样可用，且全屋设备无需逐台安装自签名证书。

---

## 第一步：在路由器为宿主机绑定静态局域网 IP

确保运行 SniffCast 网关（NAS / 迷你主机 / Windows 电脑）的局域网 IP 不会在重启后漂移：

1. 登录家用路由器后台（通常为 `192.168.31.1`、`192.168.1.1` 或 `192.168.50.1`）。
2. 进入 **DHCP 静态地址分配 / 静态 IP 绑定** 页面。
3. 为 SniffCast 宿主机绑定一个固定内网地址（下文以 `192.168.31.100` 为例）。

---

## 第二步：添加域名 A 记录（指向内网 IP）

登录你的域名解析商（京东云 DNS / Cloudflare / 阿里云 DNS / 腾讯云 DNSPod 等），新增一条 `A` 记录：

| 类型 | 主机记录 | 记录值（指向） | 代理状态（仅 Cloudflare） |
| --- | --- | --- | --- |
| `A` | `cast` | `192.168.31.100` | **仅 DNS（关闭小黄云）** |

完成后，`cast.yourdomain.com` 就会在全屋设备解析到 `192.168.31.100`。

### 常见网络注意事项

- **无需公网 IP / 端口转发**：内网 A 记录只在接入同一家庭局域网的设备上可连通，外部互联网无法访问该内网地址。
- **代理 / TUN 客户端绕过**：如果手机、平板或电脑开启了代理工具（含 TUN 虚拟网卡模式），请将 `cast.yourdomain.com`（或 `192.168.0.0/16`）加入**直连 / 绕过规则**，避免局域网请求被发往远端代理节点。
- **路由器 DNS 重绑定保护**：少数路由器（如 OpenWrt、华硕梅林等）默认拦截解析为私网 IP 的公网域名。如 `nslookup cast.yourdomain.com` 返回空记录，请在路由器 DNS 设置中为 `cast.yourdomain.com` 添加重绑定白名单，或直接在路由器自定义 Hosts。

---

## 第三步：启用自动 HTTPS（按你的 DNS 服务商任选其一）

`docker-compose.https.yml` 同时内置了两条零痛点自动续签路线，无需额外管理面板、也无需挂载特权 `docker.sock`：

- **路线 A（内置 `acme-https` 容器 + Caddy）**：开箱支持 **京东云 DNS（`dns_jd`）** 以及 `acme.sh` 支持的 150+ 家 DNS 服务商。首次启动自动申请证书，每 60 天自动续签并通过 Docker 内网 API 无缝热重载 Caddy。
- **路线 B（Caddy 原生 DNS-01 插件）**：适合解析托管在 **Cloudflare / 阿里云 DNS / 腾讯云 DNS** 的域名，由 Caddy 单容器直接完成签发与续签（此时 `acme-https` 会自动静默待机）。如果域名在阿里云注册、但解析目前在京东云，也可选择切回阿里云 DNS 或直接使用路线 A。
- **路线 C（挂载已有证书）**：如果你已在 NAS 上使用 **Lucky** 等工具管理证书，直接挂载证书目录即可。

---

### 方案 A：Docker Compose 一键部署（NAS / Linux 宿主机推荐）

在仓库根目录复制 `.env.example` 为 `.env`（如已有 `.env` 直接追加即可），按下面对应场景填写配置。

#### 场景 1：京东云 DNS（零手工全自动签发与续签，推荐）

前往京东云控制台创建 AccessKey 并授予云解析（CloudDNS）权限，只需 3 步：

1. 在 `.env` 中填入域名与京东云凭据：

```env
SNIFFCAST_HTTPS_DOMAIN=cast.yourdomain.com
SNIFFCAST_HTTPS_PORT=443
SNIFFCAST_HTTP_REDIRECT_PORT=80
SNIFFCAST_CADDY_DNS_MODULE=none
SNIFFCAST_DNS_PROVIDER=certfile
SNIFFCAST_CERTS_DIR=./data/certs
SNIFFCAST_ACME_DNS_PLUGIN=dns_jd
SNIFFCAST_ACME_EMAIL=your-email@example.com
JD_ACCESS_KEY_ID=你的_京东云_AccessKey_ID
JD_ACCESS_KEY_SECRET=你的_京东云_AccessKey_Secret
JD_REGION=cn-north-1
```

2. 一键启动主服务与自动 HTTPS 服务（无需任何手工 `docker exec`）：

```bash
docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
```

3. 首次启动会自动通过 `dns_jd` 申请 Let's Encrypt 证书（约 30~90 秒，期间 `caddy-https` 会自动等待证书就绪），随后自动进入后台定时续签并支持无停机热重载。查看日志确认就绪：

```bash
docker compose -f docker-compose.yml -f docker-compose.https.yml logs -f acme-https caddy-https
```

> **其他 `acme.sh` DNS 服务商**：只需将 `SNIFFCAST_ACME_DNS_PLUGIN` 改为对应插件名（如 `dns_huaweicloud`、`dns_baidu` 等），并在 `.env` 中补充该插件所需的 API 环境变量，同样零手工全自动运行。

> **Windows Docker Desktop 单文件快捷方式**：本仓库已内置面向 Windows 的全套编排文件 `docker-compose.win.yml`（内含 `gateway`、`web`、`acme-https`、`caddy-https` 并默认采用端口映射、`gateway:8000` 内网互联、京东云 `dns_jd` 与免编译 Caddy `SNIFFCAST_CADDY_TARGET=runtime-none`）。在 `.env` 只需填写 `SNIFFCAST_LAN_IP`、`SNIFFCAST_HTTPS_DOMAIN`、`JD_ACCESS_KEY_ID`、`JD_ACCESS_KEY_SECRET` 即可一键启动：
> ```bash
> docker compose -f docker-compose.win.yml up -d --build
> ```
> 若要在 `docker-compose.win.yml` 中改用下方的 Cloudflare / 阿里云 / 腾讯云 Caddy 原生插件，请在 `.env` 追加 `SNIFFCAST_CADDY_TARGET=runtime`（启用 `xcaddy` 构建阶段）并设置 `SNIFFCAST_ACME_DNS_PLUGIN=none`（或留空）。

#### 场景 2：Cloudflare（Caddy 原生 DNS-01）

前往 Cloudflare 控制台创建 **自定义 API Token**，授予目标域名 `Zone → DNS → Edit` 权限：

```env
SNIFFCAST_HTTPS_DOMAIN=cast.yourdomain.com
SNIFFCAST_HTTPS_PORT=443
SNIFFCAST_HTTP_REDIRECT_PORT=80
SNIFFCAST_CADDY_DNS_MODULE=github.com/caddy-dns/cloudflare
SNIFFCAST_DNS_PROVIDER=cloudflare
SNIFFCAST_DNS_API_TOKEN=你的_Cloudflare_API_Token
```

#### 场景 3：阿里云 DNS（Caddy 原生 DNS-01）

在阿里云 RAM 控制台创建子用户并授予 `AliyunDNSFullAccess`（或限定单域名解析权限），获取 AccessKey：

```env
SNIFFCAST_HTTPS_DOMAIN=cast.yourdomain.com
SNIFFCAST_HTTPS_PORT=443
SNIFFCAST_HTTP_REDIRECT_PORT=80
SNIFFCAST_CADDY_DNS_MODULE=github.com/caddy-dns/alidns
SNIFFCAST_DNS_PROVIDER=alidns
SNIFFCAST_DNS_API_ID=你的_AccessKey_ID
SNIFFCAST_DNS_API_SECRET=你的_AccessKey_Secret
```

#### 场景 4：腾讯云 DNS / DNSPod（Caddy 原生 DNS-01）

在腾讯云访问管理（CAM）创建子账号并授予 DNS 解析权限，获取 `SecretId` 与 `SecretKey`：

```env
SNIFFCAST_HTTPS_DOMAIN=cast.yourdomain.com
SNIFFCAST_HTTPS_PORT=443
SNIFFCAST_HTTP_REDIRECT_PORT=80
SNIFFCAST_CADDY_DNS_MODULE=github.com/caddy-dns/tencentcloud
SNIFFCAST_DNS_PROVIDER=tencentcloud
SNIFFCAST_DNS_API_ID=你的_SecretId
SNIFFCAST_DNS_API_SECRET=你的_SecretKey
```

> 如需使用旧版 DNSPod API Token（格式为 `ID,Token`），可将模块改为 `github.com/caddy-dns/dnspod`、`SNIFFCAST_DNS_PROVIDER=dnspod`，并将完整 `ID,Token` 填入 `SNIFFCAST_DNS_API_TOKEN`。

#### 场景 5：挂载已有外部证书（如 NAS 上的 Lucky）

将 `SNIFFCAST_ACME_DNS_PLUGIN` 留空（`SNIFFCAST_ACME_DNS_PLUGIN=`）或设为 `none` 以停用内置 `acme-https`，直接指向 Lucky 导出的证书目录与文件名：

```env
SNIFFCAST_HTTPS_DOMAIN=cast.yourdomain.com
SNIFFCAST_HTTPS_PORT=443
SNIFFCAST_HTTP_REDIRECT_PORT=80
SNIFFCAST_CADDY_DNS_MODULE=none
SNIFFCAST_DNS_PROVIDER=certfile
SNIFFCAST_ACME_DNS_PLUGIN=
SNIFFCAST_CERTS_DIR=/path/to/lucky/certs
SNIFFCAST_TLS_CERT_FILE=/certs/fullchain.pem
SNIFFCAST_TLS_KEY_FILE=/certs/privkey.pem
```

#### 启动与端口说明（场景 2~5）

```bash
docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.https.yml logs -f caddy-https
```

> **端口冲突提示**：如果 NAS 宿主机已占用 `80` 或 `443` 端口，可在 `.env` 将 `SNIFFCAST_HTTPS_PORT` 改为 `8443`、`SNIFFCAST_HTTP_REDIRECT_PORT` 改为 `8081`，随后通过 `https://cast.yourdomain.com:8443` 访问。

---

### 方案 B：Windows / 本机直接运行（非 Docker，3 行配置）

如果你直接在 Windows 电脑上运行 SniffCast 网关（已执行 `pnpm run build` 后启动网关监听 `127.0.0.1:8000`，或使用 `pnpm dev`）：

1. 前往 [Caddy 官方下载页](https://caddyserver.com/download) 下载单文件 `caddy.exe`（自动 DNS-01 模式请勾选对应插件如 `caddy-dns/cloudflare`、`caddy-dns/alidns` 或 `caddy-dns/tencentcloud`；挂载已有证书文件则直接下载标准版即可）。
2. 在同目录新建 `Caddyfile`：

**自动 DNS-01（以 Cloudflare 为例；阿里云/腾讯云可参考 `docker/Caddyfile.https`）：**

```caddyfile
cast.yourdomain.com {
	tls {
		dns cloudflare {env.SNIFFCAST_DNS_API_TOKEN}
		resolvers 1.1.1.1 223.5.5.5
	}
	reverse_proxy 127.0.0.1:8000 {
		flush_interval -1
	}
}
```

**或直接挂载外部证书（如 `acme.sh` / Lucky 导出的证书）：**

```caddyfile
cast.yourdomain.com {
	tls ./certs/fullchain.pem ./certs/privkey.pem
	reverse_proxy 127.0.0.1:8000 {
		flush_interval -1
	}
}
```

3. 在 PowerShell 中启动（并在 Windows 防火墙允许专有网络入站 TCP `443`）：

```powershell
# 自动 DNS-01 模式先设置对应凭据变量；挂载证书模式可直接运行第二行
$env:SNIFFCAST_DNS_API_TOKEN = "你的_Cloudflare_API_Token"
.\caddy.exe run --config Caddyfile
```

> 若在 `pnpm dev` 开发模式下使用，请将上方 `127.0.0.1:8000` 替换为 Vite 终端输出的实际地址（如 `127.0.0.1:5173`）。

---

## 第四步：在手机和平板上安装为独立应用（PWA）

### iPad / iPhone（Safari）

1. 使用 **Safari** 打开 `https://cast.yourdomain.com`。
2. 点击浏览器底部（iPad 为右上角）的 **分享** 按钮，选择 **添加到主屏幕**，点击 **添加**。
3. 从主屏幕图标启动，即可获得无地址栏、适配全面屏安全区的全屏遥控台体验。

#### iOS 快捷指令：一键分享链接直达投屏

iOS Safari 暂不支持网页 `share_target`，可通过系统自带「快捷指令」实现同样的系统分享菜单一键投屏：

1. 打开 **快捷指令** App，点击右上角 **+** 新建，命名为「发送到 SniffCast 嗅投」。
2. 点击底部/顶部信息图标，开启 **在共享表单中显示**，接收类型保留 **URL** 与 **文本**。
3. 添加第 1 个动作：**URL 编码**，输入选择 **快捷指令输入**。
4. 添加第 2 个动作：**打开 URL**，地址填写：
   `https://cast.yourdomain.com/?url=` 后紧接插入上一步变量 **URL 编码后的文本**。
5. 保存后，在任意视频 App 或浏览器点击「分享」→「发送到 SniffCast 嗅投」，即可自动拉起遥控台并填充链接准备投屏到智能电视。

### Android 平板 / 手机（Chrome / Edge）

1. 使用 **Chrome** 或 **Edge** 打开 `https://cast.yourdomain.com`。
2. 点击遥控台顶部的 **安装应用** 按钮（或浏览器菜单中的 **安装应用 / 添加到主屏幕**），系统会自动生成独立的 WebAPK 应用图标。
3. **系统分享菜单直达**：安装完成后，在视频 App 或浏览器中点击 **分享** → 直接选择 **SniffCast 嗅投**，系统会自动打开遥控台并带入分享的链接或标题，一键解析投屏到智能电视。

---

## 第五步：普通 HTTP 模式说明（不配域名也能直接用）

如果你暂时没有域名，依然可以直接通过 `http://<宿主机局域网IP>:8080`（或网关默认 `8000` 端口）使用 SniffCast 嗅投，所有核心投屏功能开箱即用，且在普通 HTTP 环境下不会出现报错或冗余弹窗：

| 功能项 | 普通 HTTP 模式 | 局域网 HTTPS 模式（PWA 完整模式） |
| --- | --- | --- |
| 局域网智能电视自动发现与播放控制 | 支持 | 支持 |
| 片源发现、链接嗅探、磁力与 YouTube 投屏 | 支持 | 支持 |
| WebSocket 实时状态同步与息屏唤醒自动重连 | 支持 | 支持 |
| 手机 / 平板自适应遥控界面与主屏幕书签 | 支持 | 支持 |
| Service Worker 静态外壳秒开与断网友好提示 | 自动降级跳过 | 支持 |
| Android WebAPK 原生安装与系统分享菜单直达 | 仅快捷方式 | 支持 |
| 一键读取剪贴板链接 | 需手动粘贴 | 支持 |
| 遥控期间屏幕常亮（Screen Wake Lock） | 自动隐藏 | 支持 |
| 按键触觉震动反馈（部分移动端浏览器） | 自动跳过 | 支持 |
