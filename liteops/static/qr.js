/* Minimal zero-dependency QR Code SVG generator (Byte mode, ECC Level L, Versions 1-6, up to 134 bytes) */
(function (global) {
  "use strict";
  const EXP = new Uint8Array(512);
  const LOG = new Uint8Array(256);
  let x = 1;
  for (let i = 0; i < 255; i++) {
    EXP[i] = x;
    LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];

  function gfMul(a, b) {
    return a === 0 || b === 0 ? 0 : EXP[LOG[a] + LOG[b]];
  }

  function rsGenerator(deg) {
    let poly = [1];
    for (let i = 0; i < deg; i++) {
      const next = new Array(poly.length + 1).fill(0);
      const factor = EXP[i];
      for (let j = 0; j < poly.length; j++) {
        next[j] ^= poly[j];
        next[j + 1] ^= gfMul(poly[j], factor);
      }
      poly = next;
    }
    return poly;
  }

  function rsEncode(data, ecLen) {
    const gen = rsGenerator(ecLen);
    const rem = new Array(ecLen).fill(0);
    for (let i = 0; i < data.length; i++) {
      const factor = data[i] ^ rem.shift();
      rem.push(0);
      if (factor !== 0) {
        for (let j = 0; j < ecLen; j++) rem[j] ^= gfMul(gen[j + 1], factor);
      }
    }
    return rem;
  }

  const SPECS = [
    [1, 21, 19, 7, 1, []],
    [2, 25, 34, 10, 1, [6, 18]],
    [3, 29, 55, 15, 1, [6, 22]],
    [4, 33, 80, 20, 1, [6, 26]],
    [5, 37, 108, 26, 1, [6, 30]],
    [6, 41, 136, 18, 2, [6, 34]],
  ];

  function encodeQR(text) {
    const bytes = Array.from(new TextEncoder().encode(text));
    const spec = SPECS.find((s) => bytes.length + 2 <= s[2]);
    if (!spec) throw new Error("Text too long for QR");
    const [ver, size, dataCW, ecPerBlock, blocks, aligns] = spec;

    const bits = [];
    const pushBits = (val, len) => {
      for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1);
    };
    pushBits(0b0100, 4);
    pushBits(bytes.length, 8);
    bytes.forEach((b) => pushBits(b, 8));
    const maxBits = dataCW * 8;
    for (let i = 0; i < 4 && bits.length < maxBits; i++) bits.push(0);
    while (bits.length % 8 !== 0) bits.push(0);
    const data = [];
    for (let i = 0; i < bits.length; i += 8) {
      let b = 0;
      for (let j = 0; j < 8; j++) b = (b << 1) | bits[i + j];
      data.push(b);
    }
    const pads = [0xec, 0x11];
    let p = 0;
    while (data.length < dataCW) {
      data.push(pads[p & 1]);
      p++;
    }

    const cwPerBlock = dataCW / blocks;
    const dBlocks = [];
    const eBlocks = [];
    for (let b = 0; b < blocks; b++) {
      const slice = data.slice(b * cwPerBlock, (b + 1) * cwPerBlock);
      dBlocks.push(slice);
      eBlocks.push(rsEncode(slice, ecPerBlock));
    }
    const codewords = [];
    for (let i = 0; i < cwPerBlock; i++) for (let b = 0; b < blocks; b++) codewords.push(dBlocks[b][i]);
    for (let i = 0; i < ecPerBlock; i++) for (let b = 0; b < blocks; b++) codewords.push(eBlocks[b][i]);

    const mat = Array.from({ length: size }, () => new Int8Array(size).fill(-1));
    const isFunc = Array.from({ length: size }, () => new Uint8Array(size));

    const setMod = (r, c, v, func) => {
      if (r < 0 || c < 0 || r >= size || c >= size) return;
      mat[r][c] = v ? 1 : 0;
      if (func) isFunc[r][c] = 1;
    };

    const drawFinder = (r0, c0) => {
      for (let r = -1; r <= 7; r++) {
        for (let c = -1; c <= 7; c++) {
          const rr = r0 + r, cc = c0 + c;
          if (rr < 0 || cc < 0 || rr >= size || cc >= size) continue;
          const inBox = r >= 0 && r <= 6 && c >= 0 && c <= 6;
          const dark = inBox && (r === 0 || r === 6 || c === 0 || c === 6 || (r >= 2 && r <= 4 && c >= 2 && c <= 4));
          setMod(rr, cc, dark, true);
        }
      }
    };
    drawFinder(0, 0);
    drawFinder(0, size - 7);
    drawFinder(size - 7, 0);

    for (let i = 8; i < size - 8; i++) {
      setMod(6, i, i % 2 === 0, true);
      setMod(i, 6, i % 2 === 0, true);
    }

    for (const r of aligns) {
      for (const c of aligns) {
        if (isFunc[r][c]) continue;
        for (let dr = -2; dr <= 2; dr++) {
          for (let dc = -2; dc <= 2; dc++) {
            const dark = Math.max(Math.abs(dr), Math.abs(dc)) !== 1;
            setMod(r + dr, c + dc, dark, true);
          }
        }
      }
    }

    for (let i = 0; i < 9; i++) {
      if (i !== 6) {
        isFunc[8][i] = 1;
        isFunc[i][8] = 1;
      }
    }
    for (let i = 0; i < 8; i++) {
      isFunc[8][size - 1 - i] = 1;
      isFunc[size - 1 - i][8] = 1;
    }
    setMod(size - 8, 8, 1, true);

    const allBits = [];
    codewords.forEach((cw) => {
      for (let i = 7; i >= 0; i--) allBits.push((cw >>> i) & 1);
    });
    let bi = 0;
    let up = true;
    for (let right = size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let step = 0; step < size; step++) {
        const r = up ? size - 1 - step : step;
        for (let k = 0; k < 2; k++) {
          const c = right - k;
          if (isFunc[r][c]) continue;
          const bit = bi < allBits.length ? allBits[bi++] : 0;
          const masked = (r + c) % 2 === 0 ? bit ^ 1 : bit;
          mat[r][c] = masked;
        }
      }
      up = !up;
    }

    const fmt = 0x77c4;
    const fBit = (idx) => (fmt >>> idx) & 1;
    for (let i = 0; i <= 5; i++) setMod(8, i, fBit(14 - i), true);
    setMod(8, 7, fBit(8), true);
    setMod(8, 8, fBit(7), true);
    setMod(7, 8, fBit(6), true);
    for (let i = 0; i <= 5; i++) setMod(5 - i, 8, fBit(5 - i), true);
    for (let i = 0; i <= 6; i++) setMod(size - 1 - i, 8, fBit(14 - i), true);
    for (let i = 0; i <= 7; i++) setMod(8, size - 8 + i, fBit(7 - i), true);

    return { size, mat };
  }

  global.renderQrSvg = function (text, px) {
    const { size, mat } = encodeQR(text);
    const pad = 3;
    const total = size + pad * 2;
    let rects = "";
    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (mat[r][c] === 1) rects += `<rect x="${c + pad}" y="${r + pad}" width="1" height="1"/>`;
      }
    }
    const dim = px || 220;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${total} ${total}" width="${dim}" height="${dim}" shape-rendering="crispEdges"><rect width="${total}" height="${total}" fill="#FFFFFF"/><g fill="#0F1419">${rects}</g></svg>`;
  };
})(window);
