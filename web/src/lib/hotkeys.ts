/** Keyboard shortcuts of the desktop web / shell (not inside the Android app): Space — play/pause,
 * ↑/↓ — volume, `/` — focus the search. Only where a fine pointer (a mouse) exists, and never while
 * typing in a field. Wired once from `App`. */
import { useEffect } from 'react';
import { navigate } from './router';
import { setVolume, toggle, useListen } from './listen';
import { EMBEDDED } from './embedded';

/** The listen store keeps `volume` private (`lib/listen.ts` is not to be touched), so a tiny hidden
 * subscriber mirrors it here for the arrow keys. */
let volume = 1;

/** Rendered once (invisibly) from `App`: keeps the mirror above in sync. */
export function VolumeMirror() {
  useEffect(() => {
    volume = 1;
  }, []);
  const v = useListen((s) => s.volume);
  volume = v;
  return null;
}

function typing(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  if (!t) return false;
  const tag = t.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t.isContentEditable;
}

export function startHotkeys(): () => void {
  if (EMBEDDED || !window.matchMedia('(pointer: fine)').matches) return () => undefined;
  const onKey = (e: KeyboardEvent) => {
    if (typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.code === 'Space') {
      e.preventDefault(); // no page scroll
      toggle();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setVolume(Math.min(1, Math.round((volume + 0.05) * 100) / 100));
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      setVolume(Math.max(0, Math.round((volume - 0.05) * 100) / 100));
    } else if (e.key === '/') {
      e.preventDefault();
      if (window.location.hash.startsWith('#/search')) {
        (document.querySelector('input[type="search"]') as HTMLInputElement | null)?.focus();
      } else {
        navigate('/search');
      }
    }
  };
  window.addEventListener('keydown', onKey);
  return () => window.removeEventListener('keydown', onKey);
}
