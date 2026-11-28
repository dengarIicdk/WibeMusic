import { useState } from 'react';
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

      <p className="mx-4 mt-3 text-[11.5px] leading-relaxed text-muted">
        Копии лежат в папке музыки: <code className="break-all text-fg">{backups.data?.dir ?? '…'}</code>. Перед
        восстановлением текущая база сохраняется рядом с пометкой <code className="text-fg">before-restore</code>,
        поэтому отменить восстановление можно вручную.
      </p>
    </div>
  );
}
