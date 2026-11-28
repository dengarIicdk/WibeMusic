/** Мост в Android-оболочку (`MainActivity`): она добавляет `window.WibeMusicNative`, когда приложение запущено
 * на телефоне. Без него всё работает как обычный PWA — функции просто не показываются. */
export interface NativeTrack {
  ref: string;
  artist: string;
  title: string;
  album?: string | null;
  duration_s?: number | null;
  cover_url?: string | null;
}

interface NativeBridge {
  saveTrack(json: string): void;
  setPlaying(playing: boolean): void;
  exportSave(withAudio: boolean): void;
  importSave(): void;
  isOffline(): boolean;
  serverUrl(): string;
}

function bridge(): NativeBridge | null {
  const b = (window as unknown as { WibeMusicNative?: NativeBridge }).WibeMusicNative;
  return b ?? null;
}

/** Приложение на телефоне (а не браузер): можно сохранять музыку в постоянное хранилище Android. */
export function hasNative(): boolean {
  return bridge() !== null;
}

/** Режим «только скачанное»: оболочка не ходит в сеть, поэтому офлайн-скачивание тут выключено. */
export function isNativeOffline(): boolean {
  try {
    return bridge()?.isOffline() === true;
  } catch {
    return false;
  }
}

/** Скачать трек в `filesDir` телефона (переживает очистку кэша браузера). */
export function saveToPhone(track: NativeTrack): void {
  try {
    bridge()?.saveTrack(JSON.stringify(track));
  } catch {
    /* оболочка старой версии: просто ничего не делаем */
  }
}

/** Сказать оболочке, что играет музыка: она держит WakeLock и уведомление только в это время. */
export function reportPlayback(playing: boolean): void {
  try {
    bridge()?.setPlaying(playing);
  } catch {
    /* нет моста — нет и службы */
  }
}

/** Системный диалог сохранения .zip (Storage Access Framework), потоково, без загрузки в память. */
export function exportSaveToPhone(withAudio: boolean): void {
  bridge()?.exportSave(withAudio);
}

/** Системный выбор .zip для импорта сохранения. */
export function importSaveFromPhone(): void {
  bridge()?.importSave();
}
