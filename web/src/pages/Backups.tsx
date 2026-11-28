import { useRef, useState } from 'react';
import { api } from '../api/client';
import { Button, Card, ErrorState, PageHeader, SkeletonRows, Spinner } from '../components/ui';
import { fmtSize, fmtWhen } from '../lib/format';
import { useAsync } from '../lib/hooks';
import { attempt, confirmDialog, toast } from '../lib/ui';

/** «Ещё» → «Резервные копии»: копии делаются сами раз в сутки, здесь их видно и можно вернуть. */
export function BackupsPage() {
  const backups = useAsync((s) => api.backups(s), []);
  const [busy, setBusy] = useState<string | null>(null);
  const [restarting, setRestarting] = useState(false);

  const create = async () => {
    setBusy('create');
    const result = await attempt(() => api.createBackup(), 'Копия создана');
    if (result) backups.reload(true);
    setBusy(null);
  };

  const restore = async (name: string) => {
    const ok = await confirmDialog({
      title: 'Восстановить базу из копии?',
      body: 'Текущие данные будут заменены содержимым копии. Перед заменой приложение сохранит текущую базу рядом с копиями. После восстановления нужно будет войти снова.',
      okLabel: 'Восстановить',
      danger: true,
    });
    if (!ok) return;
    setBusy(name);
    try {
      await api.restoreBackup(name);
      setRestarting(true);
      toast('База восстановлена. Приложение перезапускается…', 'success');
      // the Hub exits and the launcher starts it again: wait for /healthz, then reload the interface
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
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось восстановить копию', 'error');
      setBusy(null);
    }
  };

  if (backups.loading && !backups.data) return <SkeletonRows n={4} />;
  if (backups.error && !backups.data) return <ErrorState text={backups.error} onRetry={() => backups.reload()} />;
  const items = backups.data?.items ?? [];

  return (
    <div className="pb-8">
      <PageHeader title="Резервные копии" sub="Копия базы раз в сутки в 04:00, хранятся последние 7" />

      <div className="mx-4 mb-3">
        <Button icon="plus" block busy={busy === 'create'} disabled={restarting} onClick={create}>
          Сделать копию сейчас
        </Button>
      </div>

      {restarting && (
        <Card className="mx-4 mb-3 flex items-center gap-3 p-4">
          <Spinner size={18} />
          <span className="text-sm">База восстановлена. Приложение перезапускается — войдите снова.</span>
        </Card>
      )}

      <Card className="mx-4 overflow-hidden">
        {items.length === 0 ? (
          <p className="px-4 py-6 text-center text-sm text-muted">
            Копий пока нет. Они появятся после первого суточного обслуживания — или нажмите «Сделать копию сейчас».
          </p>
        ) : (
          <ul>
            {items.map((item) => (
              <li key={item.name} className="flex items-center gap-3 border-b border-line/60 px-4 py-3 last:border-0">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium">{fmtWhen(item.created_at)}</div>
                  <div className="truncate text-xs text-muted">
                    {item.kind === 'hub' ? 'База Hub' : 'База Navidrome'} · {fmtSize(item.size_bytes)} · {item.name}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => restore(item.name)}
                  disabled={restarting || busy !== null}
                  className="shrink-0 rounded-full border border-danger/30 bg-danger/10 px-3 py-1.5 text-xs font-semibold text-danger transition hover:bg-danger/20 disabled:opacity-50"
                >
                  {busy === item.name ? 'Восстанавливаем…' : 'Восстановить'}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <SaveCard onRestarted={() => setRestarting(true)} disabled={restarting || busy !== null} />

      <p className="mx-4 mt-3 text-[11.5px] leading-relaxed text-muted">
        Копии лежат в папке музыки: <code className="break-all text-fg">{backups.data?.dir ?? '…'}</code>. Перед
        восстановлением текущая база сохраняется рядом с пометкой <code className="text-fg">before-restore</code>,
        поэтому отменить восстановление можно вручную.
      </p>
    </div>
  );
}

/** Перенос данных между устройствами: один .zip — база, настройки и (по желанию) вся музыка. */
function SaveCard({ onRestarted, disabled }: { onRestarted: () => void; disabled: boolean }) {
  const [withAudio, setWithAudio] = useState(false);
  const [mode, setMode] = useState<'replace' | 'merge'>('replace');
  const [busy, setBusy] = useState<'export' | 'import' | null>(null);
  const [picked, setPicked] = useState<File | null>(null);
  const file = useRef<HTMLInputElement | null>(null);

  const exportNow = () => {
    setBusy('export');
    // ссылка, а не fetch: браузер сам пишет поток в файл, гигабайты не проходят через память вкладки
    const a = document.createElement('a');
    a.href = api.exportSaveUrl(withAudio);
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => setBusy(null), 1500);
    toast(withAudio ? 'Собираем архив с музыкой — это может занять минуты' : 'Собираем архив сохранения', 'info');
  };

  const importNow = async () => {
    if (!picked) {
      file.current?.click();
      return;
    }
    const ok = await confirmDialog({
      title: mode === 'replace' ? 'Заменить данные сохранением?' : 'Добавить данные из сохранения?',
      body: mode === 'replace'
        ? 'Текущая база, настройки и (если есть в архиве) музыка будут заменены содержимым архива. Перед заменой копия текущей базы сохранится рядом с резервными копиями.'
        : 'Избранное, дизлайки и история из архива добавятся к текущим. Текущие данные останутся на месте.',
      okLabel: mode === 'replace' ? 'Заменить' : 'Добавить',
      danger: mode === 'replace',
    });
    if (!ok) return;
    setBusy('import');
    try {
      const res = await api.importSave(picked, mode);
      toast(res.message, 'success');
      onRestarted();
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось импортировать сохранение', 'error');
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card className="mx-4 mb-3 p-4">
      <h2 className="text-sm font-semibold">Сохранение в файл</h2>
      <p className="mt-1 text-xs leading-relaxed text-muted">
        Один <code className="text-fg">.zip</code> переносит данные на другое устройство (ПК ↔ телефон): база,
        настройки источников и прокси, лайки, плейлисты, дизлайки, история. Галочка ниже добавляет в архив всю
        музыку из библиотеки — файл станет большим, зато на новом устройстве нечего докачивать.
      </p>

      <label className="mt-3 flex items-center gap-2 text-xs text-muted">
        <input type="checkbox" checked={withAudio} disabled={busy !== null || disabled}
               onChange={(e) => setWithAudio(e.target.checked)} className="h-4 w-4 accent-accent" />
        Полный сейв с музыкой (файлы из <code className="text-fg">library/</code> и обложки)
      </label>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button icon="download" busy={busy === 'export'} disabled={busy !== null || disabled} onClick={exportNow}>
          Экспорт сохранения (.zip)
        </Button>
        <span className="text-[11px] text-muted">{withAudio ? 'лёгкий + музыка' : 'лёгкий, пара мегабайт'}</span>
      </div>

      <div className="mt-4 border-t border-line/60 pt-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={mode}
            disabled={busy !== null || disabled}
            onChange={(e) => setMode(e.target.value as 'replace' | 'merge')}
            className="h-10 rounded-lg border border-line bg-bg px-2 text-xs text-fg outline-none focus-visible:border-accent"
            aria-label="Режим импорта"
          >
            <option value="replace">Заменить данные</option>
            <option value="merge">Добавить к текущим</option>
          </select>
          <button
            type="button"
            onClick={() => file.current?.click()}
            disabled={busy !== null || disabled}
            className="h-10 rounded-lg border border-line bg-bg px-3 text-xs text-fg disabled:opacity-60"
          >
            Выбрать .zip
          </button>
          <Button icon="upload" busy={busy === 'import'} disabled={busy !== null || disabled} onClick={importNow}>
            Импорт сохранения (.zip)
          </Button>
        </div>
        <input
          ref={file}
          type="file"
          accept=".zip,application/zip"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0] ?? null;
            setPicked(f);
            if (f) toast(`Выбран ${f.name} · ${fmtSize(f.size)}`, 'info');
          }}
        />
        <p className="mt-2 truncate text-[11px] text-muted">
          {picked ? `Файл: ${picked.name}` : 'Архив выбирается с устройства; большой файл загружается потоково.'}
        </p>
      </div>
    </Card>
  );
}
