/** Theme of the standalone PWA: «как в системе», светлая или тёмная (переключатель в «Ещё»).
 * Inside the Android app the theme is the app's own (`lib/embedded.ts`, `.hm-light`) — there this
 * module does nothing. The choice is applied as `data-theme` on `<html>`, so the very first paint
 * is already right (index.css styles both palettes through variables only). */
import { useSyncExternalStore } from 'react';
import { EMBEDDED } from './embedded';

export type ThemeChoice = 'system' | 'light' | 'dark';

const KEY = 'hm-theme';
const ORDER: ThemeChoice[] = ['system', 'light', 'dark'];

const LABELS: Record<ThemeChoice, string> = {
  system: 'Как в системе',
  light: 'Светлая',
  dark: 'Тёмная',
};

/** Short label of the current choice (for the settings row). */
export const themeLabel = (c: ThemeChoice) => LABELS[c];

function load(): ThemeChoice {
  if (EMBEDDED) return 'system';
  try {
    const v = localStorage.getItem(KEY) as ThemeChoice | null;
    return v && ORDER.includes(v) ? v : 'system';
  } catch {
    return 'system';
  }
}

let choice: ThemeChoice = load();
const listeners = new Set<() => void>();

const media = window.matchMedia('(prefers-color-scheme: light)');

function resolved(): 'light' | 'dark' {
  return choice === 'system' ? (media.matches ? 'light' : 'dark') : choice;
}

function apply() {
  if (EMBEDDED) return;
  document.documentElement.dataset.theme = resolved();
}

apply();
// the system palette can change while the app is open («как в системе» follows it)
media.addEventListener('change', () => {
  if (choice === 'system') apply();
});

export function setTheme(c: ThemeChoice) {
  choice = c;
  try {
    if (c === 'system') localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, c);
  } catch {
    /* storage unavailable: the choice lives until reload */
  }
  apply();
  listeners.forEach((l) => l());
}

/** Cycle «как в системе» → светлая → тёмная (one tap in «Ещё»). */
export function cycleTheme(): ThemeChoice {
  const next = ORDER[(ORDER.indexOf(choice) + 1) % ORDER.length];
  setTheme(next);
  return next;
}

export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => choice,
    () => choice,
  );
}
