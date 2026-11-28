/**
 * Онлайн / офлайн — как приложение добывает музыку.
 *
 * `online`  — всё как обычно: каталог Deezer, YouTube, подбор волны снаружи.
 * `offline` — только то, что уже лежит в библиотеке: поиск идёт по своим файлам, волна собирается из них,
 *             и ни одного запроса наружу. Это режим «в метро / в самолёте / без VPN».
 *
 * Выбор живёт в localStorage и переживает перезапуск. Экран «Ещё» переключает, остальные экраны читают
 * через useNetMode(); запросы принимают решение в момент вызова (netMode()).
 */

import { useEffect, useState } from 'react';

export type NetMode = 'online' | 'offline';

const KEY = 'hm-net-mode';

function read(): NetMode {
  try {
    return localStorage.getItem(KEY) === 'offline' ? 'offline' : 'online';
  } catch {
    return 'online';
  }
}

let current: NetMode = read();
const listeners = new Set<() => void>();

/** Текущий режим, без подписки: для обработчиков и запросов. */
export function netMode(): NetMode {
  return current;
}

export function isOffline(): boolean {
  return current === 'offline';
}

export function setNetMode(mode: NetMode): void {
  if (mode === current) return;
  current = mode;
  try {
    localStorage.setItem(KEY, mode);
  } catch {
    /* приватный режим: до перезапуска живёт в памяти */
  }
  for (const l of listeners) l();
}

export function useNetMode(): [NetMode, (mode: NetMode) => void] {
  const [mode, setMode] = useState<NetMode>(current);
  useEffect(() => {
    const update = () => setMode(current);
    listeners.add(update);
    update();
    return () => { listeners.delete(update); };
  }, []);
  return [mode, setNetMode];
}
