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
