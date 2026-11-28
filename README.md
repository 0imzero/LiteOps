# LiteOps

[English](./README_EN.md) | **简体中文**

[![Version](https://img.shields.io/badge/version-1.3.2-blue.svg)](./CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg)](#技术底座)

面向低配自建代理 VPS（1C512M / 1C1G / 2C2G）的轻量级运维控制台，围绕 **3X-UI 多用户流量审计、Clash 订阅在线维护、Wireproxy WARP 解锁 Google / Gemini** 补齐高频运维能力，也可作为纯 Linux VPS 监控与 Web SSH 面板独立使用。

后端只用 Python 3 标准库，前端只用原生 HTML/CSS/JS，不依赖 Docker、Node.js 或第三方运行时包。常驻进程内存约 20–25 MB，通过 `systemd` cgroup v2 限额隔离，默认只监听 `127.0.0.1`。

> 本机可直接启动演示模式预览界面（不依赖 Linux 环境）：
> ```bash
> git clone https://github.com/0imzero/LiteOps.git
> cd LiteOps
> python3 -m liteops.server --demo
> # 浏览器打开 http://127.0.0.1:18443/ ，默认演示密码：demo
> ```

![LiteOps Overview Dark](./docs/screenshots/overview-dark.png)

---

## 目录

- [适用场景与前置条件](#适用场景与前置条件)
- [功能一览](#功能一览)
- [界面截图](#界面截图)
- [技术底座](#技术底座)
- [快速部署](#快速部署)
- [配置与按需开关](#配置与按需开关)
- [更新与卸载](#更新与卸载)
- [安全模型与边界](#安全模型与边界)
- [版本规范](#版本规范)

---

## 适用场景与前置条件

在 1C1G 代理落地机上同时运行 `3X-UI`、`Xray`、`Wireproxy` 和 `Nginx` 后，剩余内存非常有限，而 3X-UI 本身缺少**按 IP 归属查流量**、**Clash 订阅在线编辑与回滚**、**WARP 双栈解锁状态巡检**以及**轻量文件树与 Web SSH**。LiteOps 把这些能力合并进一个 ~20 MB 内存的单进程控制台。

### 需要提前装 3X-UI 吗？

- **如果用来管理代理节点（推荐完整形态）**：需要提前安装 **3X-UI**（以及可选的 **Wireproxy WARP** 本地 SOCKS5 侧车）。安装脚本会自动探测 `/etc/x-ui/x-ui.db` 与 `/etc/wireguard/proxy.conf` 并开启对应模块，详细配置见 [`docs/proxy-setup.md`](./docs/proxy-setup.md)。
- **如果只当普通 Linux 服务器面板**：**不需要**安装 3X-UI。关闭代理扩展模块后，界面自动隐藏相关导航，保留实时监控、服务管理、只读文件树、Web SSH 与安全审计。

### 运行环境要求

| 依赖项 | 要求 | 说明 |
| --- | --- | --- |
| 操作系统 | Debian 11/12 或 Ubuntu 22.04/24.04 | 需要 `systemd` 与标准 `/proc` 文件系统 |
| Python | Python 3.10 及以上 | 仅用标准库，无需 `pip install` |
| 代理组件（按需） | 3X-UI / Wireproxy | 开启 `xui`、`clash_editor`、`warp` 模块时需要 |
| 访问方式 | SSH 隧道、Caddy 或 Nginx | 默认监听 `127.0.0.1:18443`，可走 SSH 隧道或 HTTPS 反代（域名 / IP 证书） |
| 可选包 | `python3-yaml` | 仅在开启 `clash_editor` 严格 YAML 校验时安装 |
| 推荐配置 | 1 vCPU / 512 MB+ RAM | 实测常驻 RSS 约 20–25 MB |

---

## 功能一览

### 代理运维套件（3X-UI + Clash + WARP 解锁）

- **3X-UI 多用户流量与防共享（`xui`）**：只读查询 `x-ui.db`，展示多账号月度用量、配额进度、订阅链接与离线二维码、入站节点统计；每分钟按活跃 IP 拆分流量增量并缓存 GeoIP 归属地，提供交互式环形占比图、分时段堆叠柱状图，以及跨省并发多 IP 异常识别。配套提供 [`extras/sync-sub-info.sh`](./extras/sync-sub-info.sh) 将 3X-UI 流量响应头定时同步到 Nginx 静态 Clash 订阅。
- **Clash 订阅在线编辑与回滚（`clash_editor`）**：在线维护托管的 `clash.yaml`，保存前校验 SHA256（防并发覆盖）、YAML 语法以及 `ipv6: false` 规则（防止客户端本地 IPv6 泄漏影响分流解锁），原子写入并自动保留最近 10 份备份供一键回滚。配套提供 [`extras/clash.yaml.example`](./extras/clash.yaml.example) 与 [`extras/nginx-sub.conf.example`](./extras/nginx-sub.conf.example)。
- **WARP 双栈监控与 Gemini 自动防送中自愈（`warp`）**：许多日本/亚太低价 VPS 的广播 IP 容易被 Google 误判为中国地区（即“送中”），导致 Gemini 等服务提示地区不支持。常见做法是通过本地 Wireproxy 套一层 Cloudflare WARP 专门接管 AI 域名分流（参考 [`extras/xray-warp-routing.json.example`](./extras/xray-warp-routing.json.example)）。本模块实时监测本地 SOCKS5 延迟、IPv4/IPv6 双栈出口、Cloudflare Trace 节点与 Gemini 地区码；并内置可选的 [`extras/warp-gemini-watchdog.py`](./extras/warp-gemini-watchdog.py) 自愈看门狗（默认关闭、按需启用，每 5 分钟巡检并在被送中时自动轮换 WARP Endpoint、保留 IPv6 双栈且失败自动回滚）。

### 核心 Linux 运维模块（任意 VPS 通用）

- **实时遥测与历史趋势**：直读 `/proc` 采集 CPU（含 `steal%`、`iowait%`）、内存与 Swap、磁盘与 inode、网卡实时速率与折线图；内置 `systemd timer` 写入本地 SQLite WAL，支持 24 小时 / 7 天趋势（30 天自动滚动）。
- **服务监控与受控重启**：查看配置清单内 `systemd` 服务状态、PID、RSS、运行时长与近期 `journalctl` 日志；支持带 30 秒冷却与并发锁的安全重启（重启 Nginx 前先执行 `nginx -t`）。
- **只读文件树浏览器**：类 IDE 三栏布局（可折叠目录树 + 文件列表 + 带行号预览），内置敏感文件黑名单与密钥行自动脱敏。
- **主机全维度信息**：展示系统/内核、网卡/路由/DNS、`sysctl`、挂载点、已安装组件版本及可搜索/排序的进程表。
- **内置 Web SSH 终端**：纯标准库 RFC 6455 WebSocket + PTY OpenSSH 终端，支持深色/浅色主题自适应、`Ctrl+V` / 右键 / 按钮粘贴、浏览器本地记住密码（登录验证通过后生效、不上传服务端）、自定义快捷命令管理（支持新增/编辑/删除与自动回车选项）、15 分钟闲置断开和审计记录。
- **安全与审计视图**：核对关键监听端口、SSL 证书到期倒计时（兼容 6 天短期 IP 证书）、`fail2ban` 封禁统计、近 24 小时 SSH 失败次数以及所有面板写入操作审计。

---

## 界面截图

| 用户流量占比、分时段堆叠图与 IP 追踪 | 只读文件树与自动密钥脱敏预览 |
| :---: | :---: |
| ![Users Analytics](./docs/screenshots/users-analytics.png) | ![Files IDE](./docs/screenshots/files-ide.png) |

| 纯标准库 WebSocket PTY SSH 终端 | 浅色主题与左下角偏好设置 |
| :---: | :---: |
| ![Web SSH](./docs/screenshots/web-ssh.png) | ![Overview Light](./docs/screenshots/overview-light.png) |

---

## 技术底座

- **后端**：Python 3 标准库（`ThreadingHTTPServer`、`sqlite3` WAL、`hashlib.scrypt`、`pty`/`termios`、`select`、`gzip`），零第三方包依赖。直接读取 `/proc` 配合单次批量 `systemctl show` 降低轮询开销，并通过 `systemd` cgroup v2（`MemoryHigh=110M` / `MemoryMax=140M` / `MemorySwapMax=0`）限制资源上限。
- **前端**：原生 HTML / CSS / ES6 JS，无构建流程、无外部 CDN 请求，静态资源启用内存 gzip 缓存与 ETag。
  - `charts.js`：按容器宽度 1:1 渲染的交互式 SVG 图表（折线图、多用户堆叠柱状图、环形占比图）。
  - `term.js`：跟随浅色/深色主题的轻量 VT100 / ANSI 终端（支持 256 色、备用屏幕、剪贴板粘贴与自适应行列数）。
  - `qr.js`：内置 Reed-Solomon 编码的离线 SVG 二维码生成。
- **数据存储**：单文件 SQLite（WAL 模式，`/var/lib/liteops/ops.db`），存放 30 天滚动指标、GeoIP 缓存、IP 流量事件与操作审计。

---

## 快速部署

### 1. 在 VPS 上安装

```bash
# 方式 1：已安装 git
git clone https://github.com/0imzero/LiteOps.git
cd LiteOps
sudo bash scripts/install.sh

# 方式 2：精简系统未安装 git 时，直接拉取 Release 压缩包
mkdir -p LiteOps && curl -fsSL https://github.com/0imzero/LiteOps/archive/refs/tags/v1.3.2.tar.gz | tar -xz --strip-components=1 -C LiteOps
cd LiteOps && sudo bash scripts/install.sh
```

安装脚本会完成以下操作：
- 检查 Debian/Ubuntu、`systemd` 与 Python 3.10+
- 检查 `/etc/hosts` 主机名解析
- 自动探测本机是否已安装 `3X-UI` / `Wireproxy`
- 交互式设置访问子路径（默认 `admin`）、本地端口（默认 `18443`）与管理员密码（`scrypt` 加盐存储）
- 创建非特权系统用户 `liteops`，安装代码至 `/opt/liteops`，生成 `/etc/liteops/config.json`（`0640 root:liteops`）
- 锁定 `helper.py` 为 `root:root 0755`，写入受限 `/etc/sudoers.d/liteops` 并用 `visudo -cf` 校验
- 安装并启动 `liteops.service` 与 `liteops-sampler.timer`

### 2. 访问控制台（三选一）

LiteOps 默认监听服务器本机 `127.0.0.1:18443`，按你的网络条件任选一种接入方式：

**方式 A：SSH 隧道直连（最快，无需域名和反代）**

适合刚装完就想查看服务器，或者不想对外开放任何公网端口的场景。在**自己电脑**终端运行安装结束时打印的转发命令：

```bash
ssh -N -L 18443:127.0.0.1:18443 root@你的服务器IP
```

随后在浏览器打开 `http://127.0.0.1:18443/` 登录即可。

**方式 B：独立域名 + Caddy（自动签发 HTTPS 证书）**

适合有域名、希望直接通过公网链接访问的场景。参考 [`deploy/caddy.example`](./deploy/caddy.example) 将域名写入 `/etc/caddy/Caddyfile`，完成后访问 `https://你的域名/admin/`。

**方式 C：挂载到已有 Nginx HTTPS 站点（支持域名证书或纯 IPv4 证书）**

适合服务器上已经跑着 Nginx HTTPS 服务（无论绑定域名还是纯数字 IPv4 证书）的场景：

```bash
sudo cp deploy/nginx-rate-limit.conf.example /etc/nginx/conf.d/00-liteops-rate-limit.conf
# 将 deploy/nginx-location.conf.example 中的 location 段加入现有的 HTTPS server {} 块
sudo nginx -t && sudo systemctl reload nginx
```

完成后访问 `https://<域名或IP>:<端口>/admin/`。

---

## 配置与按需开关

主配置文件位于 `/etc/liteops/config.json`，完整字段见 [`config.example.json`](./config.example.json)，代理套件完整配置示例见 [`docs/proxy-setup.md`](./docs/proxy-setup.md)。升级时只需保留自己改过的字段，未写字段会自动回退到内置默认值。

例如，作为纯 Linux VPS 面板使用时只需关闭代理扩展模块：

```json
{
  "site_title": "My VPS",
  "modules": {
    "services": true,
    "files": true,
    "web_ssh": true,
    "xui": false,
    "clash_editor": false,
    "warp": false
  }
}
```

修改配置后重启服务生效：

```bash
sudo systemctl restart liteops
```

---

## 更新与卸载

```bash
# 更新（保留 /etc/liteops/config.json 与 /var/lib/liteops/ops.db）
cd LiteOps && git pull && sudo bash scripts/update.sh

# 卸载（仅移除 LiteOps 自身文件与服务，反代配置需手动清理）
sudo bash scripts/uninstall.sh
```

---

## 安全模型与边界

完整说明见 [`SECURITY.md`](./SECURITY.md)，核心设计如下：

- **最小权限分离**：Web 进程以无 shell 的 `liteops` 用户运行；所有特权读/写动作收敛到 `root:root 0755` 的 [`liteops/helper.py`](./liteops/helper.py)，只执行固定子命令并读取 `/etc/liteops/config.json` 中的白名单。
- **Web SSH 认证机制**：Web SSH 以 `liteops` 用户调用本机 `/usr/bin/ssh`，由系统 `sshd` 原生鉴权，面板内不保存 SSH 密码或私钥。
- **认证与防爆破**：管理员密码使用 `hashlib.scrypt` 加盐哈希；`HttpOnly + SameSite=Strict + Secure` Cookie（SSH 隧道回环直连自动适配）、独立 CSRF Token、Origin 校验；单 IP 连续 5 次失败锁定 15 分钟。
- **文件浏览限制**：拒绝读取 `/etc/shadow`、SSH 私钥、TLS 私钥、数据库原文件及 `/etc/liteops/config.json`，并对 `PrivateKey` / `Password` / `Token` 等配置行自动脱敏。
- **适用边界**：面向单机管理员使用，不提供多租户权限体系，需配合 SSH 隧道或 HTTPS 反向代理部署。

---

## 版本规范

本项目遵循 [Semantic Versioning 2.0.0](https://semver.org/)，版本号维护在 [`VERSION`](./VERSION) 与 [`CHANGELOG.md`](./CHANGELOG.md) 中：

- **`MAJOR`（如 `2.0.0`）**：配置文件结构、SQLite 表结构或 API 发生不兼容变更。
- **`MINOR`（如 `1.1.0`）**：向下兼容的新增功能、可选模块扩展或界面能力增强。
- **`PATCH`（如 `1.0.2`）**：安全修复、Bug 修复与体验优化。

## 开发与测试

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT License](./LICENSE)
