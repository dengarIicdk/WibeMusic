import { useState } from 'react';
import { api } from '../api/client';
import { Button, Card, ErrorState, PageHeader, SkeletonRows, Spinner, cx } from '../components/ui';
import { useAsync } from '../lib/hooks';
import { fmtWhen } from '../lib/format';
import { useSession } from '../lib/session';
import { toast } from '../lib/ui';

const LOGS = ['hub', 'navidrome', 'shell'] as const;

/** «Ещё» → «О приложении»: версия, сборка, где что лежит, логи и диагностика без секретов. */
export function AboutPage() {
  const { me } = useSession();
  const admin = me.is_admin;
  const about = useAsync((s) => api.about(s), []);
  const [copying, setCopying] = useState(false);
  const [logName, setLogName] = useState<(typeof LOGS)[number] | null>(null);

  const copyDiagnostics = async () => {
    setCopying(true);
    try {
      const text = await api.diagnostics();
      await navigator.clipboard.writeText(text);
      toast('Диагностика скопирована', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось скопировать диагностику', 'error');
    } finally {
      setCopying(false);
    }
  };

  if (about.loading && !about.data) return <SkeletonRows n={5} />;
  if (about.error && !about.data) return <ErrorState text={about.error} onRetry={() => about.reload()} />;
  const a = about.data!;

  return (
    <div className="pb-8">
      <PageHeader title="О приложении" sub="Версия, сборка и диагностика для поддержки" />

      <Card className="mx-4 mb-3 p-4">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-sm text-muted">Версия</span>
          <span className="text-sm font-semibold tabular-nums">{a.version}</span>
        </div>
        <div className="mt-2 flex items-baseline justify-between gap-3">
          <span className="text-sm text-muted">Сборка интерфейса</span>
          <span className="truncate text-xs tabular-nums text-fg">{a.build ?? 'неизвестно'}</span>
        </div>
        <div className="mt-2 flex items-baseline justify-between gap-3">
          <span className="text-sm text-muted">Собрано</span>
          <span className="text-xs">{a.built_at ? fmtWhen(a.built_at) : 'неизвестно'}</span>
        </div>
        {a.public_url && (
          <div className="mt-2 flex items-baseline justify-between gap-3">
            <span className="text-sm text-muted">Внешний адрес</span>
            <span className="truncate text-xs">{a.public_url}</span>
          </div>
        )}
      </Card>

      {Object.keys(a.paths).length > 0 && (
      <Card className="mx-4 mb-3 p-4">
        <h2 className="text-sm font-semibold">Где что лежит</h2>
        <dl className="mt-2 space-y-1.5 text-xs">
          {Object.entries(a.paths).map(([key, value]) => (
            <div key={key} className="flex gap-2">
              <dt className="w-24 shrink-0 text-muted">{key === 'music_root' ? 'Музыка' : key === 'data_dir' ? 'Данные' : 'Логи'}</dt>
              <dd className="min-w-0 flex-1 break-all text-fg">{value}</dd>
            </div>
          ))}
        </dl>
      </Card>
      )}

      {admin && (
      <div className="mx-4 mb-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Button icon="download" onClick={() => { window.location.href = '/api/system/diagnostics'; }}>
          Скачать диагностику
        </Button>
        <Button variant="secondary" icon="paste" busy={copying} onClick={copyDiagnostics}>
          Скопировать
        </Button>
      </div>
      )}

      {admin && (
      <Card className="mx-4 mb-3 overflow-hidden">
        <div className="flex items-center justify-between gap-2 px-4 pt-3">
          <h2 className="text-sm font-semibold">Логи</h2>
          <div className="flex gap-1">
            {LOGS.map((name) => (
              <button
                key={name}
                type="button"
                onClick={() => setLogName(logName === name ? null : name)}
                className={cx(
                  'rounded-full px-2.5 py-1 text-xs font-medium transition',
                  logName === name ? 'bg-accent text-on-accent' : 'bg-raised text-muted hover:text-fg',
                )}
              >
                {name}
              </button>
            ))}
          </div>
        </div>
        {logName ? <LogView name={logName} /> : (
          <p className="px-4 pb-3 pt-2 text-xs text-muted">
            Выберите журнал: в диагностику и на экран попадают последние 200 строк, пароли и токены вырезаны.
          </p>
        )}
      </Card>
      )}

      <Card className="mx-4 p-4">
        <h2 className="text-sm font-semibold">Обновление</h2>
        <p className="mt-1 text-xs leading-relaxed text-muted">
          Новая версия ставится поверх: запустите свежий <code className="text-fg">WibeMusic-Setup.exe</code> — музыка,
          базы и настройки остаются на месте. Отдельного автообновления нет.
        </p>
      </Card>
    </div>
  );
}

function LogView({ name }: { name: string }) {
  const log = useAsync((s) => api.log(name, s), [name]);
  if (log.loading && !log.data) return <div className="flex justify-center py-6"><Spinner /></div>;
  if (log.error) return <p className="px-4 pb-4 pt-2 text-xs text-danger">{log.error}</p>;
  const lines = log.data?.lines ?? [];
  return (
    <div className="px-4 pb-4 pt-2">
      <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-bg p-2 text-[11px] leading-relaxed text-muted">
        {lines.length ? lines.join('\n') : 'Журнал пуст'}
      </pre>
    </div>
  );
}
