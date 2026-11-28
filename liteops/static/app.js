(function () {
  "use strict";

  const state = {
    authenticated: false,
    csrf: "",
    version: "1.0.0",
    siteTitle: "LiteOps",
    demo: false,
    modules: { services: true, files: true, web_ssh: true, xui: false, clash_editor: false, warp: false },
    features: {},
    tab: "overview",
    serverSubtab: "files",
    pollMs: 3000,
    liveTimer: null,
    medTimer: null,
    slowTimer: null,
    jobTimer: null,
    activeJobId: null,
    netHistory: [],
    clashSha: "",
    clashProfile: "",
    clashProfilesLoaded: false,
    abuseRange: "24h",
    abuseEmail: "all",
    maskIp: false,
    lastAbuse: null,
    treeRootPath: "",
    treeCache: {},
    treeExpanded: {},
    currentDir: "",
    dirEntries: [],
    dirParent: null,
    fileSort: "name",
    selectedFilePath: "",
    previewRawText: "",
    lastProcs: [],
    procSort: "rss",
    histRange: "24h",
    ovChartMode: "cpu",
    lastHist24: null,
    lastHistFull: null,
    lastLive: null,
    lastServices: null,
    lastUsers: [],
    lastWarp: null,
    lastSec: null,
    term: null,
    sshWs: null,
    sshConnected: false,
  };

  const $ = (id) => document.getElementById(id);

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtBytes(b) {
    const n = Number(b || 0);
    if (n < 1024) return n + " B";
    if (n < 1024 ** 2) return (n / 1024).toFixed(1) + " KB";
    if (n < 1024 ** 3) return (n / 1024 ** 2).toFixed(1) + " MB";
    if (n < 1024 ** 4) return (n / 1024 ** 3).toFixed(2) + " GB";
    return (n / 1024 ** 4).toFixed(2) + " TB";
  }

  function fmtRate(bps) {
    const n = Number(bps || 0);
    if (n < 1024) return n.toFixed(0) + " B/s";
    if (n < 1024 ** 2) return (n / 1024).toFixed(1) + " KB/s";
    return (n / 1024 ** 2).toFixed(2) + " MB/s";
  }

  function fmtUptime(sec) {
    const s = Math.max(0, Number(sec || 0));
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (d > 0) return `${d}天 ${h}小时`;
    if (h > 0) return `${h}小时 ${m}分`;
    return `${m}分`;
  }

  function fmtTime(ts) {
    if (!ts) return "--";
    const d = new Date(Number(ts) * 1000);
    const p = (x) => String(x).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  function maskIpStr(ip) {
    if (!ip || ip === "unknown") return ip || "-";
    if (ip.includes(".")) {
      const p = ip.split(".");
      return p.length === 4 ? `${p[0]}.${p[1]}.*.*` : ip;
    }
    if (ip.includes(":")) return ip.split(":").slice(0, 3).join(":") + ":*";
    return ip;
  }

  function userLabelMap() {
    const m = {};
    (state.lastUsers || []).forEach((u) => {
      m[u.email] = u.label || u.email;
    });
    return m;
  }

  function setNavPill(id, text, cls) {
    const el = $(id);
    if (!el) return;
    if (!text) {
      el.className = "nav-pill";
      el.textContent = "";
      return;
    }
    el.textContent = text;
    el.className = "nav-pill show " + (cls || "ok");
  }

  function toast(msg, kind) {
    const el = $("toast");
    el.textContent = msg;
    el.className = "toast" + (kind ? " " + kind : " info");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add("hidden"), kind === "info" ? 6000 : 3200);
  }

  async function withBtnFeedback(btn, loadingMsg, doneMsgOrFn, fn) {
    if (btn) btn.disabled = true;
    if (loadingMsg) toast(loadingMsg, "info");
    try {
      const res = await fn();
      const doneMsg = typeof doneMsgOrFn === "function" ? doneMsgOrFn(res) : doneMsgOrFn;
      if (doneMsg) toast(doneMsg, "ok");
      return res;
    } catch (err) {
      toast((err && err.message) || "操作失败", "err");
      return null;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function openModal(title, bodyHtml, footHtml, wide) {
    $("modal-title").textContent = title;
    $("modal-body").innerHTML = bodyHtml;
    $("modal-card").classList.toggle("wide", !!wide);
    const f = $("modal-foot");
    if (footHtml) {
      f.innerHTML = footHtml;
      f.classList.remove("hidden");
    } else {
      f.innerHTML = "";
      f.classList.add("hidden");
    }
    $("modal-backdrop").classList.remove("hidden");
  }

  function closeModal() {
    $("modal-backdrop").classList.add("hidden");
  }

  function confirmModal(title, message, onConfirm) {
    openModal(
      title,
      `<p>${esc(message)}</p>`,
      `<button id="mc-cancel" class="btn btn-ghost btn-sm">取消</button><button id="mc-ok" class="btn btn-primary btn-sm">确认执行</button>`
    );
    $("mc-cancel").onclick = closeModal;
    $("mc-ok").onclick = () => {
      closeModal();
      onConfirm();
    };
  }

  async function api(path, opts) {
    const options = Object.assign({ credentials: "same-origin", headers: {} }, opts || {});
    if (options.method && options.method !== "GET") {
      options.headers["X-CSRF-Token"] = state.csrf;
      if (options.body && typeof options.body === "object") {
        options.headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(options.body);
      }
    }
    const resp = await fetch("./" + path.replace(/^\/+/, ""), options);
    let data = {};
    try {
      data = await resp.json();
    } catch (_) {}
    if (resp.status === 401 && !path.includes("auth/login")) {
      showLogin();
      throw new Error("会话已过期，请重新登录");
    }
    return { status: resp.status, ok: resp.ok, data };
  }

  /* Preferences & Settings Popover */
  const _sysThemeMQ = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function initTheme() {
    const savedTheme = localStorage.getItem("liteops_theme") || "system";
    const savedPoll = localStorage.getItem("liteops_poll");
    if (savedPoll !== null) state.pollMs = Number(savedPoll);
    state.maskIp = localStorage.getItem("liteops_mask_ip") === "1";
    applyTheme(savedTheme);
    if (_sysThemeMQ && _sysThemeMQ.addEventListener) {
      _sysThemeMQ.addEventListener("change", () => {
        if ((localStorage.getItem("liteops_theme") || "system") === "system") {
          applyTheme("system");
        }
      });
    }
    syncSettingsUI();
  }

  function applyTheme(mode) {
    const pref = mode === "light" || mode === "dark" || mode === "system" ? mode : "system";
    localStorage.setItem("liteops_theme", pref);
    const resolved = pref === "system" ? (_sysThemeMQ && !_sysThemeMQ.matches ? "light" : "dark") : pref;
    document.documentElement.setAttribute("data-theme", resolved);
    if (state.term && typeof state.term.refreshTheme === "function") {
      state.term.refreshTheme();
    }
    document.querySelectorAll(".sp-theme").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-theme-val") === pref);
    });
  }

  function syncSettingsUI() {
    const lbl = $("poll-label");
    const dot = $("poll-dot");
    if (lbl) lbl.textContent = state.pollMs ? `${state.pollMs / 1000}s` : "已暂停";
    if (dot) dot.className = "dot " + (state.pollMs ? "dot-ok" : "dot-warn");
    document.querySelectorAll(".sp-poll").forEach((b) => {
      b.classList.toggle("active", Number(b.getAttribute("data-poll-val")) === state.pollMs);
    });
    const sw = $("sp-ip-mask");
    if (sw) sw.setAttribute("aria-pressed", state.maskIp ? "true" : "false");
    const uBtn = $("btn-toggle-ip-mask");
    if (uBtn) uBtn.textContent = state.maskIp ? "显示完整 IP" : "IP 脱敏";
  }

  function toggleSettingsPopover(forceOpen) {
    const pop = $("settings-popover");
    const gear = $("btn-settings");
    if (!pop) return;
    const willOpen = typeof forceOpen === "boolean" ? forceOpen : pop.classList.contains("hidden");
    pop.classList.toggle("hidden", !willOpen);
    if (gear) gear.classList.toggle("open", willOpen);
    if (willOpen) syncSettingsUI();
  }

  function setPollInterval(ms, notify) {
    state.pollMs = Number(ms || 0);
    localStorage.setItem("liteops_poll", String(state.pollMs));
    syncSettingsUI();
    startPolling();
    if (notify) toast(state.pollMs ? `自动刷新已设为 ${state.pollMs / 1000}s` : "已暂停自动刷新", "ok");
  }

  function setIpMask(masked, notify) {
    state.maskIp = !!masked;
    localStorage.setItem("liteops_mask_ip", state.maskIp ? "1" : "0");
    syncSettingsUI();
    if (notify) toast(state.maskIp ? "已开启 IP 脱敏" : "已显示完整 IP", "ok");
    if (state.authenticated && state.modules.xui) {
      refreshUsers(false);
      refreshAbuseAnalytics();
    }
  }

  async function doLogout() {
    toggleSettingsPopover(false);
    toast("正在退出...", "info");
    try {
      await api("api/v1/auth/logout", { method: "POST" });
    } catch (_) {}
    showLogin();
    toast("已退出登录", "ok");
  }

  /* Site Meta & Dynamic Modules */
  function applySiteMeta(meta) {
    state.version = meta.version || "1.0.0";
    state.siteTitle = meta.site_title || "LiteOps";
    state.demo = !!meta.demo;

    document.title = state.siteTitle;
    if ($("login-title")) $("login-title").textContent = state.siteTitle;
    if ($("brand-title")) $("brand-title").textContent = state.siteTitle;
    if ($("login-foot")) $("login-foot").textContent = `LiteOps v${state.version}`;
    const verEl = $("sp-version-text") || $("sp-version");
    if (verEl) verEl.textContent = `LiteOps v${state.version}${state.demo ? " (Demo)" : ""}`;
    if ($("top-demo-badge")) $("top-demo-badge").classList.toggle("hidden", !state.demo);

    const hint = $("login-demo-hint");
    if (hint) {
      if (state.demo) {
        hint.textContent = "演示模式（模拟数据）· 管理员密码：demo";
        hint.classList.remove("hidden");
      } else {
        hint.classList.add("hidden");
      }
    }
  }

  function applyModules() {
    const mods = state.modules || {};
    document.querySelectorAll("[data-module]").forEach((el) => {
      const m = el.getAttribute("data-module");
      const enabled = !!mods[m];
      if (!el.classList.contains("tab-panel")) {
        el.classList.toggle("hidden", !enabled);
      }
    });

    const proxyGroup = $("nav-group-proxy");
    if (proxyGroup) proxyGroup.classList.toggle("hidden", !mods.xui && !mods.warp);

    const svcLbl = $("nav-svc-label");
    if (svcLbl) svcLbl.textContent = mods.clash_editor ? "服务与配置" : "服务管理";

    if (!mods.files) {
      state.serverSubtab = "sysinfo";
      document.querySelectorAll(".subtab").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-subtab") === "sysinfo");
      });
      $("sub-files").classList.add("hidden");
      $("file-quick-chips").classList.add("hidden");
      $("sub-sysinfo").classList.remove("hidden");
    }

    const hasSync = !!state.features.has_sync_script;
    if ($("ov-sync-sub")) $("ov-sync-sub").classList.toggle("hidden", !hasSync);
    if ($("btn-users-sync")) $("btn-users-sync").classList.toggle("hidden", !hasSync);

    const hasWatchdog = !!state.features.has_warp_watchdog;
    if ($("ov-warp-heal")) $("ov-warp-heal").classList.toggle("hidden", !hasWatchdog);
    if ($("btn-warp-heal")) $("btn-warp-heal").classList.toggle("hidden", !hasWatchdog);

    if (state.features.xui_panel_url) {
      $("link-xui").href = state.features.xui_panel_url;
      $("link-xui").classList.remove("hidden");
      $("sp-xui-link").href = state.features.xui_panel_url;
      $("sp-xui-link").classList.remove("hidden");
    } else {
      $("link-xui").classList.add("hidden");
      $("sp-xui-link").classList.add("hidden");
    }
  }

  /* Auth */
  function showLogin() {
    state.authenticated = false;
    toggleSettingsPopover(false);
    stopPolling();
    disconnectSsh(false);
    $("app-shell").classList.add("hidden");
    $("login-screen").classList.remove("hidden");
    $("login-password").focus();
  }

  function hydrateShellChrome() {
    // Ensure topbar host/uptime/IP and sidebar status badges are always populated even when refreshing on a sub-page
    if (state.tab !== "overview") refreshLive();
    if (state.tab !== "overview" && state.tab !== "services") refreshServices();
    if (state.modules.warp && state.tab !== "overview" && state.tab !== "warp") refreshWarp(false);
    if (state.modules.xui && state.tab !== "overview" && state.tab !== "users") refreshAbuseAnalytics();
  }

  function showApp() {
    state.authenticated = true;
    $("login-screen").classList.add("hidden");
    $("app-shell").classList.remove("hidden");
    applyModules();
    syncSettingsUI();
    routeFromHash();
    hydrateShellChrome();
    startPolling();
  }

  async function checkSession() {
    try {
      const r = await api("api/v1/auth/me");
      if (r.ok) {
        applySiteMeta(r.data);
        if (r.data.authenticated) {
          state.csrf = r.data.csrf_token || "";
          state.modules = Object.assign({}, state.modules, r.data.modules || {});
          state.features = r.data.features || {};
          showApp();
          return;
        }
      }
      showLogin();
    } catch (_) {
      showLogin();
    }
  }

  /* Navigation */
  function isTabAllowed(tab) {
    if (tab === "users") return !!state.modules.xui;
    if (tab === "warp") return !!state.modules.warp;
    if (tab === "ssh") return !!state.modules.web_ssh && state.features.allow_web_ssh !== false;
    return true;
  }

  function routeFromHash() {
    const raw = (location.hash || "#/overview").replace(/^#\/?/, "").split("?")[0];
    const valid = ["overview", "users", "warp", "services", "server", "ssh", "audit"];
    let tab = valid.includes(raw) ? raw : "overview";
    if (!isTabAllowed(tab)) tab = "overview";
    state.tab = tab;

    valid.forEach((t) => $("tab-" + t).classList.toggle("hidden", t !== tab));
    document.querySelectorAll("[data-tab]").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-tab") === tab);
    });

    if (tab === "overview") {
      refreshLive();
      refreshServices();
      if (state.modules.xui) {
        refreshUsers(false);
        refreshAbuseAnalytics();
      }
      if (state.modules.warp) refreshWarp(false);
      refreshSecurity(false);
      refreshHistory("24h", true);
    } else if (tab === "users") {
      refreshUsers(true);
      refreshAbuseAnalytics();
    } else if (tab === "warp") {
      refreshWarp(false);
      refreshWarpLogs();
    } else if (tab === "services") {
      refreshServices();
      if (state.modules.clash_editor) initClashProfiles();
    } else if (tab === "server") {
      if (state.serverSubtab === "files" && state.modules.files) initFileIde();
      else refreshServerInfo();
    } else if (tab === "ssh") {
      initSshTerminal();
    } else if (tab === "audit") {
      refreshHistory(state.histRange, false);
      refreshSecurity(false);
      refreshAudit();
    }
  }

  /* Polling with Visibility API */
  function stopPolling() {
    clearInterval(state.liveTimer);
    clearInterval(state.medTimer);
    clearInterval(state.slowTimer);
    state.liveTimer = state.medTimer = state.slowTimer = null;
  }

  function startPolling() {
    stopPolling();
    if (!state.authenticated || state.pollMs === 0 || document.visibilityState === "hidden") return;
    state.liveTimer = setInterval(() => {
      if (state.tab === "overview") refreshLive();
    }, state.pollMs);
    state.medTimer = setInterval(() => {
      if (state.tab === "overview" || state.tab === "services") refreshServices();
      if (state.modules.xui && (state.tab === "overview" || state.tab === "users")) refreshUsers(false);
    }, 15000);
    state.slowTimer = setInterval(() => {
      if (state.tab !== "overview") refreshLive();
      if (state.modules.warp && (state.tab === "overview" || state.tab === "warp")) refreshWarp(false);
      if (state.modules.xui && state.tab === "users") refreshAbuseAnalytics();
    }, 60000);
  }

  /* Global Alert Banner */
  function bindAbuseAckButtons(root) {
    if (!root) return;
    root.querySelectorAll("[data-abuse-ack]").forEach((b) => {
      b.onclick = async () => {
        const email = b.getAttribute("data-abuse-email") || "";
        const action = b.getAttribute("data-abuse-ack") || "";
        if (!email || !action) return;
        const labels = userLabelMap();
        const name = labels[email] && labels[email] !== email ? `${labels[email]} (${email})` : email;
        const msgMap = {
          ack_24h: `已核实并忽略 ${name} 的异常告警 24 小时`,
          exempt: `已将 ${name} 加入异常检测豁免名单`,
          restore: `已恢复对 ${name} 的异常检测`,
        };
        await withBtnFeedback(b, null, msgMap[action] || "已更新", async () => {
          const r = await api("api/v1/users/abuse-ack", {
            method: "POST",
            body: JSON.stringify({ email, action }),
          });
          if (!r.ok || !r.data.ok) throw new Error((r.data && r.data.error) || "操作失败");
          await refreshAbuseAnalytics();
          refreshUsers(false);
          return r.data;
        });
      };
    });
  }

  function renderGlobalAlerts() {
    const items = [];
    if (state.lastLive && Array.isArray(state.lastLive.alerts)) {
      state.lastLive.alerts.forEach((a) => items.push(a));
    }
    if (state.lastServices && Array.isArray(state.lastServices.services)) {
      state.lastServices.services.forEach((s) => {
        if (s.installed && !s.active) {
          items.push({ level: "critical", message: `服务 ${s.name} 当前异常 (${s.state})` });
        }
      });
    }
    if (state.modules.warp && state.lastWarp) {
      if (!state.lastWarp.iron_rule_1_ok) {
        items.push({ level: "critical", message: "WARP 双栈 IPv6 出口异常，请检查 Wireproxy 状态" });
      } else if (state.lastWarp.probe_gemini && !state.lastWarp.gemini_ok && state.lastWarp.gemini_cc) {
        items.push({ level: "critical", message: `WARP 出口地区异常 (${state.lastWarp.gemini_cc})，可尝试切换节点` });
      }
    }
    if (state.lastSec && state.lastSec.cert && state.lastSec.cert.configured && state.lastSec.cert.warn) {
      const c = state.lastSec.cert;
      items.push({ level: "warn", message: `SSL 证书即将到期（剩余 ${c.hours_left} 小时 / ${c.days_left} 天）` });
    }
    if (state.modules.xui && state.lastAbuse && Array.isArray(state.lastAbuse.abuse_summary)) {
      const labels = userLabelMap();
      state.lastAbuse.abuse_summary.forEach((u) => {
        if (u.risk_level === "high") {
          const tag = labels[u.email] && labels[u.email] !== u.email ? `${labels[u.email]} / ${u.email}` : u.email;
          items.push({
            level: "critical",
            kind: "abuse",
            email: u.email,
            message: `账号异常 [${tag}]：${(u.reasons || []).join("；")}`,
          });
        }
      });
    }
    const bar = $("alert-bar");
    if (!items.length) {
      bar.classList.add("hidden");
      return;
    }
    const hasCrit = items.some((x) => x.level === "critical");
    bar.className = "alert-bar" + (hasCrit ? " critical" : "");
    bar.innerHTML = items
      .map((x) => {
        const actions =
          x.kind === "abuse" && x.email
            ? `<div class="alert-actions">
                <button class="btn btn-ghost btn-xs alert-action-btn" data-abuse-ack="ack_24h" data-abuse-email="${esc(x.email)}">已核实 (24h 忽略)</button>
                <button class="btn btn-ghost btn-xs alert-action-btn" data-abuse-ack="exempt" data-abuse-email="${esc(x.email)}">豁免此账号</button>
              </div>`
            : "";
        return `<div class="alert-row"><div class="alert-msg"><strong>${x.level === "critical" ? "[严重]" : "[预警]"}</strong> ${esc(x.message)}</div>${actions}</div>`;
      })
      .join("");
    bindAbuseAckButtons(bar);
  }

  /* Sparkline SVG */
  function renderNetSparkline() {
    const box = $("ov-net-spark");
    const pts = state.netHistory;
    if (pts.length < 2) {
      box.innerHTML = "";
      return;
    }
    const w = 240, h = 26;
    const maxV = Math.max(1024, ...pts.map((p) => Math.max(p.rx, p.tx)));
    const mkPath = (key) =>
      pts
        .map((p, i) => {
          const x = ((i / (pts.length - 1)) * w).toFixed(1);
          const y = (h - (p[key] / maxV) * (h - 4) - 2).toFixed(1);
          return (i === 0 ? "M" : "L") + x + "," + y;
        })
        .join(" ");
    box.innerHTML = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none">
      <path d="${mkPath("rx")}" fill="none" stroke="var(--accent)" stroke-width="1.6"/>
      <path d="${mkPath("tx")}" fill="none" stroke="var(--ok)" stroke-width="1.4" stroke-dasharray="3,2"/>
    </svg>`;
  }

  /* Live Metrics */
  async function refreshLive() {
    try {
      const r = await api("api/v1/metrics/live");
      if (!r.ok) return;
      const d = r.data;
      state.lastLive = d;
      $("conn-dot").className = "dot dot-ok pulse";
      $("top-host").textContent = d.hostname || "localhost";
      $("top-uptime").textContent = "运行 " + fmtUptime(d.uptime_sec);
      if ($("top-ip")) $("top-ip").textContent = d.public_hint || "";

      $("ov-bbr").textContent = d.bbr || "--";
      $("ov-bbr").className = "badge tnum " + (d.bbr === "bbr" ? "badge-ok" : "badge-warn");
      $("ov-cpu").textContent = d.cpu.total_pct.toFixed(1) + "%";
      const cBar = $("ov-cpu-bar");
      cBar.style.width = Math.min(100, d.cpu.total_pct) + "%";
      cBar.className = "bar-fill " + (d.cpu.total_pct > 85 ? "err" : d.cpu.total_pct > 65 ? "warn" : "ok");
      $("ov-cpu-sub").textContent = `steal ${d.cpu.steal_pct}% · iowait ${d.cpu.iowait_pct}% · load ${d.load.map((x) => x.toFixed(2)).join("/")}`;

      $("ov-mem").textContent = `${d.memory.used_mb} / ${d.memory.total_mb} MiB`;
      $("ov-mem-pct").textContent = d.memory.used_pct + "%";
      const mBar = $("ov-mem-bar");
      mBar.style.width = Math.min(100, d.memory.used_pct) + "%";
      mBar.className = "bar-fill " + (d.memory.available_mb < 120 ? "err" : d.memory.used_pct > 75 ? "warn" : "ok");
      $("ov-mem-sub").textContent = `可用 ${d.memory.available_mb} MiB · Swap ${d.memory.swap_used_mb}/${d.memory.swap_total_mb}M`;

      $("ov-disk").textContent = `${d.disk.used_gb} / ${d.disk.total_gb} GB`;
      const dBar = $("ov-disk-bar");
      dBar.style.width = Math.min(100, d.disk.used_pct) + "%";
      dBar.className = "bar-fill " + (d.disk.used_pct > 85 ? "err" : d.disk.used_pct > 70 ? "warn" : "ok");
      $("ov-disk-sub").textContent = `剩余 ${d.disk.free_gb} GB (${d.disk.used_pct}%) · inode ${d.disk.inode_pct}%`;

      $("ov-iface").textContent = d.network.iface;
      $("ov-rx").textContent = fmtRate(d.network.rx_bps);
      $("ov-tx").textContent = fmtRate(d.network.tx_bps);
      $("ov-net-total").textContent = `累计 ↓ ${d.network.rx_total_gb} GB · ↑ ${d.network.tx_total_gb} GB`;
      state.netHistory.push({ rx: d.network.rx_bps, tx: d.network.tx_bps });
      if (state.netHistory.length > 30) state.netHistory.shift();
      renderNetSparkline();
      renderGlobalAlerts();
    } catch (_) {
      $("conn-dot").className = "dot dot-err";
    }
  }

  /* Services */
  async function refreshServices() {
    try {
      const r = await api("api/v1/services");
      if (!r.ok) return;
      state.lastServices = r.data;
      const list = r.data.services || [];
      setNavPill("nav-badge-svc", `${r.data.ok_count}/${r.data.total_count}`, r.data.ok_count === r.data.total_count ? "ok" : "err");

      $("ov-services").innerHTML = list
        .map((s) => {
          const stCls = !s.installed ? "badge" : s.active ? "badge badge-ok" : "badge badge-err";
          const stTxt = !s.installed ? "未装" : s.active ? "正常" : s.state;
          return `<div class="svc-pill">
            <div class="svc-pill-top"><span>${esc(s.name)}</span><span class="${stCls}">${esc(stTxt)}</span></div>
            <div class="muted tnum">${s.rss_mb} MiB · PID ${s.pid || "-"}</div>
            <div class="muted tnum">${s.uptime_sec ? fmtUptime(s.uptime_sec) : esc(s.mode)}</div>
          </div>`;
        })
        .join("");

      const allowRestart = !!state.features.allow_service_restart;
      $("svc-table-wrap").innerHTML = `<table class="tbl">
        <thead><tr><th>服务</th><th>状态</th><th class="num">PID</th><th class="num">内存 RSS</th><th>运行时长</th><th>说明</th><th>操作</th></tr></thead>
        <tbody>${list
          .map((s) => {
            const stCls = !s.installed ? "badge" : s.active ? "badge badge-ok" : "badge badge-err";
            const stTxt = !s.installed ? "未安装" : s.active ? "active" : s.state;
            return `<tr>
              <td><strong>${esc(s.name)}</strong></td>
              <td><span class="${stCls}">${esc(stTxt)}</span></td>
              <td class="num tnum">${s.pid || "-"}</td>
              <td class="num tnum">${s.rss_mb} MiB</td>
              <td class="tnum">${s.uptime_sec ? fmtUptime(s.uptime_sec) : "--"}</td>
              <td class="muted">${esc(s.note || "")}</td>
              <td><div class="btn-row">
                ${s.installed ? `<button class="btn btn-ghost btn-xs" data-svc-log="${esc(s.name)}">日志</button>` : ""}
                ${s.installed && s.can_restart && allowRestart ? `<button class="btn btn-warn btn-xs" data-svc-restart="${esc(s.name)}">安全重启</button>` : ""}
              </div></td>
            </tr>`;
          })
          .join("")}</tbody>
      </table>`;

      document.querySelectorAll("[data-svc-log]").forEach((b) => {
        b.onclick = () => showServiceLogs(b.getAttribute("data-svc-log"));
      });
      document.querySelectorAll("[data-svc-restart]").forEach((b) => {
        b.onclick = () => {
          const name = b.getAttribute("data-svc-restart");
          const extra = name === "nginx" ? "（重启前将先执行 nginx -t 配置校验）" : name === "xray" ? "（xray 由 x-ui 托管，将联动重启 x-ui）" : "";
          confirmModal(`确认重启 ${name}`, `确定要重启服务 ${name} 吗？${extra}`, () => triggerRestart(name));
        };
      });
      renderGlobalAlerts();
    } catch (_) {}
  }

  async function showServiceLogs(svc) {
    openModal(`${svc} 近期日志`, `<pre class="log-box mono">读取中...</pre>`);
    const r = await api(`api/v1/services/${encodeURIComponent(svc)}/logs?lines=80`);
    if (r.ok && r.data.ok) {
      $("modal-body").innerHTML = `<pre class="log-box mono">${esc((r.data.lines || []).join("\n") || "（无日志输出）")}</pre>`;
    } else {
      $("modal-body").innerHTML = `<p class="form-error">${esc(r.data.error || "读取失败")}</p>`;
    }
  }

  async function triggerRestart(svc) {
    const r = await api(`api/v1/services/${encodeURIComponent(svc)}/restart`, { method: "POST" });
    handleJobResponse(r, () => refreshServices());
  }

  /* Users, Subscriptions & IP Analytics */
  function syncEmailFilterDropdown(users) {
    const sel = $("abuse-email-filter");
    if (!sel) return;
    const prev = state.abuseEmail;
    const opts = [`<option value="all">全部账号</option>`].concat(
      users.map((u) => {
        const text = u.label && u.label !== u.email ? `${u.label} (${u.email})` : u.email;
        return `<option value="${esc(u.email)}">${esc(text)}</option>`;
      })
    );
    sel.innerHTML = opts.join("");
    sel.value = users.some((u) => u.email === prev) ? prev : "all";
    state.abuseEmail = sel.value;
  }

  async function refreshUsers(force) {
    if (!state.modules.xui) return;
    try {
      const r = await api("api/v1/users" + (force ? "?force=1" : ""));
      if (!r.ok || !r.data.ok) return;
      const users = r.data.users || [];
      const inbounds = r.data.inbounds || [];
      state.lastUsers = users;
      syncEmailFilterDropdown(users);
      renderUsageDonutPanel();

      const abuseMap = {};
      if (state.lastAbuse && state.lastAbuse.abuse_summary) {
        state.lastAbuse.abuse_summary.forEach((a) => (abuseMap[a.email] = a));
      }

      $("ov-users-body").innerHTML = users
        .map((u) => {
          const barCls = u.used_pct > 95 ? "err" : u.used_pct > 80 ? "warn" : "ok";
          const ab = abuseMap[u.email];
          const abTag = ab
            ? ab.suppressed
              ? `<span class="badge badge-accent tnum">${ab.ack_mode === "ack_24h" ? "已忽略" : "已豁免"} · 24h ${ab.unique_ips_24h} IP</span>`
              : ab.risk_level === "high"
              ? `<span class="badge badge-err tnum">高危 · 24h ${ab.unique_ips_24h} IP</span>`
              : ab.risk_level === "warn"
              ? `<span class="badge badge-warn tnum">关注 · 24h ${ab.unique_ips_24h} IP</span>`
              : `<span class="badge badge-ok tnum">24h ${ab.unique_ips_24h} IP</span>`
            : "";
          const totalTxt = u.total_bytes > 0 ? ` / ${fmtBytes(u.total_bytes)} (${u.used_pct}%)` : "";
          return `<div>
            <div class="kv-row" style="border:none;padding:2px 0">
              <span><strong>${esc(u.label)}</strong> <span class="muted">${esc(u.email)}</span> ${abTag}</span>
              <span class="tnum">${fmtBytes(u.used_bytes)}${totalTxt}</span>
            </div>
            <div class="bar"><div class="bar-fill ${barCls}" style="width:${Math.min(100, u.used_pct)}%"></div></div>
          </div>`;
        })
        .join("");

      $("users-cards").innerHTML = users
        .map((u) => {
          const barCls = u.used_pct > 95 ? "err" : u.used_pct > 80 ? "warn" : "ok";
          const ipBadge = u.limit_ip > 0
            ? `<span class="badge ${u.online_ip_count >= u.limit_ip ? "badge-warn" : "badge-ok"} tnum">活跃IP ${u.online_ip_count}/${u.limit_ip}</span>`
            : `<span class="badge badge-ok tnum">活跃IP ${u.online_ip_count}</span>`;
          const syncBadge = u.has_inc_check
            ? u.header_synced
              ? `<span class="badge badge-ok">已同步</span>`
              : `<span class="badge badge-warn">待同步</span>`
            : "";
          const ipHtml = (u.recent_ips || []).length
            ? `<div class="ip-chips">${u.recent_ips
                .map((x) => {
                  const ipShow = state.maskIp ? x.ip_masked : (x.ip || x.ip_masked);
                  const loc = x.location ? ` · ${x.location}` : "";
                  return `<span class="badge ${x.recent ? "badge-ok" : ""} tnum" title="最后活跃 ${fmtTime(x.last_seen)} · ${esc(x.isp || "")}">${esc(ipShow + loc)}</span>`;
                })
                .join("")}</div>`
            : `<span class="muted">暂无在线 IP</span>`;

          return `<div class="user-card">
            <div class="user-card-head">
              <div>
                <h3>${esc(u.label)}</h3>
                <div class="muted">${esc(u.email)}</div>
              </div>
              <div class="btn-row">${ipBadge}${syncBadge}</div>
            </div>
            <div>
              <div class="kv-row" style="border:none;padding:2px 0">
                <span class="muted">本月已用 / 总额</span>
                <strong class="tnum">${fmtBytes(u.used_bytes)}${u.total_bytes > 0 ? ` / ${fmtBytes(u.total_bytes)}` : " / 不限"}</strong>
              </div>
              <div class="bar"><div class="bar-fill ${barCls}" style="width:${Math.min(100, u.used_pct)}%"></div></div>
              <div class="kpi-sub tnum">↑ ${fmtBytes(u.upload_bytes)} · ↓ ${fmtBytes(u.download_bytes)}${u.total_bytes > 0 ? ` · ${u.used_pct}%` : ""}</div>
            </div>
            <div class="kv-list">
              <div class="kv-row"><span class="kv-k">重置日 / 到期</span><span class="kv-v tnum">每月 ${u.reset_day} 日 (剩 ${u.days_to_reset} 天)${u.days_to_expire != null ? ` · 到期剩 ${u.days_to_expire} 天` : ""}</span></div>
            </div>
            ${ipHtml}
            ${u.sub_url ? `
              <div class="sub-box mono" id="sub-txt-${esc(u.email)}">${esc(u.sub_url_masked)}</div>
              <div class="btn-row">
                <button class="btn btn-primary btn-xs" data-copy-url="${esc(u.sub_url)}">复制订阅</button>
                <button class="btn btn-ghost btn-xs" data-qr-url="${esc(u.sub_url)}" data-qr-label="${esc(u.label)}">二维码</button>
                <button class="btn btn-ghost btn-xs" data-reveal-id="sub-txt-${esc(u.email)}" data-full="${esc(u.sub_url)}" data-masked="${esc(u.sub_url_masked)}">显示明文</button>
              </div>` : ""}
          </div>`;
        })
        .join("");

      const ibSum = $("inbounds-summary");
      if (ibSum) ibSum.textContent = inbounds.map((ib) => `${ib.remark} :${ib.port}`).join(" · ");

      $("inbounds-table").innerHTML = `<table class="tbl">
        <thead><tr><th>节点名称</th><th>协议</th><th class="num">端口</th><th>状态</th><th class="num">上行</th><th class="num">下行</th><th class="num">合计</th></tr></thead>
        <tbody>${inbounds
          .map(
            (ib) => `<tr>
            <td><strong>${esc(ib.remark)}</strong></td>
            <td class="tnum">${esc(ib.protocol)}</td>
            <td class="num tnum">${ib.port}</td>
            <td><span class="badge ${ib.enable ? "badge-ok" : "badge-err"}">${ib.enable ? "启用" : "停用"}</span></td>
            <td class="num tnum">${fmtBytes(ib.up)}</td>
            <td class="num tnum">${fmtBytes(ib.down)}</td>
            <td class="num tnum"><strong>${fmtBytes(ib.up + ib.down)}</strong></td>
          </tr>`
          )
          .join("")}</tbody>
      </table>`;

      document.querySelectorAll("[data-copy-url]").forEach((b) => {
        b.onclick = async () => {
          try {
            await navigator.clipboard.writeText(b.getAttribute("data-copy-url"));
            toast("订阅链接已复制", "ok");
          } catch (_) {
            toast("复制失败，请先点击显示明文", "err");
          }
        };
      });
      document.querySelectorAll("[data-qr-url]").forEach((b) => {
        b.onclick = () => {
          const url = b.getAttribute("data-qr-url");
          const label = b.getAttribute("data-qr-label");
          try {
            const svg = window.renderQrSvg(url, 220);
            openModal(
              `${label} — 订阅二维码`,
              `<div class="qr-wrap">${svg}<div class="sub-box mono">${esc(url)}</div><p class="muted">客户端扫码导入订阅</p></div>`
            );
          } catch (e) {
            toast("二维码生成失败: " + e.message, "err");
          }
        };
      });
      document.querySelectorAll("[data-reveal-id]").forEach((b) => {
        b.onclick = () => {
          const target = $(b.getAttribute("data-reveal-id"));
          const shown = b.getAttribute("data-shown") === "1";
          target.textContent = shown ? b.getAttribute("data-masked") : b.getAttribute("data-full");
          b.textContent = shown ? "显示明文" : "隐藏脱敏";
          b.setAttribute("data-shown", shown ? "0" : "1");
        };
      });
    } catch (_) {}
  }

  async function refreshAbuseAnalytics() {
    if (!state.modules.xui) return;
    try {
      const r = await api(`api/v1/users/analytics?range=${encodeURIComponent(state.abuseRange)}&email=${encodeURIComponent(state.abuseEmail)}`);
      if (!r.ok || !r.data.ok) return;
      const d = r.data;
      state.lastAbuse = d;

      const summary = d.abuse_summary || [];
      const highCnt = summary.filter((x) => x.risk_level === "high").length;
      const warnCnt = summary.filter((x) => x.risk_level === "warn").length;
      if (highCnt > 0) setNavPill("nav-badge-abuse", `高危 ${highCnt}`, "err");
      else if (warnCnt > 0) setNavPill("nav-badge-abuse", `关注 ${warnCnt}`, "warn");
      else setNavPill("nav-badge-abuse", "正常", "ok");

      const labels = userLabelMap();
      const strip = $("abuse-risk-strip");
      strip.innerHTML = summary
        .map((u) => {
          let badge = `<span class="badge badge-ok">使用正常</span>`;
          if (u.suppressed) {
            if (u.ack_mode === "ack_24h" && u.ack_until) {
              badge = `<span class="badge badge-accent tnum">已忽略至 ${esc(fmtTime(u.ack_until).slice(5, 16))}</span>`;
            } else if (u.ack_mode === "config_exempt") {
              badge = `<span class="badge badge-accent">配置豁免</span>`;
            } else {
              badge = `<span class="badge badge-accent">已豁免检测</span>`;
            }
          } else if (u.risk_level === "high") {
            badge = `<span class="badge badge-err">高危疑似共享</span>`;
          } else if (u.risk_level === "warn") {
            badge = `<span class="badge badge-warn">建议核查</span>`;
          }

          const baseStats = `24h 独立 IP ${u.unique_ips_24h} 个 · 跨地区 ${u.unique_regions_24h} 省/${u.unique_cities_24h} 市 · 24h 流量 ${fmtBytes(u.bytes_24h)}`;
          const reasonTxt = u.suppressed
            ? (u.reasons || []).length
              ? `${baseStats}（已忽略：${u.reasons.join("；")}）`
              : baseStats
            : (u.reasons || []).length
            ? u.reasons.join("；")
            : baseStats;

          let actionsHtml = "";
          if (u.suppressed) {
            actionsHtml =
              u.ack_mode === "config_exempt"
                ? `<span class="muted" style="font-size:11.5px">在 config.json 中管理豁免</span>`
                : `<button class="btn btn-ghost btn-xs" data-abuse-ack="restore" data-abuse-email="${esc(u.email)}">恢复检测</button>`;
          } else if (u.risk_level === "high" || u.risk_level === "warn") {
            actionsHtml = `<button class="btn btn-ghost btn-xs" data-abuse-ack="ack_24h" data-abuse-email="${esc(u.email)}">已核实 (24h 忽略)</button>
              <button class="btn btn-ghost btn-xs" data-abuse-ack="exempt" data-abuse-email="${esc(u.email)}">豁免此账号</button>`;
          } else {
            actionsHtml = `<button class="btn btn-ghost btn-xs abuse-subtle-btn" data-abuse-ack="exempt" data-abuse-email="${esc(u.email)}" title="设为本人/可信账号，切热点或跨地区不再触发异常告警">豁免检测</button>`;
          }

          const cardCls = u.suppressed ? "abuse-card suppressed" : `abuse-card ${u.risk_level}`;
          return `<div class="${cardCls}">
            <div class="abuse-card-head">
              <strong>${esc(labels[u.email] || u.email)} <span class="muted">${esc(u.email)}</span></strong>
              ${badge}
            </div>
            <div class="muted tnum">${esc(reasonTxt)}</div>
            <div class="abuse-card-actions">${actionsHtml}</div>
          </div>`;
        })
        .join("");
      bindAbuseAckButtons(strip);

      const rows = d.ip_records || [];
      $("abuse-ip-table").innerHTML = `<table class="tbl">
        <thead><tr>
          <th>账号</th><th>IP</th><th>归属地</th><th>运营商</th>
          <th class="num">上行</th><th class="num">下行</th><th class="num">合计</th>
          <th class="num">活跃时长</th><th class="num">并发</th><th>时间范围</th>
        </tr></thead>
        <tbody>${rows.length
          ? rows
              .map((r) => {
                const ipShow = state.maskIp ? maskIpStr(r.ip) : r.ip;
                const concBadge = r.max_concurrent >= 2
                  ? `<span class="badge badge-warn tnum">${r.max_concurrent} 并发</span>`
                  : `<span class="badge tnum">${r.max_concurrent || 1}</span>`;
                return `<tr>
                  <td><strong>${esc(r.email)}</strong></td>
                  <td class="tnum">${esc(ipShow)}</td>
                  <td>${esc(r.location || "--")}</td>
                  <td class="muted">${esc(r.isp || "--")}</td>
                  <td class="num tnum">${fmtBytes(r.up_bytes)}</td>
                  <td class="num tnum">${fmtBytes(r.down_bytes)}</td>
                  <td class="num tnum"><strong>${fmtBytes(r.total_bytes)}</strong></td>
                  <td class="num tnum">${r.hit_count} 分</td>
                  <td class="num">${concBadge}</td>
                  <td class="tnum muted">${fmtTime(r.first_seen).slice(5, 16)} ~ ${fmtTime(r.last_seen).slice(5, 16)}</td>
                </tr>`;
              })
              .join("")
          : `<tr><td colspan="10" class="muted" style="text-align:center;padding:24px">暂无记录，可点击上方「采集一次」</td></tr>`
        }</tbody>
      </table>`;

      renderTrafficBars(d.buckets || [], d.range);
      renderUsageDonutPanel();
      if (d.tracking_since) {
        const totalMonthly = (state.lastUsers || []).reduce((a, u) => a + Number(u.used_bytes || 0), 0);
        const totalTracked = Object.values(d.tracked_by_email || {}).reduce((a, x) => a + Number(x.total_bytes || 0), 0);
        const noteEl = $("abuse-reconcile-note");
        if (noteEl) {
          noteEl.textContent = `本月合计 ${fmtBytes(totalMonthly)} · 自 ${fmtTime(d.tracking_since).slice(5, 16)} 起已按 IP 追踪 ${fmtBytes(totalTracked)}`;
        }
      }
      renderGlobalAlerts();
    } catch (_) {}
  }

  function renderUsageDonutPanel() {
    const box = $("users-usage-donut");
    const resetBtn = $("btn-donut-reset");
    if (resetBtn) resetBtn.classList.toggle("hidden", state.abuseEmail === "all");
    if (!box || !state.lastUsers || !state.lastUsers.length || !window.OpsCharts) return;
    const trackedMap = (state.lastAbuse && state.lastAbuse.tracked_by_email) || {};
    window.OpsCharts.renderUsageDonut(box, state.lastUsers, trackedMap, state.abuseEmail, (em) => {
      state.abuseEmail = state.abuseEmail === em ? "all" : em;
      $("abuse-email-filter").value = state.abuseEmail;
      renderUsageDonutPanel();
      toast(state.abuseEmail === "all" ? "已显示全部账号" : `已筛选：${em}`, "ok");
      refreshAbuseAnalytics();
    });
  }

  function renderTrafficBars(buckets, rangeKey) {
    const box = $("abuse-traffic-chart");
    const totalB = buckets.reduce((a, b) => a + Number(b.up_bytes || 0) + Number(b.down_bytes || 0), 0);
    const activeSlots = buckets.filter((b) => Number(b.up_bytes || 0) + Number(b.down_bytes || 0) > 0).length;
    $("abuse-chart-meta").textContent = `合计 ${fmtBytes(totalB)} · ${activeSlots} 个活跃时段`;
    if (window.OpsCharts) {
      window.OpsCharts.renderStackedTrafficBars(box, buckets, rangeKey, userLabelMap());
    }
  }

  async function triggerSyncSub() {
    const r = await api("api/v1/subscriptions/sync", { method: "POST" });
    handleJobResponse(r, () => refreshUsers(true));
  }

  /* WARP & Region Unlock */
  async function refreshWarp(force) {
    if (!state.modules.warp) return;
    try {
      const r = await api("api/v1/warp/status" + (force ? "?force=1" : ""));
      if (!r.ok) return;
      const w = r.data;
      state.lastWarp = w;
      if (force && w.throttled) toast("探测冷却中（15s 节流），已返回最新缓存", "warn");
      const okAll = w.iron_rule_1_ok && (!w.probe_gemini || w.gemini_ok);
      setNavPill("nav-badge-warp", w.gemini_cc || (w.warp === "on" ? "ON" : "ERR"), okAll ? "ok" : "err");

      const gBadge = w.gemini_ok
        ? `<span class="badge badge-ok tnum">Gemini: ${esc(w.gemini_cc)} (可用)</span>`
        : `<span class="badge badge-err tnum">Gemini: ${esc(w.gemini_cc || "异常")}</span>`;
      const irBadge = w.iron_rule_1_ok
        ? `<span class="badge badge-ok">双栈 IPv6 正常</span>`
        : `<span class="badge badge-err">双栈 IPv6 异常</span>`;

      const html = `
        ${w.probe_gemini !== false ? `<div class="kv-row"><span class="kv-k">地区解锁状态</span><span class="kv-v">${gBadge}</span></div>` : ""}
        <div class="kv-row"><span class="kv-k">双栈状态</span><span class="kv-v">${irBadge}</span></div>
        <div class="kv-row"><span class="kv-k">当前 Endpoint</span><span class="kv-v tnum">${esc(w.endpoint || "--")}</span></div>
        <div class="kv-row"><span class="kv-k">出口 IPv6</span><span class="kv-v tnum">${esc(w.ipv6_egress || "未检测到")}</span></div>
        <div class="kv-row"><span class="kv-k">出口 IPv4</span><span class="kv-v tnum">${esc(w.ipv4_egress || "--")}</span></div>
        <div class="kv-row"><span class="kv-k">CF Trace / 握手延迟</span><span class="kv-v tnum">warp=${esc(w.warp || "--")} · colo=${esc(w.colo || "--")} · loc=${esc(w.cf_loc || "--")} · ${w.socks_ms}ms</span></div>
        <div class="kv-row"><span class="kv-k">上次探测时间</span><span class="kv-v tnum">${fmtTime(w.ts)}${w.cached ? ` (缓存 ${w.cache_age_sec}s)` : ""}</span></div>
        ${w.probe_error ? `<div class="form-error">探测提示：${esc(w.probe_error)}</div>` : ""}
      `;
      $("ov-warp-body").innerHTML = html;
      $("warp-detail").innerHTML = `<div class="panel-head"><h2>实时状态与双栈参数</h2></div><div class="kv-list">${html}</div>`;
      renderGlobalAlerts();
    } catch (_) {}
  }

  async function refreshWarpLogs() {
    if (!state.modules.warp) return;
    const r = await api("api/v1/warp/logs?lines=120");
    if (!r.ok || !r.data.ok) return;
    const lines = r.data.lines || [];
    $("warp-log-box").innerHTML = lines.length
      ? lines
          .map((l) => {
            const cls = /HEALED:|OK:/.test(l) ? "log-ok" : /ALERT:|WARN:|TRY:/.test(l) ? "log-warn" : /FAIL:|ERR/.test(l) ? "log-err" : "";
            return `<div class="${cls}">${esc(l)}</div>`;
          })
          .join("")
      : "暂无巡检日志";
  }

  async function triggerWarpHeal() {
    const r = await api("api/v1/warp/heal", { method: "POST" });
    handleJobResponse(r, () => {
      refreshWarp(true);
      refreshWarpLogs();
    });
  }

  /* Async Job Tracker */
  function handleJobResponse(r, onComplete) {
    if (r.status === 202 && r.data.job_id) {
      toast(r.data.message || "任务已启动", "ok");
      trackJob(r.data.job_id, onComplete);
    } else if (r.status === 409 && r.data.active_job_id) {
      toast(r.data.message || "已有同类任务执行中，已接管进度", "warn");
      trackJob(r.data.active_job_id, onComplete);
    } else {
      toast(r.data.error || "操作失败", "err");
    }
  }

  function trackJob(jobId, onComplete) {
    state.activeJobId = jobId;
    clearInterval(state.jobTimer);
    const banner = $("job-banner");
    banner.classList.remove("hidden");

    const poll = async () => {
      try {
        const r = await api(`api/v1/jobs/${encodeURIComponent(jobId)}`);
        if (!r.ok) return;
        const j = r.data;
        const badge =
          j.status === "running"
            ? `<span class="badge badge-warn">执行中...</span>`
            : j.status === "succeeded"
            ? `<span class="badge badge-ok">执行成功</span>`
            : `<span class="badge badge-err">执行失败 (code=${j.exit_code})</span>`;
        banner.innerHTML = `<div class="job-banner-head">
          <div><strong class="mono">${esc(j.action)}</strong> ${badge} <span class="muted mono">${esc(j.job_id)}</span></div>
          ${j.status !== "running" ? `<button id="jb-close" class="btn btn-ghost btn-xs">关闭</button>` : ""}
        </div><pre class="mono">${esc(j.output_tail || "等待输出...")}</pre>`;
        const closeBtn = $("jb-close");
        if (closeBtn) closeBtn.onclick = () => banner.classList.add("hidden");

        if (j.status !== "running") {
          clearInterval(state.jobTimer);
          state.jobTimer = null;
          toast(j.status === "succeeded" ? `任务 ${j.action} 完成` : `任务 ${j.action} 失败: ${j.error}`, j.status === "succeeded" ? "ok" : "err");
          if (onComplete) onComplete(j);
        }
      } catch (_) {}
    };
    poll();
    state.jobTimer = setInterval(poll, 1000);
  }

  /* Clash YAML Manager */
  async function initClashProfiles() {
    if (!state.modules.clash_editor) return;
    const sel = $("clash-profile-select");
    if (!state.clashProfilesLoaded) {
      const r = await api("api/v1/configs/clash");
      if (r.ok && r.data.ok) {
        const list = r.data.profiles || [];
        state.clashProfilesLoaded = true;
        sel.innerHTML = list.map((p) => `<option value="${esc(p.profile)}">${esc(p.label)}</option>`).join("");
        if (list.length) {
          state.clashProfile = list[0].profile;
          sel.value = state.clashProfile;
        }
      }
    }
    if (state.clashProfile) {
      await loadClashProfile(state.clashProfile);
    } else {
      $("clash-editor").value = "";
      $("clash-meta").innerHTML = `<span class="muted">未在 config.json 中配置 clash_editor.profiles</span>`;
    }
  }

  async function loadClashProfile(profile) {
    if (!profile) return;
    state.clashProfile = profile;
    $("clash-profile-select").value = profile;
    const r = await api(`api/v1/configs/clash/${encodeURIComponent(profile)}`);
    if (!r.ok) {
      toast(r.data.error || "读取配置失败", "err");
      return;
    }
    const d = r.data;
    state.clashSha = d.sha256;
    $("clash-editor").value = d.content;
    $("clash-editor").readOnly = !state.features.allow_clash_edit;
    $("btn-clash-save").disabled = !state.features.allow_clash_edit;
    $("clash-meta").innerHTML = `<span>路径: ${esc(d.path)}</span><span>大小: ${fmtBytes(d.size)}</span><span>修改: ${fmtTime(d.mtime)}</span><span>SHA256: ${esc(d.sha256.slice(0, 12))}</span>`;

    const bks = d.backups || [];
    const wrap = $("clash-backup-list");
    wrap.innerHTML = bks.length
      ? bks
          .map(
            (b) => `<div class="backup-item">
            <div><div class="mono">${esc(b.name)}</div><div class="muted mono">${fmtBytes(b.size)} · ${fmtTime(b.mtime).slice(5, 16)}</div></div>
            ${state.features.allow_clash_edit ? `<button class="btn btn-warn btn-xs" data-rb-name="${esc(b.name)}">回滚</button>` : ""}
          </div>`
          )
          .join("")
      : `<div class="muted" style="padding:12px 0">暂无自动备份（首次修改保存后自动生成）</div>`;
    wrap.querySelectorAll("[data-rb-name]").forEach((btn) => {
      btn.onclick = () => rollbackClashProfile(btn.getAttribute("data-rb-name"));
    });
  }

  async function saveClashProfile() {
    if (!state.clashProfile) return;
    const content = $("clash-editor").value;
    confirmModal(
      `保存 ${state.clashProfile} 配置`,
      "保存前将自动创建历史备份，并执行 SHA256 与 YAML 结构校验。确认提交？",
      async () => {
        const r = await api(`api/v1/configs/clash/${encodeURIComponent(state.clashProfile)}`, {
          method: "PUT",
          body: { content, expected_sha256: state.clashSha },
        });
        if (r.ok && r.data.ok) {
          toast(`保存成功（已备份 ${r.data.backup}）`, "ok");
          loadClashProfile(state.clashProfile);
        } else {
          const errs = (r.data.validation_errors || []).join("\n") || r.data.error || "保存失败";
          openModal("保存校验未通过", `<pre class="log-box log-err mono">${esc(errs)}</pre>`);
        }
      }
    );
  }

  async function rollbackClashProfile(bk) {
    if (!bk || !state.clashProfile) return;
    confirmModal(
      "回滚配置",
      `确认将 ${state.clashProfile} 回滚至备份 ${bk}？（回滚前会自动保留当前快照）`,
      async () => {
        const r = await api(`api/v1/configs/clash/${encodeURIComponent(state.clashProfile)}/rollback`, {
          method: "POST",
          body: { backup: bk },
        });
        if (r.ok && r.data.ok) {
          toast(`已回滚至 ${bk}`, "ok");
          loadClashProfile(state.clashProfile);
        } else {
          toast(r.data.error || "回滚失败", "err");
        }
      }
    );
  }

  /* Hierarchical Collapsible File Tree IDE */
  function fileExtBadge(entry) {
    if (entry.type === "dir") return `<span class="badge badge-accent mono">DIR</span>`;
    if (entry.restricted) return `<span class="badge badge-err mono">LOCK</span>`;
    const ext = (entry.name.split(".").pop() || "").toLowerCase();
    const known = { yaml: "YAML", yml: "YAML", conf: "CONF", inc: "INC", log: "LOG", py: "PY", sh: "SH", json: "JSON", service: "UNIT", timer: "TIMER", pem: "CERT", db: "DB" };
    const tag = known[ext] || "FILE";
    const cls = tag === "YAML" || tag === "CONF" || tag === "UNIT" ? "badge-ok" : tag === "LOG" ? "badge-warn" : "";
    return `<span class="badge ${cls} mono">${tag}</span>`;
  }

  async function fetchDirEntries(path, force) {
    if (!force && state.treeCache[path]) return state.treeCache[path];
    const r = await api(`api/v1/files/tree?path=${encodeURIComponent(path)}`);
    if (!r.ok || !r.data.ok) {
      toast(r.data.error || "读取目录失败", "err");
      return null;
    }
    state.treeCache[path] = r.data;
    return r.data;
  }

  async function initFileIde() {
    if (!state.modules.files) return;
    const chips = $("file-quick-chips");
    if (!chips.dataset.loaded) {
      const br = await api("api/v1/files/bookmarks");
      if (br.ok) {
        const list = br.data.bookmarks || [];
        chips.dataset.loaded = "1";
        chips.innerHTML = list
          .map((b) => `<button class="chip" data-root="${esc(b.path)}" title="${esc(b.label)}">${esc(b.path)}</button>`)
          .join("");
        chips.querySelectorAll("[data-root]").forEach((btn) => {
          btn.onclick = () => selectTreeRoot(btn.getAttribute("data-root"));
        });
        if (!state.treeRootPath) {
          state.treeRootPath = state.demo ? "/etc" : (list[0] && list[0].path) || "/";
        }
      }
    }
    await selectTreeRoot(state.treeRootPath || "/");
  }

  async function selectTreeRoot(rootPath) {
    state.treeRootPath = rootPath;
    state.treeExpanded[rootPath] = true;
    document.querySelectorAll("#file-quick-chips .chip").forEach((c) => {
      c.classList.toggle("active", c.getAttribute("data-root") === rootPath);
    });
    await openDirectory(rootPath, false);
    renderTreePane();
  }

  async function openDirectory(path, force) {
    const d = await fetchDirEntries(path, force);
    if (!d) return;
    state.currentDir = d.path;
    state.dirEntries = d.entries || [];
    state.dirParent = d.parent;

    const parts = d.path.split("/").filter(Boolean);
    let acc = "";
    const crumbs = [`<button class="crumb-btn" data-dir="/">/</button>`];
    parts.forEach((p) => {
      acc += "/" + p;
      crumbs.push(`<span class="muted">/</span><button class="crumb-btn" data-dir="${esc(acc)}">${esc(p)}</button>`);
    });
    $("file-breadcrumb").innerHTML = crumbs.join("");
    $("file-breadcrumb").querySelectorAll("[data-dir]").forEach((btn) => {
      btn.onclick = () => openDirectory(btn.getAttribute("data-dir"), false);
    });
    $("file-filter").value = "";
    renderFileEntries();
    renderTreePane();
  }

  function renderTreeBranch(dirPath, depth) {
    if (depth > 5) return "";
    const cached = state.treeCache[dirPath];
    if (!cached) return "";
    const entries = cached.entries || [];
    return entries
      .map((e) => {
        const isDir = e.type === "dir";
        const expanded = !!state.treeExpanded[e.path];
        const active = (isDir && state.currentDir === e.path) || (!isDir && state.selectedFilePath === e.path);
        const caret = isDir ? (expanded ? "▾" : "▸") : "·";
        const iconCls = isDir ? "dir" : e.restricted ? "lock" : "";
        const iconTxt = isDir ? "[D]" : e.restricted ? "[X]" : "[F]";
        let childHtml = "";
        if (isDir && expanded) {
          childHtml = `<div class="tree-children">${renderTreeBranch(e.path, depth + 1)}</div>`;
        }
        return `<div class="tree-node">
          <div class="tree-row ${active ? "active" : ""}" data-tree-path="${esc(e.path)}" data-tree-dir="${isDir ? "1" : "0"}">
            <span class="tree-caret">${caret}</span>
            <span class="tree-icon ${iconCls}">${iconTxt}</span>
            <span class="mono">${esc(e.name)}</span>
          </div>
          ${childHtml}
        </div>`;
      })
      .join("");
  }

  function renderTreePane() {
    const root = state.treeRootPath;
    const expanded = !!state.treeExpanded[root];
    const box = $("file-tree-root");
    box.innerHTML = `<div class="tree-node">
      <div class="tree-row ${state.currentDir === root ? "active" : ""}" data-tree-path="${esc(root)}" data-tree-dir="1">
        <span class="tree-caret">${expanded ? "▾" : "▸"}</span>
        <span class="tree-icon dir">[ROOT]</span>
        <span class="mono"><strong>${esc(root)}</strong></span>
      </div>
      ${expanded ? `<div class="tree-children">${renderTreeBranch(root, 1)}</div>` : ""}
    </div>`;

    box.querySelectorAll(".tree-row").forEach((row) => {
      row.onclick = async () => {
        const p = row.getAttribute("data-tree-path");
        const isDir = row.getAttribute("data-tree-dir") === "1";
        if (isDir) {
          if (state.currentDir === p) state.treeExpanded[p] = !state.treeExpanded[p];
          else state.treeExpanded[p] = true;
          await openDirectory(p, false);
        } else {
          previewFile(p);
          renderTreePane();
        }
      };
    });
  }

  function renderFileEntries() {
    const q = ($("file-filter").value || "").trim().toLowerCase();
    let list = q ? state.dirEntries.filter((e) => e.name.toLowerCase().includes(q)) : state.dirEntries.slice();
    const s = state.fileSort;
    list.sort((a, b) => {
      if (a.type === "dir" && b.type !== "dir") return -1;
      if (a.type !== "dir" && b.type === "dir") return 1;
      if (s === "size") return b.size - a.size;
      if (s === "mtime") return b.mtime - a.mtime;
      return a.name.localeCompare(b.name);
    });

    const rows = [];
    if (state.dirParent && !q) {
      rows.push(`<tr class="file-row" data-open-dir="${esc(state.dirParent)}"><td class="mono"><span class="badge mono">UP</span> <strong>..</strong></td><td class="num">-</td><td class="mono">-</td><td>-</td></tr>`);
    }
    list.forEach((e) => {
      const attr = e.type === "dir" ? `data-open-dir="${esc(e.path)}"` : `data-open-file="${esc(e.path)}"`;
      const sel = e.path === state.selectedFilePath ? "selected" : "";
      rows.push(`<tr class="file-row ${sel}" ${attr}>
        <td class="mono">${fileExtBadge(e)} ${esc(e.name)}</td>
        <td class="num mono">${e.type === "dir" ? "-" : fmtBytes(e.size)}</td>
        <td class="mono muted" title="${esc(e.mode)} ${esc(e.owner)}:${esc(e.group)}">${esc(e.octal)}</td>
        <td class="mono muted">${fmtTime(e.mtime).slice(5, 16)}</td>
      </tr>`);
    });
    $("file-list-wrap").innerHTML = `<table class="tbl">
      <thead><tr><th>名称</th><th class="num">大小</th><th>权限</th><th>修改时间</th></tr></thead>
      <tbody>${rows.join("") || `<tr><td colspan="4" class="muted">空目录</td></tr>`}</tbody>
    </table>`;

    $("file-list-wrap").querySelectorAll("[data-open-dir]").forEach((tr) => {
      tr.onclick = () => {
        const p = tr.getAttribute("data-open-dir");
        state.treeExpanded[p] = true;
        openDirectory(p, false);
      };
    });
    $("file-list-wrap").querySelectorAll("[data-open-file]").forEach((tr) => {
      tr.onclick = () => previewFile(tr.getAttribute("data-open-file"));
    });
  }

  function highlightLine(line) {
    const trimmed = line.trimStart();
    if (line.includes("[REDACTED_BY_SECURITY_POLICY]")) return `<span class="syn-redact">${esc(line)}</span>`;
    if (trimmed.startsWith("#")) return `<span class="syn-comment">${esc(line)}</span>`;
    const m = line.match(/^(\s*[A-Za-z0-9_.-]+\s*[:=])(.*)$/);
    if (m) return `<span class="syn-key">${esc(m[1])}</span>${esc(m[2])}`;
    return esc(line);
  }

  function renderNumberedCode(text) {
    const lines = (text || "").split("\n");
    return lines
      .map((ln, idx) => `<div class="code-line"><span class="code-ln">${idx + 1}</span><span class="code-txt">${highlightLine(ln)}</span></div>`)
      .join("");
  }

  async function previewFile(path) {
    state.selectedFilePath = path;
    renderFileEntries();
    $("file-preview-path").textContent = path;
    $("file-preview-badge").classList.add("hidden");
    $("btn-file-copy").classList.add("hidden");
    $("btn-file-zoom").classList.add("hidden");
    $("file-preview-body").innerHTML = `<div style="padding:12px" class="muted">读取中...</div>`;

    const r = await api(`api/v1/files/content?path=${encodeURIComponent(path)}`);
    if (!r.ok || !r.data.ok) {
      $("file-preview-body").innerHTML = `<div style="padding:12px" class="log-err">${esc(r.data.error || "无法读取该文件")}</div>`;
      $("file-preview-badge").textContent = "受保护";
      $("file-preview-badge").className = "badge badge-err";
      return;
    }
    const d = r.data;
    if (d.binary) {
      $("file-preview-body").innerHTML = `<div style="padding:12px" class="muted">${esc(d.message)}（大小 ${fmtBytes(d.size)}）</div>`;
      $("file-preview-badge").textContent = "二进制";
      $("file-preview-badge").className = "badge";
      return;
    }
    state.previewRawText = d.content || "";
    $("btn-file-copy").classList.remove("hidden");
    $("btn-file-zoom").classList.remove("hidden");
    if (d.redacted) {
      $("file-preview-badge").textContent = "已脱敏密钥行";
      $("file-preview-badge").className = "badge badge-warn";
    } else if (d.truncated) {
      $("file-preview-badge").textContent = "截断 512KB";
      $("file-preview-badge").className = "badge badge-warn";
    } else {
      $("file-preview-badge").textContent = fmtBytes(d.size);
      $("file-preview-badge").className = "badge badge-ok";
    }
    $("file-preview-body").innerHTML = d.content ? renderNumberedCode(d.content) : `<div style="padding:12px" class="muted">（空文件）</div>`;
  }

  /* Full Server Info Inspector */
  async function refreshServerInfo() {
    const r = await api("api/v1/system/info");
    if (!r.ok) return;
    const d = r.data;
    state.lastProcs = d.processes || [];
    const toolsHtml = Object.entries(d.tools || {})
      .map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}</span><span class="kv-v tnum">${esc(v)}</span></div>`)
      .join("");
    const ifaceHtml = (d.interfaces || [])
      .map((i) => `<div class="kv-row"><span class="kv-k">${esc(i.name)} (${esc(i.state)})</span><span class="kv-v tnum">${esc((i.addrs || []).join(", "))}</span></div>`)
      .join("");
    const sysctlHtml = (d.sysctls || [])
      .map((s) => `<div class="kv-row"><span class="kv-k">${esc(s.key)}</span><span class="kv-v tnum">${esc(s.value)}</span></div>`)
      .join("");
    const fsHtml = (d.filesystems || [])
      .map((f) => `<div class="kv-row"><span class="kv-k">${esc(f.mount)} (${esc(f.fstype)})</span><span class="kv-v tnum">${f.used_mb}/${f.size_mb}M (${esc(f.use_pct)})</span></div>`)
      .join("");

    $("sysinfo-grid").innerHTML = `
      <div class="panel">
        <div class="panel-head compact"><h3>硬件与系统</h3></div>
        <div class="kv-list">
          <div class="kv-row"><span class="kv-k">主机/架构</span><span class="kv-v tnum">${esc(d.hostname)} · ${esc(d.arch)}</span></div>
          <div class="kv-row"><span class="kv-k">系统</span><span class="kv-v tnum">${esc(d.os)}</span></div>
          <div class="kv-row"><span class="kv-k">内核</span><span class="kv-v tnum">${esc(d.kernel)}</span></div>
          <div class="kv-row"><span class="kv-k">虚拟化/时区</span><span class="kv-v tnum">${esc(d.virt)} · ${esc(d.timezone)}</span></div>
          <div class="kv-row"><span class="kv-k">CPU</span><span class="kv-v tnum">${esc(d.cpu_model)} (${d.cpu_cores}C ${esc(d.cpu_mhz)})</span></div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-head compact"><h3>网卡、DNS 与路由</h3></div>
        <div class="kv-list">
          ${ifaceHtml}
          <div class="kv-row"><span class="kv-k">DNS</span><span class="kv-v tnum">${esc((d.dns || []).join(", "))}</span></div>
          <div class="kv-row"><span class="kv-k">默认路由</span><span class="kv-v tnum">${esc((d.routes || [])[0] || "--")}</span></div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-head compact"><h3>内核参数与挂载点</h3></div>
        <div class="kv-list">${sysctlHtml}${fsHtml}</div>
      </div>
      <div class="panel">
        <div class="panel-head compact"><h3>已安装组件</h3></div>
        <div class="kv-list">${toolsHtml}</div>
      </div>
    `;
    renderProcsTable();
  }

  function renderProcsTable() {
    const q = ($("proc-filter").value || "").trim().toLowerCase();
    let list = state.lastProcs.slice();
    if (q) list = list.filter((p) => p.comm.toLowerCase().includes(q) || p.cmd.toLowerCase().includes(q));
    if (state.procSort === "cpu") list.sort((a, b) => b.cpu_pct - a.cpu_pct);
    else list.sort((a, b) => b.rss_mb - a.rss_mb);

    $("sysinfo-procs").innerHTML = `<table class="tbl">
      <thead><tr><th class="num">PID</th><th>用户</th><th>进程名</th><th class="num">CPU%</th><th class="num">RSS</th><th>运行时长</th><th>命令行</th></tr></thead>
      <tbody>${list
        .map(
          (p) => `<tr>
          <td class="num tnum">${p.pid}</td>
          <td>${esc(p.user)}</td>
          <td><strong>${esc(p.comm)}</strong></td>
          <td class="num tnum">${p.cpu_pct.toFixed(1)}%</td>
          <td class="num tnum">${p.rss_mb} MiB</td>
          <td class="tnum muted">${esc(p.etime)}</td>
          <td class="mono muted" style="max-width:480px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.cmd)}</td>
        </tr>`
        )
        .join("")}</tbody>
    </table>`;
  }

  /* Web SSH Terminal (with verified-OK local browser password remember & custom quick commands) */
  const SSH_PWD_STORE_KEY = "liteops_ssh_saved_v1";
  const SSH_CMD_STORE_KEY = "liteops_ssh_cmds_v1";
  const DEFAULT_SSH_CMDS = [
    { name: "内存与磁盘", cmd: "free -m && df -h /", autoEnter: true },
    { name: "服务状态", cmd: "systemctl status", autoEnter: true },
    { name: "监听端口", cmd: "ss -tulnp", autoEnter: true },
    { name: "Nginx 校验", cmd: "nginx -t", autoEnter: true },
  ];
  const ANSI_STRIP_RE = /\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;

  function loadSshQuickCmds() {
    try {
      const raw = localStorage.getItem(SSH_CMD_STORE_KEY);
      if (!raw) return DEFAULT_SSH_CMDS.map((x) => Object.assign({}, x));
      const arr = JSON.parse(raw);
      if (!Array.isArray(arr)) return DEFAULT_SSH_CMDS.map((x) => Object.assign({}, x));
      return arr
        .filter((x) => x && typeof x.name === "string" && typeof x.cmd === "string" && x.name.trim() && x.cmd.trim())
        .map((x) => ({ name: x.name.trim(), cmd: x.cmd, autoEnter: x.autoEnter !== false }));
    } catch (_) {
      return DEFAULT_SSH_CMDS.map((x) => Object.assign({}, x));
    }
  }

  function saveSshQuickCmds(list) {
    try {
      localStorage.setItem(SSH_CMD_STORE_KEY, JSON.stringify(list));
    } catch (_) {}
  }

  function renderSshQuickCmds() {
    const host = $("ssh-quick-list");
    if (!host) return;
    const cmds = loadSshQuickCmds();
    host.innerHTML = cmds
      .map(
        (c, idx) =>
          `<button type="button" class="btn btn-ghost btn-xs ssh-quick" data-cmd-idx="${idx}" title="${esc(c.cmd)}${c.autoEnter ? "" : "（仅输入，不自动回车）"}">${esc(c.name)}</button>`
      )
      .join("");
    host.querySelectorAll(".ssh-quick").forEach((b) => {
      b.onclick = () => {
        const item = cmds[Number(b.getAttribute("data-cmd-idx"))];
        if (!item) return;
        if (state.sshWs && state.sshWs.readyState === WebSocket.OPEN) {
          const payload = item.cmd + (item.autoEnter ? "\r" : "");
          state.sshWs.send(JSON.stringify({ type: "input", data: payload }));
          if (state.term) state.term.focus();
          toast(item.autoEnter ? `已发送：${item.name}` : `已填入命令行：${item.name}`, "ok");
        } else {
          toast("请先连接 SSH", "warn");
        }
      };
    });
  }

  function openSshCmdManagerModal() {
    const renderBody = () => {
      const cmds = loadSshQuickCmds();
      const listHtml = cmds.length
        ? cmds
            .map(
              (c, idx) => `<div class="cmd-mgr-item">
                <div class="cmd-mgr-info">
                  <div><strong>${esc(c.name)}</strong> <span class="badge">${c.autoEnter ? "自动回车" : "仅填入"}</span></div>
                  <div class="cmd-mgr-code mono">${esc(c.cmd)}</div>
                </div>
                <div class="btn-row">
                  <button type="button" class="btn btn-ghost btn-xs" data-cmd-edit="${idx}">编辑</button>
                  <button type="button" class="btn btn-danger btn-xs" data-cmd-del="${idx}">删除</button>
                </div>
              </div>`
            )
            .join("")
        : `<div class="muted" style="text-align:center;padding:18px">暂无快捷命令，请在上方添加</div>`;

      openModal(
        "自定义快捷命令",
        `<form id="ssh-cmd-form" class="cmd-mgr-form">
          <div class="cmd-mgr-row">
            <input id="cmd-inp-name" type="text" class="input input-sm" style="width:100%" maxlength="24" placeholder="按钮名称（如：WARP 日志）" required>
            <input id="cmd-inp-val" type="text" class="input input-sm mono" style="width:100%" maxlength="300" placeholder="命令内容（如：tail -n 30 /var/log/warp-gemini-watchdog.log）" required>
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
            <label class="ssh-check"><input id="cmd-inp-enter" type="checkbox" checked><span>点击后自动回车执行</span></label>
            <div class="btn-row">
              <button id="cmd-btn-cancel-edit" type="button" class="btn btn-ghost btn-sm hidden">取消编辑</button>
              <button id="cmd-btn-submit" type="submit" class="btn btn-primary btn-sm">添加命令</button>
            </div>
          </div>
        </form>
        <div class="cmd-mgr-list">${listHtml}</div>`,
        `<button id="cmd-btn-reset" type="button" class="btn btn-ghost btn-sm">恢复默认</button><button id="cmd-btn-done" type="button" class="btn btn-primary btn-sm">完成</button>`
      );

      let editIdx = -1;
      const nameEl = $("cmd-inp-name");
      const valEl = $("cmd-inp-val");
      const enterEl = $("cmd-inp-enter");
      const subBtn = $("cmd-btn-submit");
      const cancelBtn = $("cmd-btn-cancel-edit");

      $("ssh-cmd-form").onsubmit = (e) => {
        e.preventDefault();
        const name = nameEl.value.trim();
        const cmd = valEl.value.trim();
        if (!name || !cmd) return;
        const next = loadSshQuickCmds();
        const entry = { name, cmd, autoEnter: !!enterEl.checked };
        if (editIdx >= 0 && editIdx < next.length) {
          next[editIdx] = entry;
          toast(`已更新快捷命令：${name}`, "ok");
        } else {
          next.push(entry);
          toast(`已添加快捷命令：${name}`, "ok");
        }
        saveSshQuickCmds(next);
        renderSshQuickCmds();
        renderBody();
      };

      cancelBtn.onclick = () => {
        editIdx = -1;
        nameEl.value = "";
        valEl.value = "";
        enterEl.checked = true;
        subBtn.textContent = "添加命令";
        cancelBtn.classList.add("hidden");
      };

      $("modal-body").querySelectorAll("[data-cmd-edit]").forEach((btn) => {
        btn.onclick = () => {
          const i = Number(btn.getAttribute("data-cmd-edit"));
          const cur = loadSshQuickCmds()[i];
          if (!cur) return;
          editIdx = i;
          nameEl.value = cur.name;
          valEl.value = cur.cmd;
          enterEl.checked = cur.autoEnter !== false;
          subBtn.textContent = "保存修改";
          cancelBtn.classList.remove("hidden");
          nameEl.focus();
        };
      });

      $("modal-body").querySelectorAll("[data-cmd-del]").forEach((btn) => {
        btn.onclick = () => {
          const i = Number(btn.getAttribute("data-cmd-del"));
          const next = loadSshQuickCmds();
          const removed = next.splice(i, 1)[0];
          saveSshQuickCmds(next);
          renderSshQuickCmds();
          if (removed) toast(`已删除：${removed.name}`, "ok");
          renderBody();
        };
      });

      $("cmd-btn-reset").onclick = () => {
        localStorage.removeItem(SSH_CMD_STORE_KEY);
        renderSshQuickCmds();
        toast("已恢复默认快捷命令", "ok");
        renderBody();
      };
      $("cmd-btn-done").onclick = closeModal;
    };

    renderBody();
  }

  function sshTargetKey() {
    const user = ($("ssh-user") && $("ssh-user").value.trim()) || "root";
    const host = ($("ssh-host") && $("ssh-host").value.trim()) || "127.0.0.1";
    const port = parseInt(($("ssh-port") && $("ssh-port").value) || "22", 10) || 22;
    return `${user}@${host}:${port}`;
  }

  function loadSavedSshPasswords() {
    try {
      const raw = localStorage.getItem(SSH_PWD_STORE_KEY);
      const obj = raw ? JSON.parse(raw) : {};
      return obj && typeof obj === "object" ? obj : {};
    } catch (_) {
      return {};
    }
  }

  function saveSshPasswordLocal(key, pwd) {
    try {
      const map = loadSavedSshPasswords();
      map[key] = pwd;
      localStorage.setItem(SSH_PWD_STORE_KEY, JSON.stringify(map));
    } catch (_) {}
  }

  function deleteSshPasswordLocal(key) {
    try {
      const map = loadSavedSshPasswords();
      if (key in map) {
        delete map[key];
        localStorage.setItem(SSH_PWD_STORE_KEY, JSON.stringify(map));
      }
    } catch (_) {}
  }

  function syncSshSavedUI() {
    const passEl = $("ssh-pass");
    const remEl = $("ssh-remember");
    const fgtEl = $("btn-ssh-forget");
    if (!passEl || !remEl || !fgtEl) return;
    const key = sshTargetKey();
    const map = loadSavedSshPasswords();
    if (map[key]) {
      passEl.value = map[key];
      remEl.checked = true;
      fgtEl.classList.remove("hidden");
    } else {
      if (passEl.dataset.autofilled === "1") passEl.value = "";
      fgtEl.classList.add("hidden");
    }
    passEl.dataset.autofilled = map[key] ? "1" : "0";
  }

  function initSshTerminal() {
    syncSshSavedUI();
    renderSshQuickCmds();
    if (!state.term) {
      state.term = new window.MiniTerm($("ssh-terminal-host"), {
        onData: (data) => {
          const ws = state.sshWs;
          if (ws && ws.readyState === WebSocket.OPEN) {
            if (ws._awaitingPrompt) {
              for (let i = 0; i < data.length; i++) {
                const ch = data[i];
                const code = ch.charCodeAt(0);
                if (ch === "\r" || ch === "\n") {
                  if (ws._typedPwdBuf) {
                    ws._candidatePwd = ws._typedPwdBuf;
                  }
                  ws._typedPwdBuf = "";
                  ws._awaitingPrompt = false;
                } else if (ch === "\x7f" || ch === "\b") {
                  ws._typedPwdBuf = ws._typedPwdBuf.slice(0, -1);
                } else if (ch === "\x03") {
                  ws._typedPwdBuf = "";
                  ws._awaitingPrompt = false;
                } else if (code >= 32) {
                  ws._typedPwdBuf += ch;
                }
              }
            }
            ws.send(JSON.stringify({ type: "input", data }));
          }
        },
        onResize: (cols, rows) => {
          if (state.sshWs && state.sshWs.readyState === WebSocket.OPEN) {
            state.sshWs.send(JSON.stringify({ type: "resize", cols, rows }));
          }
        },
      });
      state.term.write(`\x1b[1;34m${state.siteTitle} Web SSH Terminal\x1b[0m\r\n`);
      state.term.write("默认连接本机 \x1b[32mroot@127.0.0.1:22\x1b[0m。可在上方输入密码并勾选「记住密码」（登录确认成功后保存于本地浏览器），或直接在终端内 \x1b[33mCtrl+V\x1b[0m 粘贴。\r\n");
    } else {
      state.term.fit();
      state.term.focus();
    }
  }

  function setSshStatus(connected, text) {
    state.sshConnected = connected;
    const b = $("ssh-status-badge");
    b.textContent = text;
    b.className = "badge " + (connected ? "badge-ok" : "badge");
    $("btn-ssh-connect").disabled = connected;
    $("btn-ssh-disconnect").disabled = !connected;
    setNavPill("nav-badge-ssh", connected ? "在线" : "", "ok");
  }

  function finalizeVerifiedSshPassword(ws) {
    if (!ws || ws._authVerified || !ws._candidatePwd) return;
    ws._authVerified = true;
    ws._verifiedPwd = ws._candidatePwd;
    ws._candidatePwd = "";
    const remEl = $("ssh-remember");
    if (remEl && remEl.checked) {
      const prev = loadSavedSshPasswords()[ws._targetKey];
      saveSshPasswordLocal(ws._targetKey, ws._verifiedPwd);
      const passEl = $("ssh-pass");
      if (passEl && sshTargetKey() === ws._targetKey) {
        passEl.value = ws._verifiedPwd;
        passEl.dataset.autofilled = "1";
        if ($("btn-ssh-forget")) $("btn-ssh-forget").classList.remove("hidden");
      }
      if (prev !== ws._verifiedPwd) {
        toast("SSH 登录成功，已记住密码（仅保存在本地浏览器）", "ok");
      }
    }
  }

  async function connectSsh() {
    initSshTerminal();
    disconnectSsh(false);
    const user = $("ssh-user").value.trim() || "root";
    const host = $("ssh-host").value.trim() || "127.0.0.1";
    const port = parseInt($("ssh-port").value, 10) || 22;
    const presetPass = ($("ssh-pass") && $("ssh-pass").value) || "";
    const targetKey = `${user}@${host}:${port}`;

    setSshStatus(false, "连接中...");
    toast(`正在连接 ${targetKey}...`, "info");
    const r = await api("api/v1/ssh/ticket", { method: "POST", body: { host, port, username: user } });
    if (!r.ok || !r.data.ticket) {
      setSshStatus(false, "连接失败");
      toast(r.data.error || "无法创建 SSH 会话", "err");
      return;
    }

    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const baseDir = location.pathname.endsWith("/") ? location.pathname : location.pathname + "/";
    const wsUrl = `${proto}//${location.host}${baseDir}api/v1/ssh/ws?ticket=${encodeURIComponent(r.data.ticket)}&cols=${state.term.cols}&rows=${state.term.rows}`;

    state.term.write(`\r\n\x1b[90m--- 正在连接 ${targetKey} ---\x1b[0m\r\n`);
    const ws = new WebSocket(wsUrl);
    ws._manualClose = false;
    ws._cleanExit = false;
    ws._targetKey = targetKey;
    ws._presetPass = presetPass;
    ws._outTail = "";
    ws._autoSent = false;
    ws._awaitingPrompt = false;
    ws._typedPwdBuf = "";
    ws._candidatePwd = "";
    ws._authVerified = false;
    ws._verifiedPwd = "";
    ws._saveTimer = null;
    state.sshWs = ws;

    ws.onopen = () => {
      setSshStatus(true, `已连接 ${user}@${host}`);
      toast(`SSH 已连接：${targetKey}`, "ok");
      state.term.fit();
      state.term.focus();
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "output" && msg.data) {
          state.term.write(msg.data);
          const clean = msg.data.replace(ANSI_STRIP_RE, "");
          ws._outTail = (ws._outTail + clean).slice(-400);

          if (/Permission denied|Authentication failed|please try again/i.test(clean)) {
            clearTimeout(ws._saveTimer);
            ws._saveTimer = null;
            ws._candidatePwd = "";
            ws._awaitingPrompt = false;
            if (ws._autoSent) {
              toast("SSH 密码认证失败，请核对或清除已保存的密码", "err");
            }
            return;
          }

          if (/(?:password|passphrase)[^:\r\n]*:\s*$/i.test(ws._outTail)) {
            clearTimeout(ws._saveTimer);
            ws._saveTimer = null;
            if (ws._presetPass && !ws._autoSent) {
              ws._autoSent = true;
              ws._candidatePwd = ws._presetPass;
              ws._awaitingPrompt = false;
              ws.send(JSON.stringify({ type: "input", data: ws._presetPass + "\r" }));
            } else {
              ws._awaitingPrompt = true;
              ws._typedPwdBuf = "";
            }
            return;
          }

          if (ws._candidatePwd && !ws._authVerified) {
            const trimmed = clean.trim();
            if (trimmed.length >= 2 && !/^(?:password|passphrase)/i.test(trimmed)) {
              clearTimeout(ws._saveTimer);
              ws._saveTimer = setTimeout(() => finalizeVerifiedSshPassword(ws), 350);
            }
          }
        } else if (msg.type === "exit") {
          clearTimeout(ws._saveTimer);
          ws._cleanExit = true;
          state.term.write(`\r\n\x1b[33m[SSH 会话已结束，退出码 ${msg.code}]\x1b[0m\r\n`);
          toast(`SSH 会话已结束（退出码 ${msg.code}）`, "info");
        }
      } catch (_) {}
    };
    ws.onerror = () => {
      if (ws._manualClose || ws._cleanExit) return;
      toast("WebSocket 连接异常，请重试", "err");
    };
    ws.onclose = () => {
      clearTimeout(ws._saveTimer);
      if (state.sshWs === ws) state.sshWs = null;
      setSshStatus(false, "已断开");
      if (!ws._manualClose && !ws._cleanExit) {
        state.term.write("\r\n\x1b[90m[连接已断开]\x1b[0m\r\n");
      }
    };
  }

  function disconnectSsh(manual) {
    const ws = state.sshWs;
    if (ws) {
      clearTimeout(ws._saveTimer);
      ws._manualClose = true;
      ws.onerror = null;
      ws.onmessage = null;
      ws.onclose = null;
      try {
        if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
          ws.close(1000, "user_disconnect");
        }
      } catch (_) {}
      state.sshWs = null;
      if (manual && state.term) {
        state.term.write("\r\n\x1b[90m[已主动断开 SSH 会话]\x1b[0m\r\n");
      }
    }
    setSshStatus(false, manual ? "已断开" : "未连接");
    if (manual) toast("已断开 SSH 连接", "ok");
  }

  /* History Charts, Security & Audit */
  function renderLineChart(containerId, points, series, maxHint, unit, heightPx) {
    const box = $(containerId);
    if (!box || !window.OpsCharts) return;
    window.OpsCharts.renderInteractiveLine(box, points, { series, maxHint, unit, height: heightPx });
  }

  function renderOverviewTrend() {
    const d = state.lastHist24;
    if (!d || !d.points) return;
    const pts = d.points;
    const isCpu = state.ovChartMode === "cpu";
    const memMax = (state.lastLive && state.lastLive.memory && state.lastLive.memory.total_mb) || 1024;
    const series = isCpu
      ? [
          { key: "cpu_pct", label: "CPU", color: "#3b82f6" },
          { key: "steal_pct", label: "Steal", color: "#f59e0b" },
        ]
      : [
          { key: "mem_used_mb", label: "已用内存", color: "#10b981" },
          { key: "mem_avail_mb", label: "可用内存", color: "#60a5fa" },
        ];
    const key = isCpu ? "cpu_pct" : "mem_used_mb";
    const unit = isCpu ? "%" : " MiB";
    if (pts.length) {
      const vals = pts.map((p) => Number(p[key] || 0));
      const latest = vals[vals.length - 1];
      const peak = Math.max(...vals);
      const statEl = $("ov-chart-stat");
      if (statEl) statEl.textContent = `当前 ${latest.toFixed(1)}${unit} · 峰值 ${peak.toFixed(1)}${unit}`;
    }
    renderLineChart("ov-chart-main", pts, series, isCpu ? 100 : memMax, isCpu ? "%" : "M", 210);
  }

  function renderAuditTrends() {
    const d = state.lastHistFull;
    if (!d || !d.points) return;
    const memMax = (state.lastLive && state.lastLive.memory && state.lastLive.memory.total_mb) || 1024;
    renderLineChart(
      "chart-cpu",
      d.points,
      [
        { key: "cpu_pct", label: "CPU", color: "#3b82f6" },
        { key: "steal_pct", label: "Steal", color: "#f59e0b" },
      ],
      100,
      "%",
      210
    );
    renderLineChart(
      "chart-mem",
      d.points,
      [
        { key: "mem_used_mb", label: "已用内存", color: "#10b981" },
        { key: "mem_avail_mb", label: "可用内存", color: "#60a5fa" },
      ],
      memMax,
      "M",
      210
    );
  }

  async function refreshHistory(rangeKey, overviewOnly) {
    if (!overviewOnly) {
      state.histRange = rangeKey;
      document.querySelectorAll(".hist-range").forEach((b) => b.classList.toggle("active", b.getAttribute("data-range") === rangeKey));
    }
    const r = await api(`api/v1/metrics/history?range=${encodeURIComponent(rangeKey)}`);
    if (!r.ok) return;
    const d = r.data;
    if (overviewOnly) {
      state.lastHist24 = d;
      renderOverviewTrend();
      return;
    }
    state.lastHistFull = d;
    if (state.modules.warp) {
      const wu = d.warp_uptime_pct != null ? `${d.warp_uptime_pct}%` : "--";
      const gu = d.gemini_unlock_pct != null ? `${d.gemini_unlock_pct}%` : "--";
      $("hist-summary").textContent = `${d.sample_count} 个采样点 · WARP 在线 ${wu} · 解锁率 ${gu}`;
    } else {
      $("hist-summary").textContent = `${d.sample_count} 个采样点 · 30 天自动滚动`;
    }
    renderAuditTrends();
  }

  async function refreshSecurity(force) {
    try {
      const r = await api("api/v1/security/overview" + (force ? "?force=1" : ""));
      if (!r.ok) return;
      const d = r.data;
      state.lastSec = d;

      const c = d.cert || {};
      const certPill = $("ov-cert-pill");
      if (certPill) {
        if (c.configured && c.days_left != null) {
          certPill.textContent = `SSL 剩 ${c.days_left}天`;
          certPill.className = "badge tnum " + (c.warn ? "badge-warn" : "badge-ok");
        } else {
          certPill.textContent = "未配证书";
          certPill.className = "badge tnum";
        }
      }

      const f2b = d.fail2ban || {};
      const ports = d.port_matrix || [];
      const listeningCnt = ports.filter((p) => p.listening).length;
      const ovSec = $("ov-sec-body");
      if (ovSec) {
        ovSec.innerHTML = `<div class="kv-list">
          <div class="kv-row"><span class="kv-k">关键端口监听</span><span class="kv-v"><span class="badge ${listeningCnt === ports.length ? "badge-ok" : "badge-err"} tnum">${listeningCnt}/${ports.length} 正常</span></span></div>
          <div class="kv-row"><span class="kv-k">SSL 证书</span><span class="kv-v tnum"><span class="badge ${!c.configured ? "" : c.warn ? "badge-warn" : "badge-ok"}">${c.configured && c.days_left != null ? `剩 ${c.days_left} 天` : "未配置"}</span></span></div>
          <div class="kv-row"><span class="kv-k">fail2ban 封禁</span><span class="kv-v tnum">${f2b.installed ? `当前 ${f2b.sshd_banned_now || 0} · 累计 ${f2b.sshd_banned_total || 0}` : "未安装"}</span></div>
          <div class="kv-row"><span class="kv-k">近 24h SSH 失败尝试</span><span class="kv-v tnum">${d.ssh_failed_24h || 0} 次</span></div>
        </div>`;
      }

      $("sec-ports").innerHTML = `<table class="tbl">
        <thead><tr><th>端口</th><th>协议</th><th>状态</th><th>进程</th><th>用途说明</th></tr></thead>
        <tbody>${ports
          .map(
            (p) => `<tr>
            <td class="tnum"><strong>${p.port}</strong></td>
            <td class="tnum">${esc(p.proto)}</td>
            <td><span class="badge ${p.listening ? "badge-ok" : "badge-err"}">${p.listening ? "监听中" : "未监听"}</span></td>
            <td class="muted">${esc(p.process || "-")}</td>
            <td>${esc(p.role)}<div class="muted">${esc(p.note)}</div></td>
          </tr>`
          )
          .join("")}</tbody>
      </table>`;

      const cronsHtml = (d.crons || [])
        .map(
          (cr) => `<div class="kv-row">
          <span class="kv-k tnum">${esc(cr.name)} <span class="badge ${cr.exists ? "badge-ok" : "badge-err"}">${esc(cr.schedule || "无")}</span></span>
          <span class="kv-v muted">${esc(cr.desc)}</span>
        </div>`
        )
        .join("");
      $("sec-meta").innerHTML = `<div class="kv-list">
        <div class="kv-row"><span class="kv-k">SSL 证书有效期</span><span class="kv-v tnum"><span class="badge ${!c.configured ? "" : c.warn ? "badge-warn" : "badge-ok"}">${c.configured && c.days_left != null ? `剩 ${c.days_left} 天 (${c.hours_left}h)` : "未配置"}</span> ${c.short_lived ? "短期证书" : ""}</span></div>
        <div class="kv-row"><span class="kv-k">证书到期时间</span><span class="kv-v tnum">${esc(c.not_after || "--")}</span></div>
        <div class="kv-row"><span class="kv-k">fail2ban (sshd)</span><span class="kv-v tnum">${f2b.installed ? `当前封禁 ${f2b.sshd_banned_now} · 累计 ${f2b.sshd_banned_total}` : "未安装"}</span></div>
        <div class="kv-row"><span class="kv-k">近 24h SSH 失败尝试</span><span class="kv-v tnum">${d.ssh_failed_24h || 0} 次</span></div>
        ${cronsHtml}
      </div>`;
      renderGlobalAlerts();
    } catch (_) {}
  }

  async function refreshAudit() {
    const r = await api("api/v1/audit?limit=60");
    if (!r.ok) return;
    const logs = r.data.logs || [];
    $("audit-table-wrap").innerHTML = `<table class="tbl">
      <thead><tr><th>时间</th><th>来源 IP</th><th>动作</th><th>目标</th><th>结果</th><th>详情</th></tr></thead>
      <tbody>${logs
        .map(
          (x) => `<tr>
          <td class="tnum muted">${fmtTime(x.ts)}</td>
          <td class="tnum">${esc(x.ip)}</td>
          <td>${esc(x.action)}</td>
          <td class="tnum">${esc(x.target)}</td>
          <td><span class="badge ${x.ok ? "badge-ok" : "badge-err"}">${x.ok ? "成功" : "失败"}</span></td>
          <td class="muted">${esc(x.detail)}</td>
        </tr>`
        )
        .join("") || `<tr><td colspan="6" class="muted">暂无记录</td></tr>`}</tbody>
    </table>`;
  }

  /* Event Wiring */
  function bindEvents() {
    $("login-form").onsubmit = async (e) => {
      e.preventDefault();
      const errEl = $("login-error");
      errEl.classList.add("hidden");
      $("login-submit").disabled = true;
      try {
        const r = await api("api/v1/auth/login", { method: "POST", body: { password: $("login-password").value } });
        if (r.ok && r.data.ok) {
          $("login-password").value = "";
          await checkSession();
        } else {
          errEl.textContent = r.data.error || "登录失败";
          errEl.classList.remove("hidden");
        }
      } catch (err) {
        errEl.textContent = "网络请求失败：" + err.message;
        errEl.classList.remove("hidden");
      } finally {
        $("login-submit").disabled = false;
      }
    };

    $("btn-settings").onclick = (e) => { e.stopPropagation(); toggleSettingsPopover(); };
    $("btn-settings-mobile").onclick = (e) => { e.stopPropagation(); toggleSettingsPopover(); };
    $("btn-poll-pill").onclick = (e) => { e.stopPropagation(); toggleSettingsPopover(); };
    $("sp-close").onclick = () => toggleSettingsPopover(false);
    $("btn-logout-rail").onclick = doLogout;
    $("btn-logout-pop").onclick = doLogout;

    document.querySelectorAll(".sp-theme").forEach((b) => {
      b.onclick = () => {
        const val = b.getAttribute("data-theme-val");
        applyTheme(val);
        const label = val === "system" ? "跟随系统" : val === "dark" ? "深色" : "浅色";
        toast(`外观已切换为${label}`, "ok");
      };
    });
    document.querySelectorAll(".sp-poll").forEach((b) => {
      b.onclick = () => setPollInterval(b.getAttribute("data-poll-val"), true);
    });
    $("sp-ip-mask").onclick = () => setIpMask(!state.maskIp, true);

    document.addEventListener("click", (e) => {
      const pop = $("settings-popover");
      if (!pop || pop.classList.contains("hidden")) return;
      if (!pop.contains(e.target) && !e.target.closest("#btn-settings") && !e.target.closest("#btn-settings-mobile") && !e.target.closest("#btn-poll-pill")) {
        toggleSettingsPopover(false);
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        toggleSettingsPopover(false);
        closeModal();
      }
    });

    document.querySelectorAll("[data-ovchart]").forEach((b) => {
      b.onclick = () => {
        state.ovChartMode = b.getAttribute("data-ovchart");
        document.querySelectorAll("[data-ovchart]").forEach((x) => x.classList.toggle("active", x === b));
        renderOverviewTrend();
      };
    });

    let resizeT = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeT);
      resizeT = setTimeout(() => {
        if (!state.authenticated) return;
        if (state.tab === "overview") renderOverviewTrend();
        else if (state.tab === "users" && state.lastAbuse) renderTrafficBars(state.lastAbuse.buckets || [], state.lastAbuse.range);
        else if (state.tab === "audit") renderAuditTrends();
      }, 150);
    });

    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") stopPolling();
      else if (state.authenticated) {
        routeFromHash();
        startPolling();
      }
    });

    window.addEventListener("hashchange", () => {
      if (state.authenticated) routeFromHash();
    });

    $("modal-close").onclick = closeModal;
    $("modal-backdrop").onclick = (e) => {
      if (e.target === $("modal-backdrop")) closeModal();
    };

    const runWarpProbe = (btn) =>
      withBtnFeedback(
        btn,
        "正在探测 WARP 出口状态...",
        () => {
          const w = state.lastWarp;
          if (w && w.throttled) return "";
          return w ? `WARP 已刷新：${w.gemini_cc || w.cf_loc || "OK"} (${w.endpoint || "--"})` : "WARP 状态已刷新";
        },
        () => refreshWarp(true)
      );
    $("ov-warp-probe").onclick = () => runWarpProbe($("ov-warp-probe"));
    $("btn-warp-probe").onclick = () => runWarpProbe($("btn-warp-probe"));
    $("ov-warp-heal").onclick = () => confirmModal("切换 WARP 节点", "将运行已配置的 WARP 巡检脚本，在地区异常时自动切换 Endpoint。确认执行？", triggerWarpHeal);
    $("btn-warp-heal").onclick = () => confirmModal("切换 WARP 节点", "将运行已配置的 WARP 巡检脚本，在地区异常时自动切换 Endpoint。确认执行？", triggerWarpHeal);
    $("btn-warp-logs").onclick = () => withBtnFeedback($("btn-warp-logs"), "正在刷新巡检日志...", "巡检日志已刷新", () => refreshWarpLogs());

    $("ov-sync-sub").onclick = () => { toast("正在提交同步任务...", "info"); triggerSyncSub(); };
    $("btn-users-sync").onclick = () => { toast("正在提交同步任务...", "info"); triggerSyncSub(); };
    $("btn-users-refresh").onclick = () =>
      withBtnFeedback($("btn-users-refresh"), "正在刷新用户与流量数据...", "用户与 IP 数据已刷新", async () => {
        await Promise.all([refreshUsers(true), refreshAbuseAnalytics()]);
      });
    $("btn-users-sample").onclick = () =>
      withBtnFeedback(
        $("btn-users-sample"),
        "正在采集活跃 IP 与流量增量...",
        (r) => (r && r.ok && r.data.ok ? `采集完成（新增 ${r.data.inserted} 条记录）` : ""),
        async () => {
          const r = await api("api/v1/users/sample-now", { method: "POST" });
          if (!r.ok || !r.data.ok) throw new Error(r.data.error || "采集失败");
          await Promise.all([refreshUsers(true), refreshAbuseAnalytics()]);
          return r;
        }
      );

    $("abuse-email-filter").onchange = (e) => {
      state.abuseEmail = e.target.value;
      renderUsageDonutPanel();
      withBtnFeedback(null, "正在筛选...", `已切换：${state.abuseEmail === "all" ? "全部账号" : state.abuseEmail}`, () => refreshAbuseAnalytics());
    };
    $("btn-donut-reset").onclick = () => {
      state.abuseEmail = "all";
      $("abuse-email-filter").value = "all";
      renderUsageDonutPanel();
      withBtnFeedback(null, "正在加载全部账号...", "已显示全部账号", () => refreshAbuseAnalytics());
    };
    document.querySelectorAll(".abuse-range").forEach((b) => {
      b.onclick = () => {
        state.abuseRange = b.getAttribute("data-arange");
        document.querySelectorAll(".abuse-range").forEach((x) => x.classList.toggle("active", x === b));
        withBtnFeedback(null, `正在加载 ${b.textContent} 数据...`, `已切换至 ${b.textContent}`, () => refreshAbuseAnalytics());
      };
    });
    $("btn-toggle-ip-mask").onclick = () => setIpMask(!state.maskIp, true);

    $("btn-svc-refresh").onclick = () =>
      withBtnFeedback(
        $("btn-svc-refresh"),
        "正在刷新服务状态...",
        () => {
          const s = state.lastServices;
          return s ? `服务状态已刷新（${s.ok_count}/${s.total_count} 运行中）` : "服务状态已刷新";
        },
        () => refreshServices()
      );
    $("clash-profile-select").onchange = (e) =>
      withBtnFeedback(null, "正在读取配置...", `已加载 ${e.target.value}`, () => loadClashProfile(e.target.value));
    $("btn-clash-reload").onclick = () =>
      withBtnFeedback($("btn-clash-reload"), "正在重新读取...", "配置已重新读取", () => loadClashProfile(state.clashProfile));
    $("btn-clash-save").onclick = saveClashProfile;

    document.querySelectorAll(".subtab").forEach((btn) => {
      btn.onclick = () => {
        state.serverSubtab = btn.getAttribute("data-subtab");
        document.querySelectorAll(".subtab").forEach((b) => b.classList.toggle("active", b === btn));
        $("sub-files").classList.toggle("hidden", state.serverSubtab !== "files");
        $("file-quick-chips").classList.toggle("hidden", state.serverSubtab !== "files");
        $("sub-sysinfo").classList.toggle("hidden", state.serverSubtab !== "sysinfo");
        if (state.serverSubtab === "files") initFileIde();
        else refreshServerInfo();
      };
    });
    $("btn-tree-refresh").onclick = () =>
      withBtnFeedback($("btn-tree-refresh"), "正在刷新目录...", "目录已刷新", async () => {
        state.treeCache = {};
        await selectTreeRoot(state.treeRootPath);
      });
    $("file-filter").oninput = renderFileEntries;
    $("file-sort").onchange = (e) => {
      state.fileSort = e.target.value;
      renderFileEntries();
      toast(`已切换排序：${e.target.options[e.target.selectedIndex].text}`, "ok");
    };
    $("btn-file-copy").onclick = async () => {
      try {
        await navigator.clipboard.writeText(state.previewRawText);
        toast("内容已复制", "ok");
      } catch (_) {
        toast("复制失败", "err");
      }
    };
    $("btn-file-zoom").onclick = () => {
      openModal(
        state.selectedFilePath,
        `<div class="code-viewer mono" style="height:100%">${renderNumberedCode(state.previewRawText)}</div>`,
        null,
        true
      );
    };
    $("btn-sysinfo-refresh").onclick = () =>
      withBtnFeedback($("btn-sysinfo-refresh"), "正在刷新系统信息...", "系统与进程信息已刷新", () => refreshServerInfo());
    $("proc-filter").oninput = renderProcsTable;
    document.querySelectorAll(".proc-sort").forEach((b) => {
      b.onclick = () => {
        state.procSort = b.getAttribute("data-psort");
        document.querySelectorAll(".proc-sort").forEach((x) => x.classList.toggle("active", x === b));
        renderProcsTable();
        toast(`已按 ${b.textContent} 排序`, "ok");
      };
    });

    $("btn-ssh-connect").onclick = connectSsh;
    ["ssh-user", "ssh-host", "ssh-port"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("change", syncSshSavedUI);
    });
    if ($("ssh-pass")) {
      $("ssh-pass").addEventListener("input", () => {
        $("ssh-pass").dataset.autofilled = "0";
      });
      $("ssh-pass").addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          connectSsh();
        }
      });
    }
    if ($("ssh-remember")) {
      $("ssh-remember").onchange = () => {
        const key = sshTargetKey();
        if (!$("ssh-remember").checked) {
          const had = !!loadSavedSshPasswords()[key];
          deleteSshPasswordLocal(key);
          if (had) {
            if ($("ssh-pass")) {
              $("ssh-pass").value = "";
              $("ssh-pass").dataset.autofilled = "0";
            }
            if ($("btn-ssh-forget")) $("btn-ssh-forget").classList.add("hidden");
            toast("已清除当前主机保存的密码", "ok");
          }
        } else {
          const ws = state.sshWs;
          if (ws && ws._authVerified && ws._verifiedPwd && ws._targetKey === key) {
            saveSshPasswordLocal(key, ws._verifiedPwd);
            if ($("ssh-pass")) {
              $("ssh-pass").value = ws._verifiedPwd;
              $("ssh-pass").dataset.autofilled = "1";
            }
            if ($("btn-ssh-forget")) $("btn-ssh-forget").classList.remove("hidden");
            toast("已记住当前主机密码（仅保存在本地浏览器）", "ok");
          } else {
            toast("将在本次 SSH 登录确认成功后自动记住密码", "info");
          }
        }
      };
    }
    if ($("btn-ssh-forget")) {
      $("btn-ssh-forget").onclick = () => {
        const key = sshTargetKey();
        deleteSshPasswordLocal(key);
        if ($("ssh-pass")) {
          $("ssh-pass").value = "";
          $("ssh-pass").dataset.autofilled = "0";
        }
        if ($("ssh-remember")) $("ssh-remember").checked = false;
        $("btn-ssh-forget").classList.add("hidden");
        toast("已清除当前主机保存的密码", "ok");
      };
    }
    $("btn-ssh-paste").onclick = async () => {
      if (!state.sshWs || state.sshWs.readyState !== WebSocket.OPEN) {
        toast("请先点击「连接」", "warn");
        return;
      }
      try {
        const txt = await navigator.clipboard.readText();
        if (txt && state.term) {
          state.term.pasteText(txt);
          toast("已粘贴到终端", "ok");
        } else {
          toast("剪贴板为空", "warn");
        }
      } catch (_) {
        toast("请直接点击终端区域后按 Ctrl+V 粘贴", "warn");
        if (state.term) state.term.focus();
      }
    };
    $("btn-ssh-disconnect").onclick = () => disconnectSsh(true);
    $("btn-ssh-clear").onclick = () => {
      if (state.term) {
        state.term.clear();
        toast("终端已清屏", "ok");
      }
    };
    if ($("btn-ssh-cmd-manage")) {
      $("btn-ssh-cmd-manage").onclick = openSshCmdManagerModal;
    }
    document.querySelectorAll(".ssh-key").forEach((b) => {
      b.onclick = () => {
        const key = b.getAttribute("data-key");
        if (state.sshWs && state.sshWs.readyState === WebSocket.OPEN) {
          state.sshWs.send(JSON.stringify({ type: "input", data: key }));
          if (state.term) state.term.focus();
        } else {
          toast("请先连接 SSH", "warn");
        }
      };
    });

    document.querySelectorAll(".hist-range").forEach((btn) => {
      btn.onclick = () =>
        withBtnFeedback(null, `正在加载 ${btn.textContent} 趋势...`, `已切换至 ${btn.textContent}`, () =>
          refreshHistory(btn.getAttribute("data-range"), false)
        );
    });
    $("btn-sec-refresh").onclick = () =>
      withBtnFeedback($("btn-sec-refresh"), "正在检查端口与证书...", "安全状态已刷新", () => refreshSecurity(true));
    $("btn-audit-refresh").onclick = () =>
      withBtnFeedback($("btn-audit-refresh"), "正在刷新操作记录...", "操作记录已刷新", () => refreshAudit());
  }

  initTheme();
  bindEvents();
  checkSession();
})();
