import { useEffect, useRef, useState } from 'react';
import {
  Color, DirectionalLight, HemisphereLight, InstancedMesh, MeshLambertMaterial, Object3D, PerspectiveCamera,
  SRGBColorSpace, Scene, SphereGeometry, Vector3, WebGLRenderer,
} from 'three';
import type { Dot } from '../charts/ScatterMap';
import { Notice } from '../ui';
import { canRender3D } from '../../lib/webgl';
import { layoutCloud, type CloudDot } from './tasteCloudLayout';

interface Props {
  dots: Dot[];
  selected?: string | null;
  /** keys that do not match the search: drawn dimmed, without rebuilding the scene */
  dimmed?: ReadonlySet<string>;
  onPick: (key: string | null) => void;
  /** the renderer could not start (no WebGL, context lost): the caller falls back to the SVG map */
  onFail: () => void;
  height?: number;
}

const PICK_PX = 26; // a tap picks the nearest dot within this many pixels: a sphere is ~3 px, a finger is 40
const TILT = 0.18;
const NONE: ReadonlySet<string> = new Set();

/** CSS colors of the map come from tokens (`var(--color-facet-3)`, may be `oklch(...)`): a 2D canvas normalizes any of
 * them to hex/rgb for us, and the result is cached per string — resolving on every write would be wasteful. */
function makeColorReader(): (css: string) => [number, number, number] {
  const ctx = document.createElement('canvas').getContext('2d');
  const cache = new Map<string, [number, number, number]>();
  const hex = (s: string): [number, number, number] => {
    const v = s.slice(1);
    if (v.length === 3) return [0, 1, 2].map((i) => parseInt(v[i] + v[i], 16) / 255) as [number, number, number];
    return [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16) / 255) as [number, number, number];
  };
  return (css) => {
    const got = cache.get(css);
    if (got) return got;
    let value = css.trim();
    if (value.startsWith('var(')) {
      const name = value.slice(4, value.indexOf(')')).split(',')[0].trim();
      value = getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888888';
    }
    let rgb: [number, number, number] = [0.55, 0.55, 0.55];
    if (ctx) {
      ctx.fillStyle = '#000000';
      ctx.fillStyle = value; // the browser normalizes anything it understands
      const out = String(ctx.fillStyle);
      if (out.startsWith('#')) rgb = hex(out);
      else {
        const n = out.match(/[\d.]+/g)?.map(Number);
        if (n && n.length >= 3) rgb = [n[0] / 255, n[1] / 255, n[2] / 255];
      }
    }
    cache.set(css, rgb);
    return rgb;
  };
}

/**
 * The taste map as a 3D cloud: one instanced draw call for every song, so a whole profile (the Hub caps it at 600 plus
 * seeds and 👎) costs the GPU as much as a single object. Three.js is loaded only for this view (`lazy`), the frame loop
 * stops when the view is scrolled away or the tab is hidden, and a device without WebGL keeps the SVG map.
 *
 * The depth axis comes from the data when the projection has one; otherwise it is a stable function of the song's key,
 * so dots never hop between renders.
 */
interface CloudApi {
  select: (key: string | null) => void;
  dim: (keys: ReadonlySet<string>) => void;
}

