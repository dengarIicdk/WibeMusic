import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { Button, Card, ErrorState, PageHeader, SkeletonRows, Spinner } from '../components/ui';
import { fmtSize } from '../lib/format';
import { useAsync } from '../lib/hooks';
import { attempt, confirmDialog } from '../lib/ui';

/** «Ещё» → «Хранилище»: где лежит музыка, сколько места, свои папки и пересканирование. */
export function StoragePage() {
  const storage = useAsync((s) => api.storage(s), []);
  const [root, setRoot] = useState('');
  const [folder, setFolder] = useState('');
  const [folders, setFolders] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [needRestart, setNeedRestart] = useState(false);
  const [restarting, setRestarting] = useState(false);

  useEffect(() => {
    if (!storage.data) return;
    setRoot(storage.data.music_root);
    setFolders(storage.data.folders.map((f) => f.path));
    if (storage.data.need_restart) setNeedRestart(true);
  }, [storage.data]);

  const saveRoot = async () => {
    if (!root.trim() || root.trim() === storage.data?.music_root) return;
    const ok = await confirmDialog({
      title: 'Сменить папку музыки?',
      body: 'Скачанные файлы не переносятся сами: скачивания пойдут в новую папку, а старую можно добавить как свою коллекцию. Изменение применится после перезапуска.',
      okLabel: 'Сменить',
      danger: true,
    });
    if (!ok) return;
    setBusy('root');
    const result = await attempt(() => api.saveStorage({ music_root: root.trim() }), 'Папка сохранена');
    if (result) setNeedRestart(true);
    setBusy(null);
  };

  const saveFolders = async (next: string[]) => {
    setBusy('folders');
    const result = await attempt(() => api.saveStorage({ folders: next }), 'Список папок сохранён');
    if (result) {
      setFolders(result.folders.map((f) => f.path));
      setNeedRestart(true);
    }
    setBusy(null);
  };

  const addFolder = () => {
    const value = folder.trim();
    if (!value) return;
    const next = [...new Set([...folders, value])];
    setFolder('');
    void saveFolders(next);
  };

  const rescan = async () => {
    setBusy('rescan');
    await attempt(() => api.rescan(), 'Пересканирование запущено');
    setBusy(null);
  };

  const restart = async () => {
    setRestarting(true);
    try {
      await api.restart();
    } catch {
      /* the process may go away before answering */
    }
    const started = Date.now();
    const timer = window.setInterval(async () => {
      try {
        const res = await fetch('/healthz', { cache: 'no-store' });
        if (res.ok) {
          window.clearInterval(timer);
          window.location.reload();
        }
      } catch {
        /* still restarting */
      }
      if (Date.now() - started > 60_000) window.clearInterval(timer);
    }, 1500);
  };

  if (storage.loading && !storage.data) return <SkeletonRows n={4} />;
  if (storage.error && !storage.data) return <ErrorState text={storage.error} onRetry={() => storage.reload()} />;
  const s = storage.data!;
  const used = s.total_bytes != null && s.free_bytes != null ? s.total_bytes - s.free_bytes : null;

  return (
    <div className="pb-8">
      <PageHeader title="Хранилище" sub="Где лежит музыка и сколько места она занимает" />

      {needRestart && (
        <Card className="mx-4 mb-3 flex items-center gap-3 p-4">
          <div className="min-w-0 flex-1 text-sm">Настройки сохранены. Для применения перезапустите службы.</div>
          <Button small icon="refresh" busy={restarting} onClick={restart}>Перезапустить</Button>
        </Card>
      )}

      <Card className="mx-4 mb-3 p-4">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-sm text-muted">Папка музыки</span>
          <span className="text-xs text-fg">{s.music_root}</span>
        </div>
        <div className="mt-1 flex items-baseline justify-between gap-3">
          <span className="text-sm text-muted">Библиотека</span>
          <span className="text-xs tabular-nums">{s.library_bytes != null ? fmtSize(s.library_bytes) : '—'}</span>
        </div>
        {used != null && (
          <div className="mt-1 flex items-baseline justify-between gap-3">
            <span className="text-sm text-muted">Диск</span>
            <span className="text-xs tabular-nums">
              свободно {fmtSize(s.free_bytes!)} из {fmtSize(s.total_bytes!)}
            </span>
          </div>
        )}
        <div className="mt-3">
          <Button small icon="refresh" busy={busy === 'rescan'} onClick={rescan}>Пересканировать</Button>
        </div>
      </Card>

      <Card className="mx-4 mb-3 p-4">
        <h2 className="text-sm font-semibold">Сменить папку музыки</h2>
        <p className="mt-1 text-xs leading-relaxed text-muted">
          Куда приложение скачивает и где живёт библиотека. Файлы не переносятся: старая папка останется как есть.
        </p>
        <input
          value={root}
          onChange={(e) => setRoot(e.target.value)}
          spellCheck={false}
          autoCapitalize="off"
          placeholder="D:\Music\WibeMusic"
          className="mt-2 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm outline-none focus-visible:border-accent"
        />
        <div className="mt-2">
          <Button small busy={busy === 'root'} onClick={saveRoot}>Сохранить папку</Button>
        </div>
      </Card>

      <Card className="mx-4 p-4">
        <h2 className="text-sm font-semibold">Своя коллекция</h2>
        <p className="mt-1 text-xs leading-relaxed text-muted">
          Дополнительные папки с музыкой, которые Navidrome тоже показывает. Полные пути, например{' '}
          <code className="text-fg">D:\Music\FLAC</code>.
        </p>
        {folders.length > 0 && (
          <ul className="mt-2 divide-y divide-line/60">
            {folders.map((path) => (
              <li key={path} className="flex items-center gap-2 py-1.5">
                <span className="min-w-0 flex-1 break-all text-xs">{path}</span>
                <button
                  type="button"
                  onClick={() => saveFolders(folders.filter((f) => f !== path))}
                  disabled={busy !== null}
                  className="shrink-0 text-xs text-danger disabled:opacity-50"
                >
                  Убрать
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="mt-2 flex gap-2">
          <input
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
            spellCheck={false}
            autoCapitalize="off"
            placeholder="D:\Music\FLAC"
            className="min-w-0 flex-1 rounded-lg border border-line bg-bg px-3 py-2 text-sm outline-none focus-visible:border-accent"
          />
          <Button small icon="plus" busy={busy === 'folders'} onClick={addFolder}>Добавить</Button>
        </div>
        {busy === 'folders' && <div className="mt-2 flex justify-end"><Spinner size={16} /></div>}
      </Card>
    </div>
  );
}
