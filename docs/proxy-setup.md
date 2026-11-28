# 代理节点与 WARP 解锁配置指南（3X-UI + Clash + Wireproxy）

LiteOps 核心功能可运行在任意 Linux VPS 上；如果你在服务器部署了 **3X-UI**、**Clash 远程订阅** 或 **Wireproxy (Cloudflare WARP)**，可以通过 `/etc/liteops/config.json` 开启对应的三个代理运维模块。

---

## 1. 需要提前准备什么？

- **3X-UI**（用于 `xui` 模块）：LiteOps 以只读方式读取 `/etc/x-ui/x-ui.db`，不修改 3X-UI 数据库。
- **Clash 订阅文件**（用于 `clash_editor` 模块）：托管在 Nginx / Caddy 下的 `clash.yaml` 文件。
- **Wireproxy WARP 本地侧车**（用于 `warp` 模块）：监听在本地回环（如 `127.0.0.1:40000`）的 WireGuard SOCKS5 代理，只接管需要解锁的 AI / 流媒体分流，不接管全局路由。

运行 `scripts/install.sh` 时，脚本会自动探测 `/etc/x-ui/x-ui.db` 与 `/etc/wireguard/proxy.conf` 并询问是否开启。

---

## 2. 推荐架构：Clash 分流 + Wireproxy 双栈解锁 Google / Gemini

许多日本及海外廉价 VPS 使用的是广播 IP，经常被 Google 定位库误判为中国地区（俗称“送中”），导致打开 Gemini 或 Google AI Studio 时直接报错不支持所在地区。通过本地 Wireproxy 套一层 Cloudflare WARP，把 AI 相关域名单独分流出去即可绕开 IP 送中问题；同时由于部分 WARP 共享 IPv4 段同样容易被误判，而 WARP IPv6 出口通常更干净，推荐采用**客户端禁 IPv6 + 服务端 WARP 保持双栈**的分流方式：

```text
[Clash 客户端：Rule 模式 + 全局 ipv6: false]
   ├─► 国内域名/IP (geosite:cn / geoip:cn) ──► DIRECT（直连）
   ├─► 常规海外流量 ──► 3X-UI 入站 (Reality / Hysteria2) ──► VPS 原生 IP 出站
   └─► AI / 解锁域名 (Gemini / Google APIs / OpenAI / Claude)
         └─► 3X-UI 路由规则 ──► Wireproxy 本地 SOCKS5 (127.0.0.1:40000)
                                  └─► Cloudflare WARP 双栈出口（优先干净 IPv6）
```

LiteOps 在这套架构里负责：
1. **Clash 配置安全维护**：`clash_editor` 保存前自动校验 YAML 语法与 `ipv6: false`，防止误删导致客户端本地 IPv6 泄漏，并自动留存最近 10 份历史备份。
2. **WARP 双栈与地区监控**：`warp` 模块持续核对 `proxy.conf` 双栈配置、本地 SOCKS5 延迟、IPv4/IPv6 双出口和 Gemini 地区码；如挂载了自定义巡检切换脚本，可直接在面板查看日志并手动触发换节点。
3. **多用户流量与防共享审计**：`xui` 模块每分钟采样 3X-UI 活跃 IP 与流量增量，补齐 3X-UI 原生无法按 IP 归属统计流量和识别跨省并发共享的缺口。

---

## 3. `/etc/liteops/config.json` 示例

按你的实际路径修改以下段落后重启 `systemctl restart liteops` 即可生效：

```json
{
  "site_title": "My Proxy Ops",
  "modules": {
    "services": true,
    "files": true,
    "web_ssh": true,
    "xui": true,
    "clash_editor": true,
    "warp": true
  },
  "xui": {
    "db_path": "/etc/x-ui/x-ui.db",
    "panel_url": "https://ops.example.com:27437/your-panel-path",
    "sync_script": "/usr/local/bin/sync-sub-info.sh",
    "user_aliases": {
      "alice": "主账号",
      "bob": "朋友节点-1"
    },
    "sub_urls": {
      "alice": "https://ops.example.com:8443/sub/alice/clash.yaml",
      "bob": "https://ops.example.com:8443/sub/bob/clash.yaml"
    },
    "sub_info_files": {
      "alice": "/etc/nginx/conf.d/sub_info_alice.inc",
      "bob": "/etc/nginx/conf.d/sub_info_bob.inc"
    },
    "fallback_totals": {
      "alice": 536870912000,
      "bob": 107374182400
    },
    "default_reset_day": 1
  },
  "clash_editor": {
    "backup_dir": "/var/lib/liteops/backups/clash",
    "require_ipv6_false": true,
    "profiles": [
      { "id": "alice", "label": "主账号 (alice)", "path": "/var/www/sub/alice/clash.yaml" },
      { "id": "bob", "label": "朋友节点-1 (bob)", "path": "/var/www/sub/bob/clash.yaml" }
    ]
  },
  "warp": {
    "service_name": "wireproxy",
    "proxy_conf": "/etc/wireguard/proxy.conf",
    "socks_addr": "127.0.0.1:40000",
    "watchdog_script": "/usr/local/bin/warp-gemini-watchdog.py",
    "watchdog_log": "/var/log/warp-gemini-watchdog.log",
    "probe_gemini": true
  },
  "security": {
    "cert_path": "/etc/ssl/certs/fullchain.pem",
    "watch_ports": [
      { "port": 443, "proto": "tcp", "role": "VLESS Reality", "note": "主力入站" },
      { "port": 34567, "proto": "udp", "role": "Hysteria2", "note": "备用入站" },
      { "port": 8443, "proto": "tcp", "role": "Nginx HTTPS / LiteOps", "note": "订阅与控制台" },
      { "port": 40000, "proto": "tcp", "role": "Wireproxy SOCKS5", "note": "仅 127.0.0.1" },
      { "port": 18443, "proto": "tcp", "role": "LiteOps Backend", "note": "仅 127.0.0.1" },
      { "port": 22, "proto": "tcp", "role": "OpenSSH", "note": "远程管理" }
    ]
  }
}
```

