#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ASSETS_DIR = path.resolve(__dirname, "..", "assets");

// Exact brand palette from mobile/src/theme/tokens.json
const NAVY_TOP = [22, 58, 95]; // #163a5f
const NAVY_BOTTOM = [15, 42, 71]; // #0f2a47
const COBALT = [96, 165, 250]; // #60a5fa
const EMERALD = [52, 211, 153]; // #34d399
const WHITE = [255, 255, 255]; // #ffffff

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) {
      c = (c & 1) !== 0 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i += 1) {
    c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

function makePngChunk(type, data) {
  const typeBuf = Buffer.from(type, "ascii");
  const lenBuf = Buffer.alloc(4);
  lenBuf.writeUInt32BE(data.length, 0);
  const crcInput = Buffer.concat([typeBuf, data]);
  const crcBuf = Buffer.alloc(4);
  crcBuf.writeUInt32BE(crc32(crcInput), 0);
  return Buffer.concat([lenBuf, crcInput, crcBuf]);
}

function encodePng(width, height, colorType, pixelData) {
  const channels = colorType === 2 ? 3 : 4;
  const stride = width * channels;
  const rawScanlines = Buffer.alloc((stride + 1) * height);
  for (let y = 0; y < height; y += 1) {
    const rowStart = y * (stride + 1);
    rawScanlines[rowStart] = 0; // Filter type 0 (None) for deterministic output
    pixelData.copy(rawScanlines, rowStart + 1, y * stride, (y + 1) * stride);
  }

  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr.writeUInt8(8, 8); // bitDepth = 8
  ihdr.writeUInt8(colorType, 9);
  ihdr.writeUInt8(0, 10); // compression
  ihdr.writeUInt8(0, 11); // filter
  ihdr.writeUInt8(0, 12); // interlace

  const compressed = zlib.deflateSync(rawScanlines, { level: 9 });
  const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
  return Buffer.concat([
    signature,
    makePngChunk("IHDR", ihdr),
    makePngChunk("IDAT", compressed),
    makePngChunk("IEND", Buffer.alloc(0)),
  ]);
}

// Signed distance to axis-aligned rounded rectangle centered at (cx, cy) with half-extents (hx, hy) and corner radius r
function sdRoundedBox(px, py, cx, cy, hx, hy, r) {
  const qx = Math.abs(px - cx) - (hx - r);
  const qy = Math.abs(py - cy) - (hy - r);
  const outX = Math.max(qx, 0);
  const outY = Math.max(qy, 0);
  const outside = Math.hypot(outX, outY);
  const inside = Math.min(Math.max(qx, qy), 0);
  return outside + inside - r;
}

function sdRing(px, py, cx, cy, radius, halfThickness) {
  return Math.abs(Math.hypot(px - cx, py - cy) - radius) - halfThickness;
}

function sdRoundedRing(px, py, cx, cy, hx, hy, r, halfThickness) {
  return Math.abs(sdRoundedBox(px, py, cx, cy, hx, hy, r)) - halfThickness;
}

function clamp01(v) {
  if (v <= 0) return 0;
  if (v >= 1) return 1;
  return v;
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function blendOver(dst, srcRgb, srcAlpha) {
  const a = clamp01(srcAlpha);
  if (a <= 0) return;
  const outA = a + dst[3] * (1 - a);
  if (outA <= 1e-6) {
    dst[0] = 0;
    dst[1] = 0;
    dst[2] = 0;
    dst[3] = 0;
    return;
  }
  dst[0] = (srcRgb[0] * a + dst[0] * dst[3] * (1 - a)) / outA;
  dst[1] = (srcRgb[1] * a + dst[1] * dst[3] * (1 - a)) / outA;
  dst[2] = (srcRgb[2] * a + dst[2] * dst[3] * (1 - a)) / outA;
  dst[3] = outA;
}

/**
 * Normalized [0..1024] coordinate emblem evaluator for FinIntel "FI" monogram + 3 rising quantitative bars.
 * Kept strictly within radius <= 295 around (512, 512) so Android 66% adaptive safe zone is 100% respected.
 */
function sdMonogramWhite(nx, ny, scale = 1) {
  const cx = 512;
  const cy = 512;
  const x = cx + (nx - cx) / scale;
  const y = cy + (ny - cy) / scale;

  // Letter "F" (left side: x in [258..434], y in [366..658])
  const fStem = sdRoundedBox(x, y, 290, 512, 32, 146, 14);
  const fTop = sdRoundedBox(x, y, 350, 398, 92, 32, 14);
  const fMid = sdRoundedBox(x, y, 338, 508, 80, 29, 13);

  // Letter "I" (middle column: x in [464..528], y in [366..658])
  const iStem = sdRoundedBox(x, y, 496, 512, 32, 146, 14);

  return Math.min(fStem, fTop, fMid, iStem);
}

function sdCobaltBars(nx, ny, scale = 1) {
  const cx = 512;
  const cy = 512;
  const x = cx + (nx - cx) / scale;
  const y = cy + (ny - cy) / scale;

  // Rising quantitative bars 1 & 2 (x in [566..684], bottom aligned at y = 658)
  const bar1 = sdRoundedBox(x, y, 590, 586, 24, 72, 12);
  const bar2 = sdRoundedBox(x, y, 658, 546, 24, 112, 12);
  return Math.min(bar1, bar2);
}

function sdEmeraldSignalBar(nx, ny, scale = 1) {
  const cx = 512;
  const cy = 512;
  const x = cx + (nx - cx) / scale;
  const y = cy + (ny - cy) / scale;

  // Peak quantitative bar 3 + signal dot accent (x in [702..750], y in [366..658])
  return sdRoundedBox(x, y, 726, 512, 24, 146, 12);
}

function renderRaster(width, height, colorType, sampleFn) {
  const channels = colorType === 2 ? 3 : 4;
  const buf = Buffer.alloc(width * height * channels);
  const scaleTo1024 = 1024 / width;
  const aaWidth = scaleTo1024 * 0.85;
  const edgeThreshold = scaleTo1024 * 1.6;

  const out = [0, 0, 0, 0];
  const acc = [0, 0, 0, 0];

  for (let py = 0; py < height; py += 1) {
    for (let px = 0; px < width; px += 1) {
      const centerNx = (px + 0.5) * scaleTo1024;
      const centerNy = (py + 0.5) * scaleTo1024;
      const minEdgeDist = sampleFn(centerNx, centerNy, aaWidth, out, true);

      let r;
      let g;
      let b;
      let a;

      if (Math.abs(minEdgeDist) > edgeThreshold) {
        r = out[0];
        g = out[1];
        b = out[2];
        a = out[3];
      } else {
        // 4x4 supersampling on anti-aliased shape boundaries
        acc[0] = 0;
        acc[1] = 0;
        acc[2] = 0;
        acc[3] = 0;
        for (let sy = 0; sy < 4; sy += 1) {
          for (let sx = 0; sx < 4; sx += 1) {
            const subNx = (px + (sx + 0.5) * 0.25) * scaleTo1024;
            const subNy = (py + (sy + 0.5) * 0.25) * scaleTo1024;
            sampleFn(subNx, subNy, aaWidth * 0.5, out, false);
            acc[0] += out[0] * out[3];
            acc[1] += out[1] * out[3];
            acc[2] += out[2] * out[3];
            acc[3] += out[3];
          }
        }
        a = acc[3] / 16;
        if (a > 1e-6) {
          r = acc[0] / acc[3];
          g = acc[1] / acc[3];
          b = acc[2] / acc[3];
        } else {
          r = 0;
          g = 0;
          b = 0;
          a = 0;
        }
      }

      const idx = (py * width + px) * channels;
      buf[idx] = Math.round(Math.max(0, Math.min(255, r)));
      buf[idx + 1] = Math.round(Math.max(0, Math.min(255, g)));
      buf[idx + 2] = Math.round(Math.max(0, Math.min(255, b)));
      if (channels === 4) {
        buf[idx + 3] = Math.round(Math.max(0, Math.min(255, a * 255)));
      }
    }
  }

  return encodePng(width, height, colorType, buf);
}

function buildAppIconPng() {
  // 1024x1024 opaque RGB (colorType = 2) for iOS App Store Connect & primary store icon
  return renderRaster(1024, 1024, 2, (nx, ny, aa, out) => {
    const t = clamp01(ny / 1024);
    out[0] = lerp(NAVY_TOP[0], NAVY_BOTTOM[0], t);
    out[1] = lerp(NAVY_TOP[1], NAVY_BOTTOM[1], t);
    out[2] = lerp(NAVY_TOP[2], NAVY_BOTTOM[2], t);
    out[3] = 1;

    const dFrame = sdRoundedRing(nx, ny, 512, 512, 408, 408, 150, 5);
    const dWhite = sdMonogramWhite(nx, ny, 1.06);
    const dCobalt = sdCobaltBars(nx, ny, 1.06);
    const dEmerald = sdEmeraldSignalBar(nx, ny, 1.06);

    blendOver(out, COBALT, 0.28 * clamp01(0.5 - dFrame / aa));
    blendOver(out, WHITE, clamp01(0.5 - dWhite / aa));
    blendOver(out, COBALT, clamp01(0.5 - dCobalt / aa));
    blendOver(out, EMERALD, clamp01(0.5 - dEmerald / aa));

    return Math.min(Math.abs(dFrame), Math.abs(dWhite), Math.abs(dCobalt), Math.abs(dEmerald));
  });
}

function buildAdaptiveIconPng() {
  // 1024x1024 RGBA foreground strictly inside central 66% safe zone (r <= 298px)
  return renderRaster(1024, 1024, 6, (nx, ny, aa, out) => {
    out[0] = 0;
    out[1] = 0;
    out[2] = 0;
    out[3] = 0;

    const dSafeRing = sdRing(nx, ny, 512, 512, 290, 4.5);
    const dWhite = sdMonogramWhite(nx, ny, 0.86);
    const dCobalt = sdCobaltBars(nx, ny, 0.86);
    const dEmerald = sdEmeraldSignalBar(nx, ny, 0.86);

    blendOver(out, COBALT, 0.42 * clamp01(0.5 - dSafeRing / aa));
    blendOver(out, WHITE, clamp01(0.5 - dWhite / aa));
    blendOver(out, COBALT, clamp01(0.5 - dCobalt / aa));
    blendOver(out, EMERALD, clamp01(0.5 - dEmerald / aa));

    return Math.min(Math.abs(dSafeRing), Math.abs(dWhite), Math.abs(dCobalt), Math.abs(dEmerald));
  });
}

function buildSplashIconPng() {
  // 1024x1024 RGBA self-contained rounded-square navy badge for both light (#f8fafc) & dark (#0b0f14) splash
  return renderRaster(1024, 1024, 6, (nx, ny, aa, out) => {
    out[0] = 0;
    out[1] = 0;
    out[2] = 0;
    out[3] = 0;

    const dBadge = sdRoundedBox(nx, ny, 512, 512, 344, 344, 156);
    const dBorder = sdRoundedRing(nx, ny, 512, 512, 340, 340, 154, 6);
    const dWhite = sdMonogramWhite(nx, ny, 0.88);
    const dCobalt = sdCobaltBars(nx, ny, 0.88);
    const dEmerald = sdEmeraldSignalBar(nx, ny, 0.88);

    const t = clamp01((ny - 168) / 688);
    const bgRgb = [
      lerp(NAVY_TOP[0], NAVY_BOTTOM[0], t),
      lerp(NAVY_TOP[1], NAVY_BOTTOM[1], t),
      lerp(NAVY_TOP[2], NAVY_BOTTOM[2], t),
    ];

    blendOver(out, bgRgb, clamp01(0.5 - dBadge / aa));
    blendOver(out, COBALT, 0.65 * clamp01(0.5 - dBorder / aa));
    blendOver(out, WHITE, clamp01(0.5 - dWhite / aa));
    blendOver(out, COBALT, clamp01(0.5 - dCobalt / aa));
    blendOver(out, EMERALD, clamp01(0.5 - dEmerald / aa));

    return Math.min(
      Math.abs(dBadge),
      Math.abs(dBorder),
      Math.abs(dWhite),
      Math.abs(dCobalt),
      Math.abs(dEmerald),
    );
  });
}

function buildFaviconPng() {
  // 48x48 RGBA compact web favicon with bold legibility at browser tab scale
  return renderRaster(48, 48, 6, (nx, ny, aa, out) => {
    out[0] = 0;
    out[1] = 0;
    out[2] = 0;
    out[3] = 0;

    const dBadge = sdRoundedBox(nx, ny, 512, 512, 468, 468, 210);
    const dBorder = sdRoundedRing(nx, ny, 512, 512, 452, 452, 200, 16);
    const dWhite = sdMonogramWhite(nx, ny, 1.18);
    const dCobalt = sdCobaltBars(nx, ny, 1.18);
    const dEmerald = sdEmeraldSignalBar(nx, ny, 1.18);

    const t = clamp01(ny / 1024);
    const bgRgb = [
      lerp(NAVY_TOP[0], NAVY_BOTTOM[0], t),
      lerp(NAVY_TOP[1], NAVY_BOTTOM[1], t),
      lerp(NAVY_TOP[2], NAVY_BOTTOM[2], t),
    ];

    blendOver(out, bgRgb, clamp01(0.5 - dBadge / aa));
    blendOver(out, COBALT, 0.55 * clamp01(0.5 - dBorder / aa));
    blendOver(out, WHITE, clamp01(0.5 - dWhite / aa));
    blendOver(out, COBALT, clamp01(0.5 - dCobalt / aa));
    blendOver(out, EMERALD, clamp01(0.5 - dEmerald / aa));

    return Math.min(
      Math.abs(dBadge),
      Math.abs(dBorder),
      Math.abs(dWhite),
      Math.abs(dCobalt),
      Math.abs(dEmerald),
    );
  });
}

const TARGETS = [
  { filename: "icon.png", build: buildAppIconPng },
  { filename: "adaptive-icon.png", build: buildAdaptiveIconPng },
  { filename: "splash-icon.png", build: buildSplashIconPng },
  { filename: "favicon.png", build: buildFaviconPng },
];

const checkOnly = process.argv.includes("--check");
fs.mkdirSync(ASSETS_DIR, { recursive: true });

const mismatches = [];
for (const target of TARGETS) {
  const expectedBuf = target.build();
  const outPath = path.join(ASSETS_DIR, target.filename);
  if (checkOnly) {
    if (!fs.existsSync(outPath)) {
      mismatches.push(`Missing ${target.filename}`);
      continue;
    }
    const actualBuf = fs.readFileSync(outPath);
    if (!actualBuf.equals(expectedBuf)) {
      mismatches.push(`Byte mismatch in ${target.filename}`);
    }
  } else {
    fs.writeFileSync(outPath, expectedBuf);
    console.log(`Generated ${target.filename} (${expectedBuf.length} bytes)`);
  }
}

if (checkOnly) {
  if (mismatches.length > 0) {
    console.error(`Brand assets check FAILED: ${mismatches.join("; ")}`);
    process.exit(1);
  }
  console.log("Brand assets check PASSED (all 4 PNGs deterministic and up to date).");
}
