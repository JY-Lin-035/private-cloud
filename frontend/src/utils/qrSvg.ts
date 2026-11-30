/**
 * Minimal, zero-dependency ISO/IEC 18004 QR Code matrix encoder (Byte mode, ECC Level M, Versions 1–6).
 * Generates a boolean[][] matrix entirely in browser memory — zero external scripts, zero network requests,
 * and 100% compatible with strict Content-Security-Policy (rendered as inline <svg>).
 */

interface VersionSpec {
  size: number;
  align: number[];
  ecPerBlock: number;
  blocks: [number, number][]; // [numBlocks, dataCodewordsPerBlock][]
}

// ISO/IEC 18004 Table 7 & Table 9 for Error Correction Level M (15% recovery)
const VERSION_SPECS_M: Record<number, VersionSpec> = {
  1: { size: 21, align: [], ecPerBlock: 10, blocks: [[1, 16]] },
  2: { size: 25, align: [6, 18], ecPerBlock: 16, blocks: [[1, 28]] },
  3: { size: 29, align: [6, 22], ecPerBlock: 26, blocks: [[1, 44]] },
  4: { size: 33, align: [6, 26], ecPerBlock: 18, blocks: [[2, 32]] },
  5: { size: 37, align: [6, 30], ecPerBlock: 24, blocks: [[2, 43]] },
  6: { size: 41, align: [6, 34], ecPerBlock: 16, blocks: [[4, 27]] },
};

// GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
(() => {
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_EXP[i + 255] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
})();

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGeneratorPoly(degree: number): Uint8Array {
  let poly = new Uint8Array([1]);
  for (let i = 0; i < degree; i++) {
    const next = new Uint8Array(poly.length + 1);
    const root = GF_EXP[i];
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], root);
    }
    poly = next;
  }
  return poly;
}

function rsComputeRemainder(data: Uint8Array, ecLen: number): Uint8Array {
  const gen = rsGeneratorPoly(ecLen);
  const rem = new Uint8Array(ecLen);
  for (let i = 0; i < data.length; i++) {
    const factor = data[i] ^ rem[0];
    rem.copyWithin(0, 1);
    rem[ecLen - 1] = 0;
    if (factor !== 0) {
      for (let j = 0; j < ecLen; j++) {
        rem[j] ^= gfMul(gen[j + 1], factor);
      }
    }
  }
  return rem;
}

function bchFormatBits(ecLevelBits: number, mask: number): number {
  const data = (ecLevelBits << 3) | mask;
  let rem = data << 10;
  for (let i = 14; i >= 10; i--) {
    if ((rem >> i) & 1) rem ^= 0x537 << (i - 10);
  }
  return ((data << 10) | rem) ^ 0x5412;
}

function penaltyScore(modules: boolean[][]): number {
  const n = modules.length;
  let score = 0;

  // Rule 1: 5+ consecutive same-color modules in row/col
  for (let r = 0; r < n; r++) {
    let runLenR = 1;
    let runLenC = 1;
    for (let c = 1; c < n; c++) {
      if (modules[r][c] === modules[r][c - 1]) {
        runLenR++;
        if (runLenR === 5) score += 3;
        else if (runLenR > 5) score += 1;
      } else {
        runLenR = 1;
      }
      if (modules[c][r] === modules[c - 1][r]) {
        runLenC++;
        if (runLenC === 5) score += 3;
        else if (runLenC > 5) score += 1;
      } else {
        runLenC = 1;
      }
    }
  }

  // Rule 2: 2x2 blocks
  for (let r = 0; r < n - 1; r++) {
    for (let c = 0; c < n - 1; c++) {
      const v = modules[r][c];
      if (v === modules[r][c + 1] && v === modules[r + 1][c] && v === modules[r + 1][c + 1]) {
        score += 3;
      }
    }
  }

  // Rule 3: finder-like 1:1:3:1:1 patterns
  const matchFinder = (arr: boolean[], idx: number) =>
    arr[idx] &&
    !arr[idx + 1] &&
    arr[idx + 2] &&
    arr[idx + 3] &&
    arr[idx + 4] &&
    !arr[idx + 5] &&
    arr[idx + 6];
  const isWhite4 = (arr: boolean[], from: number, to: number) => {
    for (let i = from; i < to; i++) {
      if (i >= 0 && i < n && arr[i]) return false;
    }
    return true;
  };
  for (let i = 0; i < n; i++) {
    const row = modules[i];
    const col = modules.map((r) => r[i]);
    for (const line of [row, col]) {
      for (let j = 0; j <= n - 7; j++) {
        if (matchFinder(line, j) && (isWhite4(line, j - 4, j) || isWhite4(line, j + 7, j + 11))) {
          score += 40;
        }
      }
    }
  }

  // Rule 4: dark module ratio
  let dark = 0;
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) if (modules[r][c]) dark++;
  }
  const pct = (dark * 100) / (n * n);
  score += Math.floor(Math.abs(pct - 50) / 5) * 10;

  return score;
}

