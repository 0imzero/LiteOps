# LiteOps

[English](./README_EN.md) | **简体中文**

[![Version](https://img.shields.io/badge/version-1.0.0-blue.svg)](./CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg)](#技术底座)

面向低配 Linux VPS（1C512M / 1C1G / 2C2G）的轻量级运维控制台。

后端只用 Python 3 标准库，前端只用原生 HTML/CSS/JS，不依赖 Docker、Node.js 或任何第三方运行时包。常驻进程内存约 25 MB，通过 `systemd` cgroup v2 硬限额隔离，默认只监听 `127.0.0.1`，放在你已有的 Nginx 或 Caddy HTTPS 反代后面即可使用。

> 完整交互界面可在本机直接预览（内置 RFC 5737 模拟数据，无需 Linux 服务器）：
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
- [工程细节与踩坑记录](#工程细节与踩坑记录)
- [快速部署](#快速部署)
- [配置与按需开关](#配置与按需开关)
- [更新与卸载](#更新与卸载)
- [安全模型与边界](#安全模型与边界)
- [版本规范](#版本规范)

---

## 适用场景与前置条件

很多小内存 VPS 只跑着 Nginx、几个常驻服务或者个人代理节点，装一套 Docker + Prometheus + Grafana 或传统重型面板，光监控本身就要吃掉几百兆内存。LiteOps 的目标是把日常高频运维动作收进一个几十兆内存的单进程 Web 面板里。

### 运行需要什么

| 依赖项 | 要求 | 说明 |
| --- | --- | --- |
| 操作系统 | Debian 11/12 或 Ubuntu 22.04/24.04 | 需要 `systemd` 与标准 `/proc` 文件系统 |
| Python | Python 3.10 及以上 | 仅用标准库，无需 `pip install` |
| 反向代理 | Nginx 或 Caddy（带 HTTPS） | LiteOps 默认只监听 `127.0.0.1:18443`，不直接暴露公网明文端口 |
| 可选包 | `python3-yaml` | 仅在开启 `clash_editor` 模块并需要严格 YAML 语法校验时安装 |
| 推荐配置 | 1 vCPU / 512 MB+ RAM | 实测常驻 RSS 约 25 MB |

---

## 功能一览

LiteOps 拆成 **核心通用模块** 与 **可选扩展模块**。通过 `config.json` 中的 `modules` 开关控制，`install.sh` 也会在安装时自动探测本机环境；关闭的模块在前端导航与接口层都会自动隐藏并禁用。

### 核心模块（任意 Linux VPS 通用）

- **实时遥测与历史趋势**：直接读取 `/proc` 采集 CPU（含 `steal%`、`iowait%`）、内存与 Swap、磁盘与 inode、网卡实时吞吐与折线图；内置 `systemd timer` 将指标写入本地 SQLite WAL，支持 24 小时 / 7 天趋势查看（30 天自动滚动清理）。
- **服务监控与受控操作**：查看配置清单内 `systemd` 服务状态、PID、RSS、运行时长与近期 `journalctl` 日志；支持带 30 秒冷却与并发锁的安全重启（重启 Nginx 前先执行 `nginx -t` 校验）。
- **只读文件树浏览器**：类 IDE 三栏布局（可折叠目录树 + 文件列表 + 带行号预览），支持常用目录书签、文件名过滤与排序。内置敏感路径黑名单与密钥行自动脱敏，防止通过面板误读私钥或数据库原文件。
- **主机全维度信息**：集中展示系统/内核版本、虚拟化类型、网卡/路由/DNS、常用 `sysctl` 参数、挂载点、已安装工具版本及按内存/CPU 排序的进程列表。
- **内置 Web SSH 终端**：纯标准库实现的 RFC 6455 WebSocket + PTY OpenSSH 终端，支持 `Ctrl+V` / 右键 / 按钮粘贴、自定义快捷命令与按键栏、15 分钟闲置断开和审计记录。
- **安全与审计视图**：核对关键监听端口、SSL 证书到期倒计时（自动识别 6 天短期 IP 证书）、`fail2ban` 封禁统计、近 24 小时 SSH 失败次数以及所有面板写入操作审计。
- **外观与体验**：左下角偏好设置浮层，支持深色 / 浅色 / 跟随系统、刷新间隔调节（3s / 5s / 10s / 暂停）和 IP 脱敏开关，适配移动端底栏。

### 可选模块（按需开启）

- **`xui`（3X-UI 只读流量与 IP 追踪）**：只读查询 `x-ui.db`，展示多账号月度用量、配额进度、订阅链接/二维码、入站统计；每分钟按活跃 IP 拆分流量增量并缓存 GeoIP 归属地，提供交互式环形占比图、分时段堆叠柱状图，以及跨省并发多 IP 异常识别。
- **`clash_editor`（Clash YAML 在线编辑）**：支持白名单内配置文件在线编辑、SHA256 乐观锁防覆盖、YAML 结构与 `ipv6: false` 校验、原子写入（`fsync` + `os.replace`），每次保存自动保留最近 10 份历史备份并支持一键回滚。
- **`warp`（Wireproxy / WARP 双栈监控）**：监测本地 SOCKS5 延迟、双栈 IPv4/IPv6 出口、Cloudflare Trace 节点与目标地区连通状态（如 Gemini 地区码），可挂载自定义巡检脚本查看日志并手动触发切换。

---

## 界面截图

所有截图均由 `--demo` 模式渲染，不含任何真实主机或用户数据。

| 用户流量占比、分时段堆叠图与 IP 追踪 | 只读文件树与自动密钥脱敏预览 |
| :---: | :---: |
| ![Users Analytics](./docs/screenshots/users-analytics.png) | ![Files IDE](./docs/screenshots/files-ide.png) |

| 纯标准库 WebSocket PTY SSH 终端 | 浅色主题与左下角偏好设置 |
| :---: | :---: |
| ![Web SSH](./docs/screenshots/web-ssh.png) | ![Overview Light](./docs/screenshots/overview-light.png) |

---

## 技术底座

- **后端**：Python 3 标准库（`http.server.ThreadingHTTPServer`、`sqlite3` WAL、`hashlib.scrypt`、`pty` / `termios` / `fcntl`、`select`、`gzip`）。不引入 Flask、FastAPI、psutil 或任何第三方 wheel。
- **前端**：原生 HTML / CSS / ES6 JS，无构建流程、无外部 CDN 请求、全部静态资源开启内存 gzip 缓存与 ETag。
  - `charts.js`：1:1 容器实测宽度 SVG 图表（面积折线图、多用户堆叠柱状图、带原位选中状态更新的环形图）。
  - `term.js`：轻量 VT100 / ANSI 终端渲染器（支持 256 色、备用屏幕、剪贴板粘贴与自适应行列数）。
  - `qr.js`：内嵌 Reed-Solomon 编码的离线 SVG 二维码生成器。
- **数据存储**：单文件 SQLite（WAL 模式，`/var/lib/liteops/ops.db`），存放 30 天滚动指标、GeoIP 缓存、IP 流量事件与操作审计日志。

---

## 工程细节与踩坑记录

下面这些细节都是在真实 1C1G Debian 12 VPS 上长期运行后打磨出来的：

1. **零 fork `/proc` 扫描 + 批量 `systemctl show`**
   每几秒轮询如果反复 `subprocess.run(["ps", ...])` 或逐个调用 `systemctl`，在 1C1G 机器上会造成明显抖动。`collectors/services.py` 直接读取 `/proc/<pid>/{stat,status,cmdline}` 汇总进程内存与运行时长，再通过单次 `systemctl show unit1 unit2 ...` 批量取状态。
2. **cgroup v2 `MemoryHigh` 计数与提权边界**
   Linux cgroup v2 会把文件页缓存和子进程内存一起算进 `MemoryCurrent`。如果把 `MemoryHigh` 压得太死（例如 48M），触发 `sudo` 或 SQLite 读盘时会被内核严重限速。`deploy/liteops.service` 默认给到 `MemoryHigh=110M` / `MemoryMax=140M` / `MemorySwapMax=0`，既留足页缓存余量，又绝不把小内存机器拖入 Swap。同时显式保持 `NoNewPrivileges=no`，避免隐式安全指令破坏 `sudo` 的 setuid 位；安装脚本也会检查 `/etc/hosts` 是否包含本机主机名，防止 `sudo` 每次执行都卡在 DNS 查询上。
3. **PTY Web SSH 的控制终端 (`TIOCSCTTY`) 与正常关闭握手**
   在 `pty.openpty()` 里直接传 `start_new_session=True` 启动 `/usr/bin/ssh` 会导致 OpenSSH 无法打开 `/dev/tty` 弹出密码提示。`actions/ssh_ws.py` 通过 `preexec_fn` 显式调用 `os.setsid()` 和 `fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)` 绑定控制终端，并在收到 WebSocket Close 帧时回发状态码 `1000`（Normal Closure），消除断开时的误报。
4. **HTTP/1.1 Keep-Alive 请求体对齐**
   标准库 `ThreadingHTTPServer` 启用 HTTP/1.1 长连接时，如果某个 POST 接口在未读完请求体时直接返回 401/403 或 200，残留在缓冲区里的 `{}` 会污染同一条 TCP 连接上的下一个请求。`server.py` 在所有 `>= 400` 响应中强制 `Connection: close`，并对无参数 POST 统一排空小请求体。
5. **Nginx `limit_req_zone` 加载顺序**
   `deploy/nginx-rate-limit.conf.example` 建议命名为 `00-liteops-rate-limit.conf`，确保按字母顺序早于引用 `zone=liteops_login` 的站点配置被加载。
6. **短期 IP 证书与双栈 WARP 探测**
   Let's Encrypt IP 证书有效期只有 6 天，固定按 14 天告警会一直亮黄灯；`helper.py` 会按证书总生命周期自动分流（总时长 `<= 10` 天时在 `< 48h` 预警，常规证书 `< 14` 天预警）。WARP IPv4 出口则通过 `https://1.1.1.1/cdn-cgi/trace` 单独探测，避免双栈 Wireproxy 只返回 IPv6 地址。

---

## 快速部署

### 1. 克隆并执行交互式安装

```bash
git clone https://github.com/0imzero/LiteOps.git
cd LiteOps
sudo bash scripts/install.sh
```

安装脚本会完成以下操作：
- 检查 Debian/Ubuntu、`systemd` 与 Python 3.10+
- 检查 `/etc/hosts` 主机名解析
- 自动探测本机是否已安装 `3X-UI` / `Wireproxy`
- 交互式设置访问子路径（默认 `admin`）、本地端口（默认 `18443`）与管理员密码（`scrypt` 加盐存储）
- 创建非特权系统用户 `liteops`，安装代码至 `/opt/liteops`，生成 `/etc/liteops/config.json`（`0640 root:liteops`）
- 锁定 `helper.py` 为 `root:root 0755`，写入受限 `/etc/sudoers.d/liteops` 并用 `visudo -cf` 校验
- 安装并启动 `liteops.service` 与 `liteops-sampler.timer`

### 2. 配置反向代理（Nginx 或 Caddy）

LiteOps 只监听 `127.0.0.1:18443`，请通过 HTTPS 反代对外暴露。

**Nginx 示例**：
```bash
sudo cp deploy/nginx-rate-limit.conf.example /etc/nginx/conf.d/00-liteops-rate-limit.conf
# 将 deploy/nginx-location.conf.example 中的 location 段加入你现有的 HTTPS server {} 块
sudo nginx -t && sudo systemctl reload nginx
```

**Caddy 示例**：参考 [`deploy/caddy.example`](./deploy/caddy.example)。

---

## 配置与按需开关

主配置文件位于 `/etc/liteops/config.json`，完整字段说明见 [`config.example.json`](./config.example.json)。升级时只需保留自己改过的字段，未写字段会自动回退到内置默认值。

例如，如果你只是在一台纯 Web / 应用 VPS 上使用，只需保持扩展模块关闭：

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

# 卸载（不会改动宿主机的 Nginx、Caddy、3X-UI 或 Wireproxy）
sudo bash scripts/uninstall.sh
```

---

## 安全模型与边界

更多细节见 [`SECURITY.md`](./SECURITY.md)。部署前请了解以下设计边界：

- **最小权限分离**：Web 进程以无 shell 的 `liteops` 用户运行；所有特权读/写动作都收敛到 `root:root 0755` 的 [`liteops/helper.py`](./liteops/helper.py)，只能执行固定子命令并读取 `/etc/liteops/config.json` 中的白名单，不接收任意 shell 命令。
- **Web SSH 认证机制**：Web SSH 以 `liteops` 用户调用本机 `/usr/bin/ssh`，由系统 `sshd` 原生鉴权；不在面板内保存 SSH 密码或私钥，不绕过 `fail2ban`。
- **认证与防爆破**：单管理员密码使用 `hashlib.scrypt` 加盐哈希；`HttpOnly + SameSite=Strict + Secure` Cookie、独立 CSRF Token、Origin 校验；单 IP 连续 5 次失败自动锁定 15 分钟。
- **文件浏览红线**：内置不可绕过的拒绝列表，禁止读取 `/etc/shadow`、SSH 私钥、TLS 私钥、数据库原文件及 `/etc/liteops/config.json`，并自动对 `PrivateKey` / `Password` / `Token` 等配置行做脱敏处理。
- **不适用场景**：LiteOps 是面向单机管理员的轻量工具，不提供多租户权限体系，也不建议直接裸奔 HTTP 暴露公网。

---

## 版本规范

本项目遵循 [Semantic Versioning 2.0.0](https://semver.org/)，版本号维护在 [`VERSION`](./VERSION) 与 [`CHANGELOG.md`](./CHANGELOG.md) 中：

- **`MAJOR`（如 `2.0.0`）**：配置文件结构、SQLite 表结构或 API 发生不兼容变更。
- **`MINOR`（如 `1.1.0`）**：向下兼容的新增功能、可选模块扩展或界面能力增强。
- **`PATCH`（如 `1.0.1`）**：安全修复、Bug 修复与兼容性调整。

## 开发与测试

```bash
# 运行单元测试与端到端测试
python3 -m unittest discover -s tests -v

# 运行隐私与敏感信息扫描
python3 scripts/privacy_check.py
```

## License

[MIT License](./LICENSE)
