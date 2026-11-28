/* Zero-CDN pure-JS VT100/ANSI Terminal Emulator for WebSocket PTY SSH */
(function (global) {
  "use strict";

  const ANSI16_DARK = [
    "#1e2630", "#ef4444", "#10b981", "#f59e0b", "#3b82f6", "#a855f7", "#06b6d4", "#d1d5db",
    "#64748b", "#f87171", "#34d399", "#fbbf24", "#60a5fa", "#c084fc", "#22d3ee", "#f8fafc",
  ];
  const ANSI16_LIGHT = [
    "#1f2937", "#dc2626", "#047857", "#b45309", "#1d4ed8", "#7c3aed", "#0e7490", "#4b5563",
    "#6b7280", "#b91c1c", "#059669", "#d97706", "#2563eb", "#6d28d9", "#0891b2", "#111827",
  ];

  function isLightTheme() {
    return document.documentElement.getAttribute("data-theme") === "light";
  }

  function resolveColor(val) {
    if (!val) return "";
    if (typeof val === "number") {
      const pal = isLightTheme() ? ANSI16_LIGHT : ANSI16_DARK;
      return pal[val] || "";
    }
    return val;
  }

  function color256(n) {
    if (n < 16) return n;
    if (n < 232) {
      const idx = n - 16;
      const r = Math.floor(idx / 36) * 51;
      const g = Math.floor((idx % 36) / 6) * 51;
      const b = (idx % 6) * 51;
      return `rgb(${r},${g},${b})`;
    }
    const v = 8 + (n - 232) * 10;
    return `rgb(${v},${v},${v})`;
  }

  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  class MiniTerm {
    constructor(container, opts) {
      this.container = container;
      this.onData = (opts && opts.onData) || function () {};
      this.onResize = (opts && opts.onResize) || function () {};
      this.cols = 100;
      this.rows = 28;
      this.maxScrollback = 500;
      this.scrollback = [];
      this.altScreen = null;
      this.altSaved = null;

      this.cx = 0;
      this.cy = 0;
      this.scrollTop = 0;
      this.scrollBottom = this.rows - 1;
      this.fg = "";
      this.bg = "";
      this.bold = false;
      this.dim = false;
      this.inv = false;
      this.ul = false;

      this.state = 0;
      this.csiBuf = "";
      this.oscEsc = false;
      this.renderPending = false;

      this.grid = this._makeGrid(this.rows, this.cols);
      this._buildDom();
      this.fit();
    }

    _blankCell() {
      return { ch: " ", fg: "", bg: "", bold: false, dim: false, inv: false, ul: false };
    }

    _makeRow(cols) {
      const row = new Array(cols);
      for (let i = 0; i < cols; i++) row[i] = this._blankCell();
      return row;
    }

    _makeGrid(rows, cols) {
      const g = new Array(rows);
      for (let r = 0; r < rows; r++) g[r] = this._makeRow(cols);
      return g;
    }

    _buildDom() {
      this.container.innerHTML = "";
      this.container.classList.add("miniterm-root");
      this.container.tabIndex = 0;

      this.pre = document.createElement("pre");
      this.pre.className = "miniterm-screen mono";
      this.container.appendChild(this.pre);

      this.ime = document.createElement("textarea");
      this.ime.className = "miniterm-ime";
      this.ime.setAttribute("autocapitalize", "off");
      this.ime.setAttribute("autocomplete", "off");
      this.ime.setAttribute("autocorrect", "off");
      this.ime.setAttribute("spellcheck", "false");
      this.container.appendChild(this.ime);

      this.container.addEventListener("mousedown", () => {
        setTimeout(() => {
          const sel = window.getSelection();
          if (!sel || !sel.toString()) this.ime.focus();
        }, 10);
      });

      this.ime.addEventListener("input", () => {
        const val = this.ime.value;
        if (val) {
          this.ime.value = "";
          this.onData(val);
        }
      });

      this.ime.addEventListener("paste", (e) => {
        const txt = (e.clipboardData || window.clipboardData).getData("text");
        if (txt) {
          e.preventDefault();
          this.onData(txt);
        }
      });

      this.container.addEventListener("contextmenu", (e) => {
        const sel = window.getSelection();
        if (sel && sel.toString()) return;
        if (navigator.clipboard && navigator.clipboard.readText) {
          e.preventDefault();
          navigator.clipboard.readText().then((txt) => {
            if (txt) this.onData(txt);
            this.ime.focus();
          }).catch(() => {});
        }
      });

      this.ime.addEventListener("keydown", (e) => this._handleKey(e));
      this.container.addEventListener("keydown", (e) => {
        if (document.activeElement !== this.ime) this._handleKey(e);
      });

      if (typeof ResizeObserver !== "undefined") {
        this._ro = new ResizeObserver(() => this.fit());
        this._ro.observe(this.container);
      }
    }

    focus() {
      this.ime.focus();
    }

    pasteText(txt) {
      if (txt) this.onData(txt);
      this.ime.focus();
    }

    _handleKey(e) {
      if (e.isComposing) return;
      const kLower = (e.key || "").toLowerCase();

      if ((e.ctrlKey || e.metaKey) && kLower === "v") {
        if (document.activeElement !== this.ime) {
          e.preventDefault();
          if (navigator.clipboard && navigator.clipboard.readText) {
            navigator.clipboard.readText().then((txt) => {
              if (txt) this.onData(txt);
            }).catch(() => {});
          }
          this.ime.focus();
        }
        return;
      }

      if ((e.ctrlKey || e.metaKey) && kLower === "c") {
        const sel = window.getSelection();
        if (e.shiftKey || e.metaKey || (sel && sel.toString().length > 0)) {
          return;
        }
      }

      let seq = null;
      if (e.ctrlKey && !e.altKey && !e.metaKey) {
        if (kLower.length === 1 && kLower >= "a" && kLower <= "z") {
          seq = String.fromCharCode(kLower.charCodeAt(0) - 96);
        } else if (e.key === "[") seq = "\x1b";
        else if (e.key === "\\") seq = "\x1c";
        else if (e.key === "]") seq = "\x1d";
      } else {
        switch (e.key) {
          case "Enter": seq = "\r"; break;
          case "Backspace": seq = "\x7f"; break;
          case "Tab": seq = "\t"; break;
          case "Escape": seq = "\x1b"; break;
          case "ArrowUp": seq = "\x1b[A"; break;
          case "ArrowDown": seq = "\x1b[B"; break;
          case "ArrowRight": seq = "\x1b[C"; break;
          case "ArrowLeft": seq = "\x1b[D"; break;
          case "Home": seq = "\x1b[H"; break;
          case "End": seq = "\x1b[F"; break;
          case "Delete": seq = "\x1b[3~"; break;
          case "PageUp": seq = "\x1b[5~"; break;
          case "PageDown": seq = "\x1b[6~"; break;
        }
      }
      if (seq !== null) {
        e.preventDefault();
        this.onData(seq);
      }
    }

    fit() {
      const rect = this.container.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const probe = document.createElement("span");
      probe.className = "mono";
      probe.style.cssText = "position:absolute;visibility:hidden;font-size:13px;line-height:1.38;white-space:pre;";
      probe.textContent = "MMMMMMMMMM";
      this.container.appendChild(probe);
      const cw = probe.getBoundingClientRect().width / 10 || 7.8;
      const ch = probe.getBoundingClientRect().height || 18;
      probe.remove();

      const newCols = Math.max(40, Math.min(240, Math.floor((rect.width - 24) / cw)));
      const newRows = Math.max(12, Math.min(90, Math.floor((rect.height - 20) / ch)));
      if (newCols !== this.cols || newRows !== this.rows) {
        this.resize(newCols, newRows);
        this.onResize(newCols, newRows);
      }
    }

    resize(newCols, newRows) {
      const next = this._makeGrid(newRows, newCols);
      const copyR = Math.min(this.rows, newRows);
      const copyC = Math.min(this.cols, newCols);
      for (let r = 0; r < copyR; r++) {
        for (let c = 0; c < copyC; c++) next[r][c] = this.grid[r][c];
      }
      this.grid = next;
      this.cols = newCols;
      this.rows = newRows;
      this.scrollTop = 0;
      this.scrollBottom = newRows - 1;
      this.cx = Math.min(this.cx, newCols - 1);
      this.cy = Math.min(this.cy, newRows - 1);
      this._scheduleRender();
    }

    clear() {
      this.scrollback = [];
      this.grid = this._makeGrid(this.rows, this.cols);
      this.cx = 0;
      this.cy = 0;
      this._scheduleRender();
    }

    _scrollUp(lines) {
      for (let k = 0; k < lines; k++) {
        const removed = this.grid.splice(this.scrollTop, 1)[0];
        if (!this.altScreen && this.scrollTop === 0) {
          this.scrollback.push(removed);
          if (this.scrollback.length > this.maxScrollback) this.scrollback.shift();
        }
        this.grid.splice(this.scrollBottom, 0, this._makeRow(this.cols));
      }
    }

    _scrollDown(lines) {
      for (let k = 0; k < lines; k++) {
        this.grid.splice(this.scrollBottom, 1);
        this.grid.splice(this.scrollTop, 0, this._makeRow(this.cols));
      }
    }

    _newline() {
      if (this.cy === this.scrollBottom) {
        this._scrollUp(1);
      } else if (this.cy < this.rows - 1) {
        this.cy++;
      }
    }

    _putChar(ch) {
      if (this.cx >= this.cols) {
        this.cx = 0;
        this._newline();
      }
      this.grid[this.cy][this.cx] = {
        ch,
        fg: this.fg,
        bg: this.bg,
        bold: this.bold,
        dim: this.dim,
        inv: this.inv,
        ul: this.ul,
      };
      this.cx++;
    }

    _applySgr(params) {
      if (!params.length) params = [0];
      for (let i = 0; i < params.length; i++) {
        const p = params[i];
        if (p === 0) {
          this.fg = this.bg = "";
          this.bold = this.dim = this.inv = this.ul = false;
        } else if (p === 1) this.bold = true;
        else if (p === 2) this.dim = true;
        else if (p === 4) this.ul = true;
        else if (p === 7) this.inv = true;
        else if (p === 22) { this.bold = false; this.dim = false; }
        else if (p === 24) this.ul = false;
        else if (p === 27) this.inv = false;
        else if (p >= 30 && p <= 37) this.fg = p - 30;
        else if (p === 39) this.fg = "";
        else if (p >= 40 && p <= 47) this.bg = p - 40;
        else if (p === 49) this.bg = "";
        else if (p >= 90 && p <= 97) this.fg = p - 90 + 8;
        else if (p >= 100 && p <= 107) this.bg = p - 100 + 8;
        else if (p === 38 && params[i + 1] === 5 && params[i + 2] != null) {
          this.fg = color256(params[i + 2]);
          i += 2;
        } else if (p === 48 && params[i + 1] === 5 && params[i + 2] != null) {
          this.bg = color256(params[i + 2]);
          i += 2;
        } else if (p === 38 && params[i + 1] === 2 && params[i + 4] != null) {
          this.fg = `rgb(${params[i + 2]},${params[i + 3]},${params[i + 4]})`;
          i += 4;
        } else if (p === 48 && params[i + 1] === 2 && params[i + 4] != null) {
          this.bg = `rgb(${params[i + 2]},${params[i + 3]},${params[i + 4]})`;
          i += 4;
        }
      }
    }

    _execCsi(cmd, raw) {
      const priv = raw.startsWith("?");
      const clean = priv ? raw.slice(1) : raw;
      const params = clean ? clean.split(";").map((x) => (x === "" ? 0 : parseInt(x, 10) || 0)) : [];
      const p1 = params[0] || 0;
      const p2 = params[1] || 0;

      if (priv) {
        if ((p1 === 1049 || p1 === 47) && cmd === "h" && !this.altScreen) {
          this.altScreen = this.grid;
          this.altSaved = { cx: this.cx, cy: this.cy };
          this.grid = this._makeGrid(this.rows, this.cols);
          this.cx = this.cy = 0;
        } else if ((p1 === 1049 || p1 === 47) && cmd === "l" && this.altScreen) {
          this.grid = this.altScreen;
          this.altScreen = null;
          if (this.altSaved) {
            this.cx = Math.min(this.altSaved.cx, this.cols - 1);
            this.cy = Math.min(this.altSaved.cy, this.rows - 1);
          }
        }
        return;
      }

      switch (cmd) {
        case "m":
          this._applySgr(params);
          break;
        case "A":
          this.cy = Math.max(0, this.cy - (p1 || 1));
          break;
        case "B":
          this.cy = Math.min(this.rows - 1, this.cy + (p1 || 1));
          break;
        case "C":
          this.cx = Math.min(this.cols - 1, this.cx + (p1 || 1));
          break;
        case "D":
          this.cx = Math.max(0, this.cx - (p1 || 1));
          break;
        case "G":
          this.cx = Math.max(0, Math.min(this.cols - 1, (p1 || 1) - 1));
          break;
        case "H":
        case "f":
          this.cy = Math.max(0, Math.min(this.rows - 1, (p1 || 1) - 1));
          this.cx = Math.max(0, Math.min(this.cols - 1, (p2 || 1) - 1));
          break;
        case "J":
          if (p1 === 2 || p1 === 3) {
            this.grid = this._makeGrid(this.rows, this.cols);
          } else if (p1 === 0) {
            for (let c = this.cx; c < this.cols; c++) this.grid[this.cy][c] = this._blankCell();
            for (let r = this.cy + 1; r < this.rows; r++) this.grid[r] = this._makeRow(this.cols);
          } else if (p1 === 1) {
            for (let r = 0; r < this.cy; r++) this.grid[r] = this._makeRow(this.cols);
            for (let c = 0; c <= this.cx; c++) this.grid[this.cy][c] = this._blankCell();
          }
          break;
        case "K":
          if (p1 === 0) {
            for (let c = this.cx; c < this.cols; c++) this.grid[this.cy][c] = this._blankCell();
          } else if (p1 === 1) {
            for (let c = 0; c <= this.cx; c++) this.grid[this.cy][c] = this._blankCell();
          } else if (p1 === 2) {
            this.grid[this.cy] = this._makeRow(this.cols);
          }
          break;
        case "P": {
          const cnt = p1 || 1;
          this.grid[this.cy].splice(this.cx, cnt);
          while (this.grid[this.cy].length < this.cols) this.grid[this.cy].push(this._blankCell());
          break;
        }
        case "L":
          this._scrollDown(p1 || 1);
          break;
        case "M":
          this._scrollUp(p1 || 1);
          break;
        case "r":
          this.scrollTop = Math.max(0, (p1 || 1) - 1);
          this.scrollBottom = Math.min(this.rows - 1, (p2 || this.rows) - 1);
          if (this.scrollTop >= this.scrollBottom) {
            this.scrollTop = 0;
            this.scrollBottom = this.rows - 1;
          }
          this.cx = 0;
          this.cy = 0;
          break;
      }
    }

    write(text) {
      for (let i = 0; i < text.length; i++) {
        const ch = text[i];
        const code = ch.charCodeAt(0);

        if (this.state === 3) {
          if (code === 7) this.state = 0;
          else if (this.oscEsc && ch === "\\") { this.oscEsc = false; this.state = 0; }
          else this.oscEsc = code === 27;
          continue;
        }
        if (this.state === 2) {
          if (code >= 0x40 && code <= 0x7e) {
            this._execCsi(ch, this.csiBuf);
            this.state = 0;
            this.csiBuf = "";
          } else {
            this.csiBuf += ch;
          }
          continue;
        }
        if (this.state === 1) {
          if (ch === "[") { this.state = 2; this.csiBuf = ""; }
          else if (ch === "]") { this.state = 3; this.oscEsc = false; }
          else if (ch === "M") { this._scrollDown(1); this.state = 0; }
          else if (ch === "(" || ch === ")") { i++; this.state = 0; }
          else this.state = 0;
          continue;
        }

        if (code === 27) this.state = 1;
        else if (code === 13) this.cx = 0;
        else if (code === 10) this._newline();
        else if (code === 8) this.cx = Math.max(0, this.cx - 1);
        else if (code === 9) {
          const nextTab = Math.min(this.cols - 1, (Math.floor(this.cx / 8) + 1) * 8);
          while (this.cx < nextTab) this._putChar(" ");
        } else if (code >= 32) {
          this._putChar(ch);
        }
      }
      this._scheduleRender();
    }

    _renderRow(row, cursorCol) {
      let out = "";
      let openStyle = "";
      let end = row.length - 1;
      while (end >= 0 && end !== cursorCol && row[end].ch === " " && !row[end].bg && !row[end].inv) end--;
      if (cursorCol >= 0 && cursorCol > end) end = cursorCol;

      for (let c = 0; c <= end; c++) {
        const cell = row[c] || this._blankCell();
        const isCur = c === cursorCol;
        const cFg = resolveColor(cell.fg);
        const cBg = resolveColor(cell.bg);
        let fg = cell.inv ? (cBg || "var(--term-bg)") : cFg;
        let bg = cell.inv ? (cFg || "var(--term-fg)") : cBg;
        if (isCur) {
          fg = "var(--term-cursor-fg)";
          bg = "var(--term-cursor-bg)";
        }
        let st = "";
        if (fg) st += `color:${fg};`;
        if (bg) st += `background:${bg};`;
        if (cell.bold) st += "font-weight:700;";
        if (cell.dim) st += "opacity:0.65;";
        if (cell.ul) st += "text-decoration:underline;";

        if (st !== openStyle) {
          if (openStyle) out += "</span>";
          if (st) out += `<span style="${st}">`;
          openStyle = st;
        }
        out += esc(cell.ch);
      }
      if (openStyle) out += "</span>";
      return out;
    }

    refreshTheme() {
      this._scheduleRender();
    }

    _scheduleRender() {
      if (this.renderPending) return;
      this.renderPending = true;
      requestAnimationFrame(() => {
        this.renderPending = false;
        const lines = [];
        if (!this.altScreen) {
          for (let i = 0; i < this.scrollback.length; i++) {
            lines.push(this._renderRow(this.scrollback[i], -1));
          }
        }
        for (let r = 0; r < this.rows; r++) {
          lines.push(this._renderRow(this.grid[r], r === this.cy ? this.cx : -1));
        }
        this.pre.innerHTML = lines.join("\n");
        this.container.scrollTop = this.container.scrollHeight;
      });
    }
  }

  global.MiniTerm = MiniTerm;
})(window);
