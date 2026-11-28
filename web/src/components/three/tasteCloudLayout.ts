import type { Dot } from '../charts/ScatterMap';

/** Enough for a whole taste profile (the Hub caps it at 600 + seeds and 👎) and cheap on an integrated GPU. */
export const MAX_CLOUD_DOTS = 4000;

export interface CloudDot {
  key: string;
  /** world position inside the unit ball */
  x: number;
  y: number;
  z: number;
  /** world radius of the sphere instance */
  size: number;
  /** 0..1 linear rgb */
  rgb: [number, number, number];
  dim: boolean;
  /** the vertical axis really carries data (the server gave z); otherwise it is a decoration of the key */
  depth: boolean;
}

/**
 * Stable 0..1 from a key (FNV-1a). The depth axis must not jump when the map is redrawn: a random z would make every
 * dot hop on each render, and the same song would sit in a different place after a reload.
 */
export function hash01(key: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < key.length; i++) {
    h ^= key.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  // a well-mixed 32-bit value: the low bits of FNV alone are too regular for nearby keys
  h ^= h >>> 15;
  h = Math.imul(h, 0x2545f491);
  h ^= h >>> 13;
  return (h >>> 0) / 4294967296;
}

export interface LayoutOptions {
  /** how far the decorative depth axis spreads, as a fraction of the radius of the 2D cloud (0.35 — a lens, not a ball) */
  spread?: number;
  /** called for a CSS color (`var(--color-facet-1)`, `oklch(...)`, `#abc`): the caller resolves it to rgb */
  color: (css: string) => [number, number, number];
  /** xs/ys limits, e.g. from an animated cloud; by default the data's own bounds */
  maxDots?: number;
}

/**
 * The map's dots → a unit ball. `x`/`y` are the map's own 2D coordinates (the server's PCA projection, already
 * centred), scaled so the whole cloud fits in a sphere of radius 1. The third axis: `z` of the point if the projection
 * has one, else a deterministic spread of the key — the 2D map has no depth of its own, and an invented one that jumps
 * between renders would look broken rather than 3D.
 */
export function layoutCloud(dots: ReadonlyArray<Dot & { z?: number | null }>, opts: LayoutOptions): CloudDot[] {
  const max = Math.max(1, opts.maxDots ?? MAX_CLOUD_DOTS);
  const spread = opts.spread ?? 0.35;
  if (!dots.length) return [];

  // too many dots: keep the biggest (those are the songs with weight) — a stable pick, not a random one
  const kept = dots.length > max
    ? [...dots].sort((a, b) => b.r - a.r).slice(0, max)
    : dots;

  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, z0 = Infinity, z1 = -Infinity;
  let hasZ = false;
  for (const d of kept) {
    x0 = Math.min(x0, d.x); x1 = Math.max(x1, d.x);
    y0 = Math.min(y0, d.y); y1 = Math.max(y1, d.y);
    if (typeof d.z === 'number' && Number.isFinite(d.z)) {
      hasZ = true;
      z0 = Math.min(z0, d.z); z1 = Math.max(z1, d.z);
    }
  }
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  const half = Math.max((x1 - x0) / 2, (y1 - y0) / 2, 1e-6);
  const k = 1 / half; // → x and y in [-1, 1]
  const zSpan = hasZ ? Math.max((z1 - z0) / 2, 1e-6) : 1;

  return kept.map((d) => {
    const z = hasZ && typeof d.z === 'number' && Number.isFinite(d.z)
      ? ((d.z - (z0 + z1) / 2) / zSpan) * spread
      : (hash01(d.id) * 2 - 1) * spread;
    return {
      key: d.id,
      x: (d.x - cx) * k,
      y: (d.y - cy) * k,
      z,
      // the SVG radius (2.5..11 of a 700-unit map) → a sphere that reads the same at the camera's distance
      size: 0.011 + (d.r / 11) * 0.026,
      rgb: opts.color(d.color),
      dim: !!d.dim,
      depth: hasZ,
    };
  });
}
