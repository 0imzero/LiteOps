/* Zero-CDN Interactive 1:1 Native-Scale SVG Chart Engine */
(function (global) {
  "use strict";

  const PALETTE = ["#3b82f6", "#10b981", "#f59e0b", "#8b5cf6", "#06b6d4", "#ec4899", "#f97316", "#14b8a6"];

  function userMeta(email, idx, labelMap) {
    const label = (labelMap && labelMap[email]) || email;
    return { color: PALETTE[idx % PALETTE.length], label };
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function fmtBytes(b) {
    const n = Number(b || 0);
    if (n < 1024) return n + " B";
    if (n < 1024 ** 2) return (n / 1024).toFixed(1) + " KB";
    if (n < 1024 ** 3) return (n / 1024 ** 2).toFixed(1) + " MB";
    if (n < 1024 ** 4) return (n / 1024 ** 3).toFixed(2) + " GB";
    return (n / 1024 ** 4).toFixed(2) + " TB";
  }

  function fmtTs(ts, mode) {
    const d = new Date(Number(ts) * 1000);
    const p = (x) => String(x).padStart(2, "0");
    if (mode === "date") return `${p(d.getMonth() + 1)}-${p(d.getDate())}`;
    if (mode === "time") return `${p(d.getHours())}:${p(d.getMinutes())}`;
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  let tipEl = null;
  function getTip() {
    if (!tipEl) {
      tipEl = document.createElement("div");
      tipEl.className = "chart-tooltip hidden";
      document.body.appendChild(tipEl);
    }
    return tipEl;
  }
  function showTip(ev, html) {
    const t = getTip();
    t.innerHTML = html;
    t.classList.remove("hidden");
    const pad = 14;
    const w = t.offsetWidth || 190;
    const h = t.offsetHeight || 76;
    let x = ev.clientX + pad;
    let y = ev.clientY - h - 10;
    if (x + w > window.innerWidth - 10) x = ev.clientX - w - pad;
    if (y < 10) y = ev.clientY + pad;
    t.style.left = x + "px";
    t.style.top = y + "px";
  }
  function hideTip() {
    if (tipEl) tipEl.classList.add("hidden");
  }

  function measureWidth(container, fallback) {
    const rect = container.getBoundingClientRect();
    if (rect && rect.width >= 200) return Math.floor(rect.width - 20);
    return fallback || 560;
  }

  function renderInteractiveLine(container, points, opts) {
    if (!container) return;
    if (!points || points.length < 2) {
      container.innerHTML = `<div class="chart-empty muted">采样数据积累中</div>`;
      return;
    }
    const series = opts.series || [{ key: opts.field, label: opts.label || "", color: opts.color || "#3b82f6" }];
    const unit = opts.unit || "";
    const w = measureWidth(container, 620);
    const h = opts.height || 200;
    const padL = 48, padR = 14, padT = 14, padB = 26;
    const plotW = Math.max(120, w - padL - padR);
    const plotH = Math.max(80, h - padT - padB);

    let maxV = opts.maxHint || 10;
    points.forEach((p) => {
      series.forEach((s) => {
        const v = Number(p[s.key] || 0);
        if (v > maxV) maxV = v;
      });
    });
    if (unit === "%" && maxV <= 100) maxV = 100;
    else maxV = Math.ceil((maxV * 1.12) / 10) * 10;

    const minT = points[0].ts;
    const maxT = points[points.length - 1].ts;
    const spanT = Math.max(1, maxT - minT);

    const xOf = (ts) => padL + ((ts - minT) / spanT) * plotW;
    const yOf = (v) => padT + plotH - (v / maxV) * plotH;

    let grids = "";
    for (let i = 0; i <= 4; i++) {
      const val = (maxV * (4 - i)) / 4;
      const y = padT + (plotH * i) / 4;
      grids += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="var(--border)" stroke-dasharray="${i === 4 ? "" : "3,3"}"/>`;
      grids += `<text x="${padL - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--muted)" font-size="11" font-family="var(--font-sans)" style="font-variant-numeric:tabular-nums">${val.toFixed(val >= 100 || Number.isInteger(val) ? 0 : 1)}${unit}</text>`;
    }

    const tickCnt = w > 520 ? 5 : 3;
    let xTicks = "";
    for (let i = 0; i <= tickCnt; i++) {
      const ts = minT + (spanT * i) / tickCnt;
      const x = xOf(ts);
      const anchor = i === 0 ? "start" : i === tickCnt ? "end" : "middle";
      const lbl = spanT <= 90000 ? fmtTs(ts, "time") : fmtTs(ts, "full");
      xTicks += `<text x="${x.toFixed(1)}" y="${h - 6}" text-anchor="${anchor}" fill="var(--muted)" font-size="11" font-family="var(--font-sans)" style="font-variant-numeric:tabular-nums">${lbl}</text>`;
    }

    const uid = "lg_" + Math.random().toString(36).slice(2, 8);
    let defs = "";
    let paths = "";
    series.forEach((s, idx) => {
      const coords = points.map((p) => [xOf(p.ts), yOf(Number(p[s.key] || 0))]);
      const lineD = coords.map((c, i) => (i === 0 ? "M" : "L") + c[0].toFixed(1) + "," + c[1].toFixed(1)).join(" ");
      if (idx === 0) {
        defs += `<linearGradient id="${uid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${s.color}" stop-opacity="0.26"/><stop offset="100%" stop-color="${s.color}" stop-opacity="0.01"/></linearGradient>`;
        const areaD = `${lineD} L${coords[coords.length - 1][0].toFixed(1)},${(padT + plotH).toFixed(1)} L${coords[0][0].toFixed(1)},${(padT + plotH).toFixed(1)} Z`;
        paths += `<path d="${areaD}" fill="url(#${uid})"/>`;
      }
      paths += `<path d="${lineD}" fill="none" stroke="${s.color}" stroke-width="${idx === 0 ? 2 : 1.5}" stroke-linejoin="round" ${idx > 0 ? 'stroke-dasharray="4,3"' : ""}/>`;
    });

    const legend = series.length > 1
      ? `<div class="chart-legend">${series.map((s) => `<span class="chart-legend-tag"><span class="ct-dot" style="background:${s.color}"></span>${esc(s.label)}</span>`).join("")}</div>`
      : "";

    container.innerHTML = `${legend}<svg class="ichart-svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" style="width:100%;height:${h}px">
      <defs>${defs}</defs>
      ${grids}
      ${xTicks}
      ${paths}
      <line class="ichart-cross" x1="0" y1="${padT}" x2="0" y2="${padT + plotH}" stroke="var(--accent)" stroke-opacity="0.6" stroke-width="1" stroke-dasharray="3,2" style="display:none"/>
      <g class="ichart-dots"></g>
      <rect class="ichart-hit" x="${padL}" y="${padT}" width="${plotW}" height="${plotH}" fill="transparent" style="cursor:crosshair"/>
    </svg>`;

    const svg = container.querySelector("svg");
    const cross = svg.querySelector(".ichart-cross");
    const dotsG = svg.querySelector(".ichart-dots");
    const hit = svg.querySelector(".ichart-hit");

    hit.addEventListener("mousemove", (ev) => {
      const rect = svg.getBoundingClientRect();
      const relX = ((ev.clientX - rect.left) / rect.width) * w;
      const ratio = Math.max(0, Math.min(1, (relX - padL) / plotW));
      const targetTs = minT + ratio * spanT;
      let lo = 0, hi = points.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (points[mid].ts < targetTs) lo = mid + 1;
        else hi = mid;
      }
      if (lo > 0 && Math.abs(points[lo - 1].ts - targetTs) < Math.abs(points[lo].ts - targetTs)) lo--;
      const pt = points[lo];
      const cx = xOf(pt.ts);
      cross.setAttribute("x1", cx.toFixed(1));
      cross.setAttribute("x2", cx.toFixed(1));
      cross.style.display = "";

      let dotHtml = "";
      let tipRows = `<div class="ct-title mono">${fmtTs(pt.ts)}</div>`;
      series.forEach((s) => {
        const v = Number(pt[s.key] || 0);
        const cy = yOf(v);
        dotHtml += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.2" fill="${s.color}" stroke="var(--surface)" stroke-width="1.8"/>`;
        tipRows += `<div class="ct-row"><span><span class="ct-dot" style="background:${s.color}"></span>${esc(s.label)}</span><strong class="mono">${v.toFixed(1)}${unit}</strong></div>`;
      });
      if (pt.gemini_cc) {
        tipRows += `<div class="ct-row"><span><span class="ct-dot" style="background:${pt.warp_ok ? "#10b981" : "#ef4444"}"></span>Gemini</span><strong class="mono">${esc(pt.gemini_cc)}</strong></div>`;
      }
      dotsG.innerHTML = dotHtml;
      showTip(ev, tipRows);
    });

    hit.addEventListener("mouseleave", () => {
      cross.style.display = "none";
      dotsG.innerHTML = "";
      hideTip();
    });
  }

  function renderStackedTrafficBars(container, buckets, rangeKey, labelMap) {
    if (!container) return;
    if (!buckets || !buckets.length) {
      container.innerHTML = `<div class="chart-empty muted">暂无时段流量数据</div>`;
      return;
    }

    const emailSet = new Set(Object.keys(labelMap || {}));
    buckets.forEach((b) => Object.keys(b.by_email || {}).forEach((e) => emailSet.add(e)));
    const emails = Array.from(emailSet);
    const hidden = new Set();

    function draw() {
      const w = measureWidth(container, 620);
      const h = 205;
      const padL = 70, padR = 14, padT = 14, padB = 26;
      const plotW = Math.max(120, w - padL - padR);
      const plotH = h - padT - padB;

      const totals = buckets.map((b) => {
        let sum = 0;
        emails.forEach((em) => {
          if (!hidden.has(em)) sum += Number((b.by_email && b.by_email[em]) || 0);
        });
        return sum;
      });
      const maxV = Math.max(1024 * 1024, ...totals) * 1.15;

      let grids = "";
      for (let i = 0; i <= 3; i++) {
        const val = (maxV * (3 - i)) / 3;
        const y = padT + (plotH * i) / 3;
        grids += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="var(--border)" stroke-dasharray="${i === 3 ? "" : "3,3"}"/>`;
        grids += `<text x="${padL - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--muted)" font-size="11" font-family="var(--font-sans)" style="font-variant-numeric:tabular-nums">${fmtBytes(val)}</text>`;
      }

      const n = buckets.length;
      const step = plotW / n;
      const barW = Math.max(6, Math.min(26, step * 0.65));
      const labelEvery = Math.max(1, Math.ceil(n / (w > 540 ? 6 : 4)));
      const tsMode = rangeKey === "30d" ? "date" : "time";

      let bars = "";
      let xTicks = "";
      buckets.forEach((b, i) => {
        const cx = padL + i * step + step / 2;
        const x = cx - barW / 2;
        let curY = padT + plotH;

        bars += `<rect class="bar-col-bg" data-idx="${i}" x="${(padL + i * step).toFixed(1)}" y="${padT}" width="${step.toFixed(1)}" height="${plotH}" fill="transparent"/>`;

        let drewAny = false;
        emails.forEach((em, eIdx) => {
          if (hidden.has(em)) return;
          const v = Number((b.by_email && b.by_email[em]) || 0);
          if (v <= 0) return;
          drewAny = true;
          const bh = Math.max(3, (v / maxV) * plotH);
          curY -= bh;
          const meta = userMeta(em, eIdx, labelMap);
          bars += `<rect x="${x.toFixed(1)}" y="${curY.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${meta.color}" pointer-events="none"/>`;
        });
        if (!drewAny) {
          bars += `<rect x="${x.toFixed(1)}" y="${(padT + plotH - 2).toFixed(1)}" width="${barW.toFixed(1)}" height="2" rx="1" fill="var(--border)" pointer-events="none"/>`;
        }

        if (i % labelEvery === 0 || i === n - 1) {
          const anchor = i === 0 ? "start" : i === n - 1 ? "end" : "middle";
          xTicks += `<text x="${cx.toFixed(1)}" y="${h - 6}" text-anchor="${anchor}" fill="var(--muted)" font-size="11" font-family="var(--font-sans)" style="font-variant-numeric:tabular-nums">${fmtTs(b.bucket_ts, tsMode)}</text>`;
        }
      });

      const legendHtml = emails
        .map((em, idx) => {
          const meta = userMeta(em, idx, labelMap);
          const off = hidden.has(em);
          return `<button type="button" class="chart-legend-btn ${off ? "off" : ""}" data-em="${esc(em)}"><span class="ct-dot" style="background:${meta.color}"></span>${esc(meta.label)}</button>`;
        })
        .join("");

      container.innerHTML = `<div class="chart-legend">${legendHtml}</div>
        <svg class="ichart-svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" style="width:100%;height:${h}px">
          ${grids}${xTicks}${bars}
        </svg>`;

      container.querySelectorAll(".chart-legend-btn").forEach((btn) => {
        btn.onclick = () => {
          const em = btn.getAttribute("data-em");
          if (hidden.has(em)) hidden.delete(em);
          else hidden.add(em);
          draw();
        };
      });

      container.querySelectorAll(".bar-col-bg").forEach((rect) => {
        rect.addEventListener("mouseenter", () => rect.setAttribute("fill", "rgba(59,130,246,0.09)"));
        rect.addEventListener("mouseleave", () => {
          rect.setAttribute("fill", "transparent");
          hideTip();
        });
        rect.addEventListener("mousemove", (ev) => {
          const idx = Number(rect.getAttribute("data-idx"));
          const b = buckets[idx];
          const tot = totals[idx];
          let html = `<div class="ct-title mono">${fmtTs(b.bucket_ts)}</div>`;
          html += `<div class="ct-row"><span>总流量</span><strong class="mono">${fmtBytes(tot)}</strong></div>`;
          emails.forEach((em, eIdx) => {
            if (hidden.has(em)) return;
            const v = Number((b.by_email && b.by_email[em]) || 0);
            if (v > 0) {
              const meta = userMeta(em, eIdx, labelMap);
              html += `<div class="ct-row"><span><span class="ct-dot" style="background:${meta.color}"></span>${esc(meta.label)}</span><strong class="mono">${fmtBytes(v)}</strong></div>`;
            }
          });
          if (b.unique_ips > 0) {
            html += `<div class="ct-row"><span class="muted">活跃 IP</span><strong class="mono">${b.unique_ips} 个</strong></div>`;
          }
          showTip(ev, html);
        });
      });
    }

    draw();
  }

  function renderUsageDonut(container, users, trackedByEmail, selectedEmail, onSelectEmail) {
    if (!container) return;
    if (!users || !users.length) {
      container.innerHTML = `<div class="chart-empty muted">暂无账号用量数据</div>`;
      return;
    }
    const activeSel = selectedEmail && selectedEmail !== "all" ? selectedEmail : null;
    const dataSig = users
      .map((u) => `${u.email}:${u.used_bytes}:${(trackedByEmail && trackedByEmail[u.email] && trackedByEmail[u.email].total_bytes) || 0}`)
      .join("|");

    if (container._donutSig === dataSig && typeof container._setSelection === "function") {
      container._setSelection(activeSel);
      return;
    }

    const totalAll = users.reduce((a, u) => a + Number(u.used_bytes || 0), 0);
    const r = 56, cx = 78, cy = 78, circ = 2 * Math.PI * r;
    let offset = 0;

    const slices = users.map((u, idx) => {
      const color = PALETTE[idx % PALETTE.length];
      const val = Number(u.used_bytes || 0);
      const pct = totalAll > 0 ? (val * 100) / totalAll : 0;
      const len = totalAll > 0 ? (val / totalAll) * circ : 0;
      const seg = {
        email: u.email,
        label: u.label || u.email,
        color,
        val,
        pct,
        up: Number(u.upload_bytes || 0),
        down: Number(u.download_bytes || 0),
        tracked: Number((trackedByEmail && trackedByEmail[u.email] && trackedByEmail[u.email].total_bytes) || 0),
        dash: `${len.toFixed(2)} ${(circ - len).toFixed(2)}`,
        offset: (-offset).toFixed(2),
      };
      offset += len;
      return seg;
    });

    const ringHtml = totalAll > 0
      ? slices
          .filter((s) => s.val > 0)
          .map(
            (s) => `<circle class="donut-seg" data-em="${esc(s.email)}" cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${s.color}" stroke-width="18" stroke-dasharray="${s.dash}" stroke-dashoffset="${s.offset}" transform="rotate(-90 ${cx} ${cy})"/>`
          )
          .join("")
      : `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--border)" stroke-width="18"/>`;

    const listHtml = slices
      .map((s) => {
        const preBytes = Math.max(0, s.val - s.tracked);
        const detail = s.val > 0
          ? `↑ ${fmtBytes(s.up)} · ↓ ${fmtBytes(s.down)}${s.tracked > 0 ? ` · IP 追踪 ${fmtBytes(s.tracked)}` : ""}${preBytes > 1024 * 1024 ? ` · 历史 ${fmtBytes(preBytes)}` : ""}`
          : "暂无用量";
        return `<div class="donut-row" data-em="${esc(s.email)}" data-color="${esc(s.color)}">
          <div class="donut-row-top">
            <span><span class="ct-dot" style="background:${s.color}"></span><strong>${esc(s.label)}</strong> <span class="muted mono">${esc(s.email)}</span> <span class="badge badge-accent donut-sel-tag hidden">已筛选</span></span>
            <span class="mono"><strong>${fmtBytes(s.val)}</strong> <span class="muted">${s.pct.toFixed(1)}%</span></span>
          </div>
          <div class="bar"><div class="bar-fill" style="width:${Math.min(100, s.pct).toFixed(1)}%;background:${s.color}"></div></div>
          <div class="muted mono" style="font-size:11px">${esc(detail)}</div>
        </div>`;
      })
      .join("");

    container.innerHTML = `<div class="donut-wrap">
      <svg viewBox="0 0 156 156" width="156" height="156" class="donut-svg">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--surface-alt)" stroke-width="18"/>
        ${ringHtml}
        <text id="donut-center-val" x="${cx}" y="${cy - 2}" text-anchor="middle" fill="var(--text)" font-size="14" font-weight="700" font-family="var(--font-sans)" style="font-variant-numeric:tabular-nums">${fmtBytes(totalAll)}</text>
        <text id="donut-center-lbl" x="${cx}" y="${cy + 14}" text-anchor="middle" fill="var(--muted)" font-size="10.5">本月合计</text>
      </svg>
      <div class="donut-list">${listHtml}</div>
    </div>`;

    const cVal = container.querySelector("#donut-center-val");
    const cLbl = container.querySelector("#donut-center-lbl");
    const segs = container.querySelectorAll(".donut-seg");
    const rows = container.querySelectorAll(".donut-row");

    let curSel = activeSel;
    let suppressHoverFor = null;

    function applyRingVisual(targetEmail) {
      if (!targetEmail) {
        cVal.textContent = fmtBytes(totalAll);
        cLbl.textContent = "本月合计";
        segs.forEach((sg) => {
          sg.style.opacity = "1";
          sg.setAttribute("stroke-width", "18");
        });
        return;
      }
      const seg = slices.find((x) => x.email === targetEmail);
      if (!seg) return;
      cVal.textContent = fmtBytes(seg.val);
      cLbl.textContent = `${seg.label} ${seg.pct.toFixed(1)}%`;
      segs.forEach((sg) => {
        const hit = sg.getAttribute("data-em") === targetEmail;
        sg.style.opacity = hit ? "1" : "0.28";
        sg.setAttribute("stroke-width", hit ? "20" : "18");
      });
    }

    function applyRowVisual(selEmail) {
      rows.forEach((row) => {
        const em = row.getAttribute("data-em");
        const isSel = selEmail === em;
        const isDim = Boolean(selEmail && !isSel);
        row.classList.toggle("selected", isSel);
        row.classList.toggle("dimmed", isDim);
        row.style.borderColor = isSel ? row.getAttribute("data-color") : "";
        const tag = row.querySelector(".donut-sel-tag");
        if (tag) tag.classList.toggle("hidden", !isSel);
      });
    }

    function setSelection(nextSel) {
      const prev = curSel;
      curSel = nextSel && nextSel !== "all" ? nextSel : null;
      if (prev && !curSel) suppressHoverFor = prev;
      else suppressHoverFor = null;
      applyRowVisual(curSel);
      applyRingVisual(curSel);
    }

    container._donutSig = dataSig;
    container._setSelection = setSelection;
    applyRowVisual(curSel);
    applyRingVisual(curSel);

    const bindHover = (el) => {
      const em = el.getAttribute("data-em");
      const seg = slices.find((x) => x.email === em);
      if (!seg) return;
      const tipHtml = `<div class="ct-title">${esc(seg.label)} (${esc(seg.email)})</div>
         <div class="ct-row"><span>本月用量</span><strong class="mono">${fmtBytes(seg.val)} (${seg.pct.toFixed(1)}%)</strong></div>
         <div class="ct-row"><span>上行 / 下行</span><strong class="mono">${fmtBytes(seg.up)} / ${fmtBytes(seg.down)}</strong></div>
         <div class="ct-row"><span>IP 追踪量</span><strong class="mono">${fmtBytes(seg.tracked)}</strong></div>`;
      el.addEventListener("mouseenter", (ev) => {
        if (!curSel && suppressHoverFor !== em) {
          applyRingVisual(em);
        }
        showTip(ev, tipHtml);
      });
      el.addEventListener("mousemove", (ev) => {
        if (suppressHoverFor !== em) showTip(ev, tipHtml);
      });
      el.addEventListener("mouseleave", () => {
        if (suppressHoverFor === em) suppressHoverFor = null;
        if (!curSel) applyRingVisual(null);
        hideTip();
      });
      el.addEventListener("click", () => {
        hideTip();
        if (onSelectEmail) onSelectEmail(em);
      });
    };

    container.querySelectorAll(".donut-seg, .donut-row").forEach(bindHover);
  }

  global.OpsCharts = {
    renderInteractiveLine,
    renderStackedTrafficBars,
    renderUsageDonut,
  };
})(window);