### 字段说明

- `xui.sync_script` 与 `warp.watchdog_script` 为可选字段；留空时面板会自动隐藏对应的「同步订阅」/「切换节点」按钮，仅展示只读状态。
- `clash_editor.require_ipv6_false` 设为 `false` 可关闭保存时的 `ipv6: false` 强制校验。
- `warp.probe_gemini` 设为 `false` 可仅监控 WARP 双栈出口与延迟，不探测 Gemini 地区码。

---

## 4. 配套自动化脚本与模板（`extras/`）

仓库的 [`extras/`](../extras/) 目录内置了完整开箱即用的代理运维配套脚本与脱敏配置模板，均**默认关闭 / 按需启用**，不会给不使用 WARP 或 3X-UI 的普通 VPS 增加任何后台负担：

| 文件 | 作用 | 安装位置 |
| --- | --- | --- |
| [`extras/warp-gemini-watchdog.py`](../extras/warp-gemini-watchdog.py) | **WARP Gemini 自动防送中自愈看门狗**：定时经本地 Wireproxy 探测 Gemini 地区码；被判 `CHN`/`HKG` 等受限地区或超时后自动轮换 WARP Endpoint 并重启 `wireproxy`，始终保留 IPv6 双栈，全部失败时回滚原配置 | `/usr/local/bin/warp-gemini-watchdog.py` (`0755`) |
| [`extras/cron-warp-gemini-watchdog`](../extras/cron-warp-gemini-watchdog) | 每 5 分钟运行一次 WARP 看门狗的 cron 配置 | `/etc/cron.d/warp-gemini-watchdog` (`0644`) |
| [`extras/sync-sub-info.sh`](../extras/sync-sub-info.sh) | **3X-UI 订阅流量响应头同步脚本**：拉取 3X-UI 原生订阅的 `Subscription-Userinfo` 写入 Nginx `.inc`，让魔改后的静态 `clash.yaml` 在客户端依然实时显示流量与重置日 | `/usr/local/bin/sync-sub-info.sh` (`0755`) |
| [`extras/sub-sync.conf.example`](../extras/sub-sync.conf.example) | 供 `sync-sub-info.sh` 读取的多账号订阅映射配置示例 | `/etc/liteops/sub-sync.conf` (`0640`) |
| [`extras/cron-sync-sub-info`](../extras/cron-sync-sub-info) | 每 5 分钟同步一次订阅流量头的 cron 配置 | `/etc/cron.d/sync-sub-info` (`0644`) |
| [`extras/nginx-sub.conf.example`](../extras/nginx-sub.conf.example) | Nginx 8443 端口托管多用户 Clash 订阅 + 挂载 LiteOps `/admin/` 示例 | `/etc/nginx/conf.d/sub.conf` |
| [`extras/xray-warp-routing.json.example`](../extras/xray-warp-routing.json.example) | 3X-UI / Xray 出站与路由规则片段：把 Gemini / Google AI / OpenAI / Claude 流量转入本地 Wireproxy (`127.0.0.1:40000`) | 合并至 3X-UI 面板 Xray 模板 |
| [`extras/clash.yaml.example`](../extras/clash.yaml.example) | 带 `ipv6: false` 防泄漏和国内外分流的 Clash / Mihomo 订阅示例 | `/var/www/sub/<user>/clash.yaml` |

### 4.1 单独启用 WARP Gemini 自愈看门狗

> **建议何时开启？** 如果你的节点（常见于日本、香港、新加坡广播 IP 或部分低价 VPS）通过 WARP 出口访问 Gemini 仍偶发“送中”（被判 `CHN` / `HKG`），推荐开启；如果节点原生 IP 本身就能稳定直连 Gemini，或服务器未装 Wireproxy，保持关闭即可。

```bash
sudo cp extras/warp-gemini-watchdog.py /usr/local/bin/warp-gemini-watchdog.py
sudo chmod 0755 /usr/local/bin/warp-gemini-watchdog.py
sudo cp extras/cron-warp-gemini-watchdog /etc/cron.d/warp-gemini-watchdog
sudo chmod 0644 /etc/cron.d/warp-gemini-watchdog

# 先做一次只读探测验证（不改配置）
sudo python3 /usr/local/bin/warp-gemini-watchdog.py --dry-run
```

脚本支持通过命令行参数或环境变量（`WARP_PROXY_CONF`、`WARP_SOCKS_ADDR`、`WARP_ENDPOINTS`、`WARP_BLOCKED_REGIONS`）覆盖默认路径与 Endpoint 列表；在 `/etc/liteops/config.json` 中配置 `warp.watchdog_script` 后，即可在 LiteOps 的「WARP 解锁」页查看日志并手动一键触发自愈。

### 4.2 单独启用 3X-UI 订阅流量头同步

```bash
sudo cp extras/sync-sub-info.sh /usr/local/bin/sync-sub-info.sh
sudo chmod 0755 /usr/local/bin/sync-sub-info.sh
sudo cp extras/sub-sync.conf.example /etc/liteops/sub-sync.conf
sudo chmod 0640 /etc/liteops/sub-sync.conf
# 编辑 /etc/liteops/sub-sync.conf 填入你的 3X-UI 原生订阅 URL 与对应 .inc 路径
sudo cp extras/cron-sync-sub-info /etc/cron.d/sync-sub-info
sudo chmod 0644 /etc/cron.d/sync-sub-info

# 手动测试一次
sudo /usr/local/bin/sync-sub-info.sh
```