export default function TasteCloud3D({ dots, selected, dimmed, onPick, onFail, height = 360 }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const pickRef = useRef(onPick);
  const apiRef = useRef<CloudApi | null>(null);
  const [failReason, setFailReason] = useState<string | null>(() => (canRender3D() ? null : 'нет WebGL'));
  const failed = failReason !== null;
  pickRef.current = onPick;

  useEffect(() => {
    if (failed) {
      onFail();
      return;
    }
    const host = hostRef.current;
    if (!host) return;
    // The canvas is created here, not by React: a cleanup that gives the context back (`forceContextLoss`) leaves the
    // element unusable, and a re-mount of the same element (StrictMode, a tab switch) would get a dead context. A fresh
    // element per mount keeps both: no leaked contexts and no broken second mount.
    const canvas = document.createElement('canvas');
    canvas.className = 'block h-full w-full touch-none rounded-xl outline-none';
    canvas.setAttribute('role', 'application');
    canvas.tabIndex = 0;
    canvas.setAttribute(
      'aria-label',
      'Карта вкуса в 3D: стрелки поворачивают, «+» и «−» меняют масштаб, тап открывает песню. Список песен ниже — текстовая версия карты.',
    );
    host.appendChild(canvas);

    const points: CloudDot[] = layoutCloud(dots, { color: makeColorReader() });
    if (!points.length) return;

    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({ canvas, antialias: false, alpha: true, powerPreference: 'high-performance' });
    } catch (e) {
      console.warn('карта: 3D-рендерер не создался', e);
      setFailReason('WebGL не запустился');
      return;
    }
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    // a phone at 3× would shade nine times the pixels for no visible gain; 1.5 keeps text-free dots crisp
    const dpr = Math.min(window.devicePixelRatio || 1, canvas.clientWidth < 520 ? 1.5 : 2);
    renderer.setPixelRatio(dpr);
    renderer.setClearAlpha(0);

    const scene = new Scene();
    const camera = new PerspectiveCamera(45, 1, 0.1, 60);
    // frame the cloud itself: a profile of 12 songs and one of 600 both fill the view without empty margins. The 90th
    // percentile, not the farthest dot: one outlier must not shrink everything else into the middle of the panel.
    const reach = points
      .map((d) => Math.hypot(d.x, d.y, d.z) + d.size)
      .sort((a, b) => a - b)[Math.max(0, Math.floor(points.length * 0.9) - 1)] ?? 1;
    const baseDist = Math.max(1.1, (reach / Math.sin((camera.fov * Math.PI) / 360)) * 0.9);
    const zoomMin = baseDist * 0.55;
    const zoomMax = baseDist * 1.9;
    camera.position.set(0, 0, baseDist);

    const geometry = new SphereGeometry(1, 8, 6);
    // a lit sphere reads as a sphere; flat basic material would make the cloud look like a scatter of dots
    const material = new MeshLambertMaterial({ transparent: true, opacity: 0.97 });
    scene.add(new HemisphereLight(0xffffff, 0x2a2a40, 2.4));
    const sun = new DirectionalLight(0xffffff, 1.6);
    sun.position.set(1.4, 1.8, 2.6);
    scene.add(sun);
    const mesh = new InstancedMesh(geometry, material, points.length);
    mesh.frustumCulled = false; // the bounding sphere is computed from one instance, the cloud fills the volume
    const group = new Object3D();
    group.rotation.x = TILT;
    group.add(mesh);
    scene.add(group);

    const dummy = new Object3D();
    const color = new Color();
    let needsRender = true;
    let pickedKey: string | null = selected ?? null;
    let dimSet: ReadonlySet<string> = dimmed ?? NONE;

    const write = (i: number, dot: CloudDot) => {
      const highlight = dot.key === pickedKey;
      dummy.position.set(dot.x, dot.y, dot.z);
      dummy.scale.setScalar(highlight ? dot.size * 2.2 : dot.size);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
      const k = (dimSet.has(dot.key) || dot.dim) && !highlight ? 0.55 : 1;
      color.setRGB(dot.rgb[0] * k, dot.rgb[1] * k, dot.rgb[2] * k, SRGBColorSpace);
      mesh.setColorAt(i, color);
    };
    const repaint = (keys?: Iterable<string>) => {
      if (keys) {
        const wanted = new Set(keys);
        points.forEach((d, i) => {
          if (wanted.has(d.key)) write(i, d);
        });
      } else {
        points.forEach((d, i) => write(i, d));
      }
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
      needsRender = true;
    };
    repaint();

    // a new selection or a new search filter is a write to a few instances, never a rebuild of the scene
    apiRef.current = {
      select: (key) => {
        if (key === pickedKey) return;
        const before = pickedKey;
        pickedKey = key;
        repaint(before ? [before, key].filter(Boolean) as string[] : [key].filter(Boolean) as string[]);
      },
      dim: (keys) => {
        dimSet = keys;
        repaint();
      },
    };

    // --- size ---------------------------------------------------------------------------------------------
    let width = 0;
    let heightPx = 0;
    const resize = () => {
      const w = Math.max(1, canvas.clientWidth);
      const h = Math.max(1, canvas.clientHeight);
      if (w === width && h === heightPx) return;
      width = w;
      heightPx = h;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      needsRender = true;
    };
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    resize();

    // --- frame loop: only while the view is on screen and the tab is visible -------------------------------
    let visible = true;
    let pageVisible = !document.hidden;
    let raf = 0;
    let last = 0;
    let lastTouch = 0;
    let dragging = false;

    const frame = (t: number) => {
      raf = requestAnimationFrame(frame);
      if (!visible || !pageVisible || t - last < 26) return; // ~38 fps is plenty for a slow spin
      last = t;
      if (!reduce && !dragging && t - lastTouch > 4000) {
        group.rotation.y += 0.004;
        needsRender = true;
      }
      if (!needsRender) return;
      needsRender = false;
      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(frame);

    const io = new IntersectionObserver((entries) => {
      visible = entries.some((e) => e.isIntersecting);
      if (visible) needsRender = true;
    }, { threshold: 0.01 });
    io.observe(canvas);
    const onVisibility = () => {
      pageVisible = !document.hidden;
      if (pageVisible) needsRender = true;
    };
    document.addEventListener('visibilitychange', onVisibility);

    // --- pointer: drag rotates, wheel/pinch zooms, a tap picks ---------------------------------------------
    const pointers = new Map<number, { x: number; y: number }>();
    let down: { x: number; y: number; t: number; moved: number } | null = null;
    let pinch: number | null = null;

    const local = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      return { x: e.clientX - r.left, y: e.clientY - r.top };
    };
    const spread = () => {
      const [a, b] = [...pointers.values()];
      return a && b ? Math.hypot(a.x - b.x, a.y - b.y) : 0;
    };

    const onDown = (e: PointerEvent) => {
      canvas.setPointerCapture?.(e.pointerId);
      pointers.set(e.pointerId, local(e));
      if (pointers.size === 1) down = { ...local(e), t: performance.now(), moved: 0 };
      if (pointers.size === 2) pinch = spread();
      lastTouch = performance.now();
    };
    const onMove = (e: PointerEvent) => {
      const prev = pointers.get(e.pointerId);
      if (!prev) return;
      const at = local(e);
      pointers.set(e.pointerId, at);
      if (pointers.size === 2) {
        const d = spread();
        if (pinch && d > 0) {
          camera.position.z = Math.min(zoomMax, Math.max(zoomMin, camera.position.z * (pinch / d)));
          pinch = d;
          needsRender = true;
        }
        return;
      }
      const dx = at.x - prev.x;
      const dy = at.y - prev.y;
      if (down) down.moved += Math.hypot(dx, dy);
      if (down && down.moved > 4) {
        dragging = true;
        group.rotation.y += dx * 0.006;
        group.rotation.x = Math.max(-1.2, Math.min(1.2, group.rotation.x + dy * 0.006));
        needsRender = true;
        lastTouch = performance.now();
      }
    };
    const onUp = (e: PointerEvent) => {
      const start = down;
      pointers.delete(e.pointerId);
      if (pointers.size < 2) pinch = null;
      if (pointers.size === 0) {
        dragging = false;
        down = null;
      }
      if (!start || start.moved > 6 || performance.now() - start.t > 600) return;
      // a tap: the nearest dot in screen space (a sphere is ~3 px, so a raycast against it would miss a finger)
      group.updateMatrixWorld();
      camera.updateMatrixWorld();
      const v = new Vector3();
      const p = local(e);
      let best: string | null = null;
      let bestD = PICK_PX;
      for (const d of points) {
        v.set(d.x, d.y, d.z).applyMatrix4(mesh.matrixWorld).project(camera);
        if (v.z > 1) continue;
        const dist = Math.hypot((v.x * 0.5 + 0.5) * width - p.x, (-v.y * 0.5 + 0.5) * heightPx - p.y);
        if (dist < bestD) {
          bestD = dist;
          best = d.key;
        }
      }
      pickRef.current(best);
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault(); // the page's own zoom must not fight the camera
      camera.position.z = Math.min(zoomMax, Math.max(zoomMin, camera.position.z * Math.exp(e.deltaY * 0.0012)));
      needsRender = true;
      lastTouch = performance.now();
    };
    const onKey = (e: KeyboardEvent) => {
      const turn = 0.12;
      if (e.key === 'ArrowLeft') group.rotation.y -= turn;
      else if (e.key === 'ArrowRight') group.rotation.y += turn;
      else if (e.key === 'ArrowUp') group.rotation.x = Math.max(-1.2, group.rotation.x - turn);
      else if (e.key === 'ArrowDown') group.rotation.x = Math.min(1.2, group.rotation.x + turn);
      else if (e.key === '+' || e.key === '=') camera.position.z = Math.max(zoomMin, camera.position.z * 0.9);
      else if (e.key === '-') camera.position.z = Math.min(zoomMax, camera.position.z * 1.1);
      else return;
      e.preventDefault();
      needsRender = true;
      lastTouch = performance.now();
    };

    canvas.addEventListener('pointerdown', onDown);
    canvas.addEventListener('pointermove', onMove);
    canvas.addEventListener('pointerup', onUp);
    canvas.addEventListener('pointercancel', onUp);
    canvas.addEventListener('wheel', onWheel, { passive: false });
    canvas.addEventListener('keydown', onKey);

    const onLost = (e: Event) => {
      e.preventDefault();
      console.warn('карта: WebGL-контекст потерян');
      setFailReason('WebGL-контекст потерян');
    };
    canvas.addEventListener('webglcontextlost', onLost);

    return () => {
      cancelAnimationFrame(raf);
      io.disconnect();
      ro.disconnect();
      document.removeEventListener('visibilitychange', onVisibility);
      canvas.removeEventListener('pointerdown', onDown);
      canvas.removeEventListener('pointermove', onMove);
      canvas.removeEventListener('pointerup', onUp);
      canvas.removeEventListener('pointercancel', onUp);
      canvas.removeEventListener('wheel', onWheel);
      canvas.removeEventListener('keydown', onKey);
      canvas.removeEventListener('webglcontextlost', onLost);
      apiRef.current = null;
      geometry.dispose();
      material.dispose();
      mesh.dispose();
      renderer.dispose();
      renderer.forceContextLoss(); // Android WebView allows only a few live contexts: give this one back
      canvas.remove();
    };
    // rotation and zoom live inside this effect on purpose: a parent re-render must not rebuild the scene.
    // `dots` is memoized by the caller, so this runs when the data actually changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dots, failed]);

  useEffect(() => {
    apiRef.current?.select(selected ?? null);
  }, [selected]);

  useEffect(() => {
    apiRef.current?.dim(dimmed ?? NONE);
  }, [dimmed]);

  if (failed) {
    return (
      <Notice>
        3D-вид не запустился на этом устройстве ({failReason}) — карта показана в обычном виде, данные те же.
      </Notice>
    );
  }

  return (
    <div className="relative mx-auto max-w-3xl">
      <div
        ref={hostRef}
        className="w-full overflow-hidden rounded-xl bg-surface/60 focus-within:ring-2 focus-within:ring-accent"
        style={{ height }}
      />
      <p className="mt-1 text-center text-[11px] text-muted">Потяните — поворот · колесо или щипок — масштаб · тап — песня</p>
    </div>
  );
}
