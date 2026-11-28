/** Управление музыкой из оболочки: трей и медиаклавиши.

 * Оболочка (Electron) не видит плеер страницы, поэтому страница сама выставляет две функции на `window`:
 * `__wibeControl('toggle' | 'next' | 'prev')` и `__wibeState()` → JSON «что играет». Shell вызывает их время от
 * времени и рисует меню трея; в браузере ничего не происходит — функции просто лежат без вызовов.
 * Никаких событий клавиатуры здесь не подделываем: только те действия, которые есть в интерфейсе. */
import { getListenState, next, prev, toggle } from './listen';

interface ShellState {
  playing: boolean;
  title: string | null;
  artist: string | null;
  hasTrack: boolean;
}

declare global {
  interface Window {
    __wibeControl?: (cmd: string) => void;
    __wibeState?: () => string;
  }
}

export function installSystemControls(): void {
  if (typeof window === 'undefined') return;
  window.__wibeControl = (cmd: string) => {
    if (cmd === 'toggle') toggle();
    else if (cmd === 'next') next();
    else if (cmd === 'prev') prev();
  };
  window.__wibeState = () => {
    const s = getListenState();
    const state: ShellState = {
      playing: s.phase === 'playing',
      title: s.track?.title ?? null,
      artist: s.track?.artist ?? null,
      hasTrack: !!s.track,
    };
    return JSON.stringify(state);
  };
}