export function encodeQrMatrix(text: string): boolean[][] {
  const bytes = new TextEncoder().encode(text);

  let spec: VersionSpec | undefined;
  let totalDataCw = 0;
  for (let v = 1; v <= 6; v++) {
    const candidate = VERSION_SPECS_M[v];
    const cap = candidate.blocks.reduce((s, [cnt, dcw]) => s + cnt * dcw, 0);
    if (4 + 8 + bytes.length * 8 <= cap * 8) {
      spec = candidate;
      totalDataCw = cap;
      break;
    }
  }
  if (!spec) {
    throw new Error('QR payload exceeds Version 6 capacity');
  }

  // Build bit stream: Byte mode (0100) + 8-bit length + bytes + terminator + pad bytes
  const bits: number[] = [];
  const pushBits = (val: number, len: number) => {
    for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1);
  };
  pushBits(0b0100, 4);
  pushBits(bytes.length, 8);
  for (const b of bytes) pushBits(b, 8);

  const maxBits = totalDataCw * 8;
  const term = Math.min(4, maxBits - bits.length);
  pushBits(0, term);
  while (bits.length % 8 !== 0) bits.push(0);

  const dataCodewords = new Uint8Array(totalDataCw);
  for (let i = 0; i < bits.length / 8; i++) {
    let v = 0;
    for (let b = 0; b < 8; b++) v = (v << 1) | bits[i * 8 + b];
    dataCodewords[i] = v;
  }
  const pads = [0xec, 0x11];
  for (let i = bits.length / 8, p = 0; i < totalDataCw; i++, p ^= 1) {
    dataCodewords[i] = pads[p];
  }

  // Split into blocks, compute Reed-Solomon EC codewords, and interleave
  const dataBlocks: Uint8Array[] = [];
  const ecBlocks: Uint8Array[] = [];
  let offset = 0;
  for (const [count, dcw] of spec.blocks) {
    for (let i = 0; i < count; i++) {
      const blk = dataCodewords.slice(offset, offset + dcw);
      offset += dcw;
      dataBlocks.push(blk);
      ecBlocks.push(rsComputeRemainder(blk, spec.ecPerBlock));
    }
  }

  const finalCodewords: number[] = [];
  const maxDcw = Math.max(...dataBlocks.map((b) => b.length));
  for (let i = 0; i < maxDcw; i++) {
    for (const blk of dataBlocks) if (i < blk.length) finalCodewords.push(blk[i]);
  }
  for (let i = 0; i < spec.ecPerBlock; i++) {
    for (const blk of ecBlocks) finalCodewords.push(blk[i]);
  }

  // Construct base matrix & function-pattern mask
  const n = spec.size;
  const base: boolean[][] = Array.from({ length: n }, () => Array(n).fill(false));
  const isFunc: boolean[][] = Array.from({ length: n }, () => Array(n).fill(false));

  const setFunc = (r: number, c: number, dark: boolean) => {
    if (r >= 0 && r < n && c >= 0 && c < n) {
      base[r][c] = dark;
      isFunc[r][c] = true;
    }
  };

  const drawFinder = (top: number, left: number) => {
    for (let dr = -1; dr <= 7; dr++) {
      for (let dc = -1; dc <= 7; dc++) {
        const inOuter = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6;
        const onBorder = dr === 0 || dr === 6 || dc === 0 || dc === 6;
        const inCenter = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
        setFunc(top + dr, left + dc, inOuter && (onBorder || inCenter));
      }
    }
  };
  drawFinder(0, 0);
  drawFinder(0, n - 7);
  drawFinder(n - 7, 0);

  // Timing patterns
  for (let i = 8; i < n - 8; i++) {
    setFunc(6, i, i % 2 === 0);
    setFunc(i, 6, i % 2 === 0);
  }

  // Alignment patterns
  const a = spec.align;
  for (let i = 0; i < a.length; i++) {
    for (let j = 0; j < a.length; j++) {
      if ((i === 0 && j === 0) || (i === 0 && j === a.length - 1) || (i === a.length - 1 && j === 0)) {
        continue;
      }
      const cr = a[i];
      const cc = a[j];
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) {
          setFunc(cr + dr, cc + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1);
        }
      }
    }
  }

  // Reserve format info & dark module
  for (let i = 0; i <= 8; i++) {
    if (i !== 6) {
      setFunc(8, i, false);
      setFunc(i, 8, false);
    }
  }
  for (let i = 0; i < 8; i++) {
    setFunc(8, n - 1 - i, false);
    setFunc(n - 1 - i, 8, false);
  }
  setFunc(n - 8, 8, true);

  // Place data bits upward/downward in 2-column zigzag
  let bitIdx = 0;
  const totalBits = finalCodewords.length * 8;
  let upward = true;
  for (let right = n - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let vert = 0; vert < n; vert++) {
      const r = upward ? n - 1 - vert : vert;
      for (let j = 0; j < 2; j++) {
        const c = right - j;
        if (!isFunc[r][c]) {
          let dark = false;
          if (bitIdx < totalBits) {
            dark = ((finalCodewords[bitIdx >>> 3] >>> (7 - (bitIdx & 7))) & 1) === 1;
            bitIdx++;
          }
          base[r][c] = dark;
        }
      }
    }
    upward = !upward;
  }

  const writeFormat = (grid: boolean[][], mask: number) => {
    // ECC Level M format indicator bits = 00
    const fmt = bchFormatBits(0b00, mask);
    for (let i = 0; i <= 5; i++) grid[8][i] = ((fmt >>> i) & 1) === 1;
    grid[8][7] = ((fmt >>> 6) & 1) === 1;
    grid[8][8] = ((fmt >>> 7) & 1) === 1;
    grid[7][8] = ((fmt >>> 8) & 1) === 1;
    for (let i = 9; i < 15; i++) grid[14 - i][8] = ((fmt >>> i) & 1) === 1;

    for (let i = 0; i < 8; i++) grid[8][n - 1 - i] = ((fmt >>> i) & 1) === 1;
    for (let i = 8; i < 15; i++) grid[n - 15 + i][8] = ((fmt >>> i) & 1) === 1;
    grid[n - 8][8] = true;
  };

  const maskFn = (mask: number, r: number, c: number): boolean => {
    switch (mask) {
      case 0: return (r + c) % 2 === 0;
      case 1: return r % 2 === 0;
      case 2: return c % 3 === 0;
      case 3: return (r + c) % 3 === 0;
      case 4: return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
      case 5: return ((r * c) % 2) + ((r * c) % 3) === 0;
      case 6: return (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
      default: return (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
    }
  };

  let bestGrid: boolean[][] | null = null;
  let bestScore = Infinity;
  for (let mask = 0; mask < 8; mask++) {
    const candidate = base.map((row, r) =>
      row.map((val, c) => (!isFunc[r][c] && maskFn(mask, r, c) ? !val : val))
    );
    writeFormat(candidate, mask);
    const sc = penaltyScore(candidate);
    if (sc < bestScore) {
      bestScore = sc;
      bestGrid = candidate;
    }
  }

  return bestGrid!;
}
