import { EMBEDDED } from './embedded';

let cached: boolean | null = null;

/**
 * Whether this device can draw a WebGL scene at all. The SVG map needs no WebGL, so a device without it is not left
 * with a broken view: the callers keep the 2D map. Inside the Android app's WebView the bar is higher — a two-core
 * phone would spend more time on the 3D view than it is worth, and the app already shows the 2D map elsewhere.
 */
export function canRender3D(): boolean {
  if (cached != null) return cached;
  cached = false;
  try {
    if (EMBEDDED && (navigator.hardwareConcurrency || 0) < 4) return cached;
    const probe = document.createElement('canvas');
    const gl = probe.getContext('webgl2') ?? probe.getContext('webgl');
    if (!gl) return cached;
    // drivers allow only a handful of live contexts: give this one back instead of leaking it for the whole session
    (gl as WebGLRenderingContext).getExtension('WEBGL_lose_context')?.loseContext();
    cached = true;
  } catch {
    cached = false;
  }
  return cached;
}
