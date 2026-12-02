/**
 * VenueVault — Self-Contained ISO-18004 QR Code Generator (Byte Mode, EC Level M)
 * Produces real scannable SVG and Canvas QR codes offline with zero external dependencies.
 */
(function (global) {
  "use strict";

  // Version 1..10 specs for Error Correction Level M:
  // [totalDataCodewords, ecCodewordsPerBlock, numBlocksGroup1, dataCwGroup1, numBlocksGroup2, dataCwGroup2, alignmentPositions]
  const QR_M_SPECS = {
    1:  [16,  10, 1, 16, 0, 0, []],
    2:  [28,  16, 1, 28, 0, 0, [6, 18]],
    3:  [44,  26, 1, 44, 0, 0, [6, 22]],
    4:  [64,  18, 2, 32, 0, 0, [6, 26]],
    5:  [86,  24, 2, 43, 0, 0, [6, 30]],
    6:  [108, 16, 4, 27, 0, 0, [6, 34]],
    7:  [124, 18, 4, 31, 0, 0, [6, 22, 38]],
    8:  [154, 22, 2, 38, 2, 39, [6, 24, 42]],
    9:  [182, 22, 3, 36, 2, 37, [6, 26, 46]],
    10: [216, 26, 4, 43, 1, 44, [6, 28, 50]],
  };

  // GF(256) with primitive polynomial 0x11D
  const GF_EXP = new Uint8Array(512);
  const GF_LOG = new Uint8Array(256);
  (function initGF() {
    let x = 1;
    for (let i = 0; i < 255; i++) {
      GF_EXP[i] = x;
      GF_LOG[x] = i;
      x <<= 1;
      if (x & 0x100) x ^= 0x11d;
    }
    for (let i = 255; i < 512; i++) GF_EXP[i] = GF_EXP[i - 255];
  })();

  function gfMul(a, b) {
    if (a === 0 || b === 0) return 0;
    return GF_EXP[GF_LOG[a] + GF_LOG[b]];
  }

  function rsGeneratorPoly(deg) {
    let poly = [1];
    for (let i = 0; i < deg; i++) {
      const next = new Array(poly.length + 1).fill(0);
      const factor = GF_EXP[i];
      for (let j = 0; j < poly.length; j++) {
        next[j] ^= poly[j];
        next[j + 1] ^= gfMul(poly[j], factor);
      }
      poly = next;
    }
    return poly;
  }

  function rsComputeEc(data, ecCount) {
    const gen = rsGeneratorPoly(ecCount);
    const res = new Uint8Array(data.length + ecCount);
    res.set(data);
    for (let i = 0; i < data.length; i++) {
      const coef = res[i];
      if (coef !== 0) {
        for (let j = 0; j < gen.length; j++) {
          res[i + j] ^= gfMul(gen[j], coef);
        }
      }
    }
    return res.slice(data.length);
  }

  function selectVersion(byteLen) {
    for (let v = 1; v <= 10; v++) {
      const cap = QR_M_SPECS[v][0];
      const headerBytes = v <= 9 ? 2 : 3; // 4-bit mode + 8/16-bit len + 4-bit terminator ~= 2 bytes
      if (byteLen + headerBytes <= cap) return v;
    }
    return 10;
  }

  function encodeDataBits(bytes, version) {
    const [totalDataCw] = QR_M_SPECS[version];
    const bits = [];
    const pushBits = (val, len) => {
      for (let i = len - 1; i >= 0; i--) bits.push((val >> i) & 1);
    };

    pushBits(0b0100, 4); // Byte mode
    pushBits(bytes.length, version <= 9 ? 8 : 16);
    for (const b of bytes) pushBits(b, 8);

    const maxBits = totalDataCw * 8;
    const termLen = Math.min(4, maxBits - bits.length);
    for (let i = 0; i < termLen; i++) bits.push(0);
    while (bits.length % 8 !== 0) bits.push(0);

    const padBytes = [0xec, 0x11];
    let p = 0;
    while (bits.length < maxBits) {
      pushBits(padBytes[p % 2], 8);
      p++;
    }

    const codewords = new Uint8Array(totalDataCw);
    for (let i = 0; i < totalDataCw; i++) {
      let val = 0;
      for (let b = 0; b < 8; b++) val = (val << 1) | bits[i * 8 + b];
      codewords[i] = val;
    }
    return codewords;
  }

  function buildFinalCodewords(dataCw, version) {
    const [, ecPerBlock, b1, c1, b2, c2] = QR_M_SPECS[version];
    const dataBlocks = [];
    const ecBlocks = [];
    let offset = 0;
    for (let i = 0; i < b1; i++) {
      const blk = dataCw.slice(offset, offset + c1);
      offset += c1;
      dataBlocks.push(blk);
      ecBlocks.push(rsComputeEc(blk, ecPerBlock));
    }
    for (let i = 0; i < b2; i++) {
      const blk = dataCw.slice(offset, offset + c2);
      offset += c2;
      dataBlocks.push(blk);
      ecBlocks.push(rsComputeEc(blk, ecPerBlock));
    }

    const out = [];
    const maxDataLen = Math.max(c1, c2);
    for (let i = 0; i < maxDataLen; i++) {
      for (const blk of dataBlocks) if (i < blk.length) out.push(blk[i]);
    }
    for (let i = 0; i < ecPerBlock; i++) {
      for (const blk of ecBlocks) if (i < blk.length) out.push(blk[i]);
    }
    return out;
  }

  function createMatrix(version) {
    const size = version * 4 + 17;
    const mat = Array.from({ length: size }, () => new Int8Array(size).fill(-1)); // -1 = empty, 0/1 = module
    const fn = Array.from({ length: size }, () => new Uint8Array(size)); // 1 = function module

    const setFn = (r, c, val) => {
      if (r >= 0 && r < size && c >= 0 && c < size) {
        mat[r][c] = val ? 1 : 0;
        fn[r][c] = 1;
      }
    };

    const drawFinder = (r0, c0) => {
      for (let dr = -1; dr <= 7; dr++) {
        for (let dc = -1; dc <= 7; dc++) {
          const r = r0 + dr, c = c0 + dc;
          if (r < 0 || r >= size || c < 0 || c >= size) continue;
          const inBox = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6;
          const dark = inBox && (dr === 0 || dr === 6 || dc === 0 || dc === 6 || (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4));
          setFn(r, c, dark ? 1 : 0);
        }
      }
    };

    drawFinder(0, 0);
    drawFinder(0, size - 7);
    drawFinder(size - 7, 0);

    // Alignment patterns
    const pos = QR_M_SPECS[version][6];
    for (const r of pos) {
      for (const c of pos) {
        if (fn[r][c]) continue;
        for (let dr = -2; dr <= 2; dr++) {
          for (let dc = -2; dc <= 2; dc++) {
            const dark = Math.max(Math.abs(dr), Math.abs(dc)) !== 1;
            setFn(r + dr, c + dc, dark ? 1 : 0);
          }
        }
      }
    }

    // Timing patterns
    for (let i = 8; i < size - 8; i++) {
      if (!fn[6][i]) setFn(6, i, i % 2 === 0 ? 1 : 0);
      if (!fn[i][6]) setFn(i, 6, i % 2 === 0 ? 1 : 0);
    }

    // Dark module & reserve format info
    setFn(4 * version + 9, 8, 1);
    for (let i = 0; i < 9; i++) {
      if (!fn[8][i]) { mat[8][i] = 0; fn[8][i] = 1; }
      if (!fn[i][8]) { mat[i][8] = 0; fn[i][8] = 1; }
    }
    for (let i = 0; i < 8; i++) {
      if (!fn[8][size - 1 - i]) { mat[8][size - 1 - i] = 0; fn[8][size - 1 - i] = 1; }
      if (!fn[size - 1 - i][8]) { mat[size - 1 - i][8] = 0; fn[size - 1 - i][8] = 1; }
    }
    if (version >= 7) {
      for (let i = 0; i < 6; i++) {
        for (let j = 0; j < 3; j++) {
          mat[i][size - 11 + j] = 0; fn[i][size - 11 + j] = 1;
          mat[size - 11 + j][i] = 0; fn[size - 11 + j][i] = 1;
        }
      }
    }
    return { mat, fn, size };
  }

  function placeData(mat, fn, size, codewords) {
    const bits = [];
    for (const cw of codewords) {
      for (let b = 7; b >= 0; b--) bits.push((cw >> b) & 1);
    }
    let idx = 0;
    let up = true;
    for (let col = size - 1; col > 0; col -= 2) {
      if (col === 6) col--;
      for (let i = 0; i < size; i++) {
        const r = up ? size - 1 - i : i;
        for (let dc = 0; dc < 2; dc++) {
          const c = col - dc;
          if (!fn[r][c]) {
            mat[r][c] = idx < bits.length ? bits[idx++] : 0;
          }
        }
      }
      up = !up;
    }
  }

  function maskFn(mask, r, c) {
    switch (mask) {
      case 0: return (r + c) % 2 === 0;
      case 1: return r % 2 === 0;
      case 2: return c % 3 === 0;
      case 3: return (r + c) % 3 === 0;
      case 4: return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
      case 5: return ((r * c) % 2 + (r * c) % 3) === 0;
      case 6: return (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
      case 7: return (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
      default: return false;
    }
  }

  function formatBits(mask) {
    // EC Level M = 00, mask = 3 bits
    const data = (0b00 << 3) | mask;
    let rem = data << 10;
    const poly = 0b10100110111;
    for (let i = 14; i >= 10; i--) {
      if ((rem >> i) & 1) rem ^= poly << (i - 10);
    }
    return ((data << 10) | rem) ^ 0b101010000010010;
  }

  function applyMaskAndFormat(baseMat, fn, size, mask) {
    const m = baseMat.map(row => new Int8Array(row));
    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (!fn[r][c] && maskFn(mask, r, c)) m[r][c] ^= 1;
      }
    }
    const fmt = formatBits(mask);
    for (let i = 0; i < 6; i++) m[8][i] = (fmt >> (14 - i)) & 1;
    m[8][7] = (fmt >> 8) & 1;
    m[8][8] = (fmt >> 7) & 1;
    m[7][8] = (fmt >> 6) & 1;
    for (let i = 0; i < 6; i++) m[5 - i][8] = (fmt >> (5 - i)) & 1;

    for (let i = 0; i < 8; i++) m[8][size - 1 - i] = (fmt >> i) & 1;
    for (let i = 0; i < 7; i++) m[size - 1 - i][8] = (fmt >> (14 - i)) & 1;
    return m;
  }

  function penaltyScore(m, size) {
    let score = 0;
    for (let r = 0; r < size; r++) {
      let run = 1;
      for (let c = 1; c < size; c++) {
        if (m[r][c] === m[r][c - 1]) {
          run++;
          if (run === 5) score += 3;
          else if (run > 5) score += 1;
        } else run = 1;
      }
    }
    for (let c = 0; c < size; c++) {
      let run = 1;
      for (let r = 1; r < size; r++) {
        if (m[r][c] === m[r - 1][c]) {
          run++;
          if (run === 5) score += 3;
          else if (run > 5) score += 1;
        } else run = 1;
      }
    }
    return score;
  }

  function encodeQrMatrix(text) {
    const bytes = new TextEncoder().encode(String(text || ""));
    const version = selectVersion(bytes.length);
    const dataCw = encodeDataBits(bytes, version);
    const finalCw = buildFinalCodewords(dataCw, version);
    const { mat, fn, size } = createMatrix(version);
    placeData(mat, fn, size, finalCw);

    let bestMat = null;
    let bestScore = Infinity;
    for (let mask = 0; mask < 8; mask++) {
      const candidate = applyMaskAndFormat(mat, fn, size, mask);
      const sc = penaltyScore(candidate, size);
      if (sc < bestScore) {
        bestScore = sc;
        bestMat = candidate;
      }
    }
    return { matrix: bestMat, size };
  }

  function renderQrSvg(text, darkColor = "#070b13", lightColor = "#ffffff") {
    const { matrix, size } = encodeQrMatrix(text);
    const quiet = 2;
    const full = size + quiet * 2;
    let rects = `<rect width="${full}" height="${full}" fill="${lightColor}"/>`;
    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (matrix[r][c]) {
          rects += `<rect x="${c + quiet}" y="${r + quiet}" width="1" height="1" fill="${darkColor}"/>`;
        }
      }
    }
    return `<svg viewBox="0 0 ${full} ${full}" xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges">${rects}</svg>`;
  }

  function drawQrToCanvas(ctx, text, x, y, drawSize, darkColor = "#070b13", lightColor = "#ffffff") {
    const { matrix, size } = encodeQrMatrix(text);
    const quiet = 2;
    const full = size + quiet * 2;
    const cell = drawSize / full;
    ctx.fillStyle = lightColor;
    ctx.fillRect(x, y, drawSize, drawSize);
    ctx.fillStyle = darkColor;
    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (matrix[r][c]) {
          ctx.fillRect(x + (c + quiet) * cell, y + (r + quiet) * cell, Math.ceil(cell), Math.ceil(cell));
        }
      }
    }
  }

  global.VenueVaultQR = {
    encodeQrMatrix,
    renderQrSvg,
    drawQrToCanvas,
  };
})(window);
