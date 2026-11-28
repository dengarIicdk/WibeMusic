import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { NetStatusOut } from '../api/types';
import { Icon } from '../components/Icon';
import { SourcesCard } from '../components/SourcesCard';
import { ErrorState, Notice, PageHeader, SkeletonRows, Spinner, cx } from '../components/ui';
import { useAsync } from '../lib/hooks';
import { toast } from '../lib/ui';

/** «Сеть и ускорение»: честные задержки до источников и прокси, который применяется без переустановки.
 * Это ответ на «песни долго грузятся»: видно, кто именно медленный, и можно сразу пустить всё через свой
 * VPN/прокси — Hub берёт его для каталога, радио и файлов. */
export function NetPage() {
  const status = useAsync((s) => api.netStatus(s), []);
  const hub = useAsync((s) => api.sourceHealth(s), []);
  const [checking, setChecking] = useState(false);
  const [data, setData] = useState<NetStatusOut | null>(null);
  const [proxy, setProxy] = useState('');
  const [hosts, setHosts] = useState('*');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (status.data && !data) {
      setData(status.data);
      setProxy(status.data.proxy);
      setHosts(status.data.hosts.length ? status.data.hosts.join(',') : '*');
    }
  }, [status.data, data]);

  const check = async () => {
    setChecking(true);
    try {
      setData(await api.netStatus());
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось проверить сеть', 'error');
    } finally {
      setChecking(false);
      hub.reload(); // проверка обновляет и очередь источников на Hub — перечитываем её
    }
  };

  const apply = async () => {
    setSaving(true);
    try {
      const next = await api.netProxy(proxy.trim(), hosts.trim() || '*');
      setData(next);
      toast(next.proxy ? 'Прокси применён: источники пойдут через него' : 'Прокси выключен: прямое подключение', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось применить прокси', 'error');
    } finally {
      setSaving(false);
    }
  };

  if (status.loading && !data) return <SkeletonRows n={4} />;
  if (status.error && !data) return <ErrorState text={status.error} onRetry={() => status.reload()} />;

  const delayed = Object.entries(hub.data?.sources ?? {}).filter(([, v]) => v === 'down').map(([k]) => k);
  const probes = data?.probes ?? [];
  const tone = (ok: boolean, ms: number) => (!ok ? 'text-danger' : ms > 1200 ? 'text-warn' : 'text-accent');

  return (
    <div className="pb-6">
      <PageHeader title="Сеть и ускорение" sub="Кто отвечает быстро, а кто тормозит — и как это исправить" />

      <div className="mx-4 mb-3 rounded-xl bg-surface p-4">
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="text-sm font-semibold">{data?.verdict ?? 'Проверяем…'}</div>
            <div className="mt-0.5 text-xs text-muted">
              {data?.proxy ? `Через прокси: ${data.proxy}` : 'Прямое подключение'}
            </div>
          </div>
          <button
            type="button"
            onClick={check}
            disabled={checking}
            className="flex h-10 shrink-0 items-center gap-2 rounded-full bg-accent px-4 text-sm font-semibold text-on-accent disabled:opacity-70"
          >
            {checking ? <Spinner size={16} /> : <Icon name="refresh" size={16} stroke={2.4} />}
            Проверить
          </button>
        </div>
        <ul className="mt-3 divide-y divide-line/60">
          {probes.map((p) => (
            <li key={p.id} className="flex items-center justify-between gap-3 py-2 text-sm">
              <span className="flex min-w-0 items-center gap-2">
                <span className={cx('h-2 w-2 shrink-0 rounded-full', p.ok ? (p.ms > 1200 ? 'bg-warn' : 'bg-accent') : 'bg-danger')} aria-hidden="true" />
                <span className="truncate">{p.title}</span>
              </span>
              <span className={cx('shrink-0 text-xs font-semibold tabular-nums', tone(p.ok, p.ms))}>
                {p.ok ? `${p.ms} мс` : p.error || 'не отвечает'}
              </span>
            </li>
          ))}
        </ul>
        {delayed.length > 0 && (
          <p className="mt-2 text-[11.5px] leading-relaxed text-muted">
            Hub уже поставил в конец очереди: <span className="text-warn">{delayed.join(', ')}</span> — на эти
            запросы приложение больше не тратит секунды ожидания. Причина обычно в недоступности из вашей сети.
          </p>
        )}
      </div>

      <div className="mx-4 mb-3 rounded-xl bg-surface p-4">
        <h2 className="text-sm font-semibold">Прокси для источников</h2>
        <p className="mt-1 text-xs leading-relaxed text-muted">
          Если источники отвечают секундами или не отвечают (в РФ это обычное дело), вставьте адрес своего
          прокси или VPN-шлюза — Hub пустит через него каталог, радио и загрузку песен. Формат:{' '}
          <code className="text-fg">socks5://127.0.0.1:1080</code> или <code className="text-fg">http://127.0.0.1:8080</code>.
          Пустое поле — прямое подключение.
        </p>
        <label className="mt-3 block text-xs font-medium text-muted" htmlFor="proxy-url">Адрес прокси</label>
        <input
          id="proxy-url"
          value={proxy}
          onChange={(e) => setProxy(e.target.value)}
          placeholder="socks5://127.0.0.1:1080"
          spellCheck={false}
          autoCapitalize="off"
          className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm outline-none focus-visible:border-accent"
        />
        <label className="mt-3 block text-xs font-medium text-muted" htmlFor="proxy-hosts">Через прокси идут</label>
        <input
          id="proxy-hosts"
          value={hosts}
          onChange={(e) => setHosts(e.target.value)}
          placeholder="* — все источники"
          spellCheck={false}
          autoCapitalize="off"
          className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm outline-none focus-visible:border-accent"
        />
        <div className="mt-2 flex items-center justify-between gap-3">
          <span className="text-[11px] text-muted">* — все, или перечислите домены: youtube.com,googlevideo.com</span>
          <button
            type="button"
            onClick={apply}
            disabled={saving}
            className="h-10 shrink-0 rounded-full bg-raised px-4 text-sm font-semibold text-fg ring-1 ring-line transition hover:bg-hover disabled:opacity-70"
          >
            {saving ? 'Применяем…' : 'Применить'}
          </button>
        </div>
      </div>

      <SourcesCard />

      <div className="mx-4">
        <Notice kind="info">
          Уже работает: Hub заранее готовит файлы следующих треков волны, поэтому первая секунда следующей песни
          почти всегда бесплатна. Медленный старт остаётся только у источника, который отвечает долго, — задержки
          выше показывают, кто это.
        </Notice>
      </div>
    </div>
  );
}
