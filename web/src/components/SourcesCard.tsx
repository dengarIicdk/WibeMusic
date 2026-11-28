import { useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import type { SourceOut, SourcesOut } from '../api/types';
import { cx } from './ui';
import { useAsync } from '../lib/hooks';
import { toast } from '../lib/ui';

/** Источники звука и каталоги метаданных: включить/выключить, порядок, свой прокси и сброс «не отвечает».
 * Всё применяется без перезапуска Hub; если config.yaml только для чтения (Docker), выбор живёт до рестарта. */
export function SourcesCard() {
  const sources = useAsync((s) => api.netSources(s), []);
  const [data, setData] = useState<SourcesOut | null>(null);
  const [order, setOrder] = useState<string[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [open, setOpen] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (sources.data && !data) {
      setData(sources.data);
      setOrder(sources.data.order);
      setDrafts(Object.fromEntries(sources.data.items.map((i) => [i.name, i.proxy])));
    }
  }, [sources.data, data]);

  const audio = useMemo(
    () => order.filter((n) => data?.items.some((i) => i.name === n && i.kind === 'audio')),
    [order, data],
  );
  const catalogs = useMemo(() => (data?.items ?? []).filter((i) => i.kind === 'catalog'), [data]);
  const byName = useMemo(() => new Map((data?.items ?? []).map((i) => [i.name, i])), [data]);

  const apply = async (items: { name: string; enabled?: boolean; proxy?: string }[], nextOrder?: string[]) => {
    setSaving(true);
    try {
      const next = await api.netSaveSources(items, nextOrder);
      setData(next);
      setOrder(next.order);
      setDrafts(Object.fromEntries(next.items.map((i) => [i.name, i.proxy])));
      if (!next.persisted) toast('Применено до перезапуска: config.yaml только для чтения', 'info');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось сохранить источники', 'error');
    } finally {
      setSaving(false);
    }
  };

  const toggle = (item: SourceOut) => apply([{ name: item.name, enabled: !item.enabled }]);

  const move = (name: string, delta: number) => {
    const list = [...audio];
    const at = list.indexOf(name);
    const to = at + delta;
    if (at < 0 || to < 0 || to >= list.length) return;
    [list[at], list[to]] = [list[to], list[at]];
    setOrder(list);
    void apply([], list);
  };

  const reset = async () => {
    setBusy(true);
    try {
      const next = await api.netResetSources();
      setData(next);
      toast('Статус источников сброшен', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Не удалось сбросить', 'error');
    } finally {
      setBusy(false);
    }
  };

  if (!data) return null;

  const switchClass = (on: boolean) => cx('relative h-6 w-11 shrink-0 rounded-full transition', on ? 'bg-accent' : 'bg-line');
  const knobClass = (on: boolean) => cx('absolute top-0.5 h-5 w-5 rounded-full bg-bg transition', on ? 'left-[22px]' : 'left-0.5');

  return (
    <div className="mx-4 mb-3 rounded-xl bg-surface p-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold">Источники</h2>
          <p className="mt-0.5 text-[11.5px] text-muted">Порядок = приоритет. Выключенный источник не спрашивается вообще.</p>
        </div>
        <button
          type="button"
          onClick={reset}
          disabled={busy || saving}
          className="h-9 shrink-0 rounded-full bg-raised px-3 text-xs font-semibold text-fg ring-1 ring-line transition hover:bg-hover disabled:opacity-60"
        >
          {busy ? 'Сбрасываем…' : 'Сбросить статус'}
        </button>
      </div>

      <ul className="mt-3 divide-y divide-line/60">
        {audio.map((name, index) => {
          const item = byName.get(name);
          if (!item) return null;
          const expanded = open === name;
          return (
            <li key={name} className="py-2">
              <div className="flex items-center gap-2">
                <span className="w-4 shrink-0 text-[11px] tabular-nums text-muted">{index + 1}</span>
                <button
                  type="button"
                  onClick={() => setOpen(expanded ? null : name)}
                  className="min-w-0 flex-1 text-left"
                  aria-expanded={expanded}
                >
                  <span className="flex items-center gap-1.5">
                    <span
                      className={cx('h-2 w-2 shrink-0 rounded-full', item.down ? 'bg-danger' : item.enabled ? 'bg-accent' : 'bg-line')}
                      aria-hidden="true"
                    />
                    <span className={cx('truncate text-sm', item.enabled ? 'text-fg' : 'text-muted line-through')}>{item.title}</span>
                  </span>
                  <span className="mt-0.5 block truncate text-[11px] text-muted">
                    {!item.enabled
                      ? 'выключен'
                      : item.down
                        ? `не отвечает: в конце очереди ещё ${Math.round(item.down_for_s / 60)} мин`
                        : `бюджет ${item.timeout_s} с${item.proxy ? ` · через ${item.proxy}` : ''}${item.note ? ` · ${item.note}` : ''}`}
                  </span>
                </button>
                <span className="flex shrink-0 items-center gap-1">
                  <button
                    type="button"
                    onClick={() => move(name, -1)}
                    disabled={index === 0 || saving}
                    className="h-7 w-6 rounded text-muted transition hover:text-fg disabled:opacity-30"
                    aria-label="Выше"
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    onClick={() => move(name, 1)}
                    disabled={index === audio.length - 1 || saving}
                    className="h-7 w-6 rounded text-muted transition hover:text-fg disabled:opacity-30"
                    aria-label="Ниже"
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    onClick={() => toggle(item)}
                    disabled={saving}
                    role="switch"
                    aria-checked={item.enabled}
                    className={switchClass(item.enabled)}
                    aria-label={item.enabled ? 'Выключить источник' : 'Включить источник'}
                  >
                    <span className={knobClass(item.enabled)} />
                  </button>
                </span>
              </div>
              {expanded && (
                <div className="mt-2 pl-6">
                  <label className="block text-[11px] text-muted" htmlFor={`proxy-${name}`}>
                    Прокси только для этого источника
                  </label>
                  <div className="mt-1 flex gap-2">
                    <input
                      id={`proxy-${name}`}
                      value={drafts[name] ?? ''}
                      onChange={(e) => setDrafts({ ...drafts, [name]: e.target.value })}
                      placeholder="socks5://127.0.0.1:1080"
                      spellCheck={false}
                      autoCapitalize="off"
                      className="min-w-0 flex-1 rounded-lg border border-line bg-bg px-2 py-1.5 text-xs outline-none focus-visible:border-accent"
                    />
                    <button
                      type="button"
                      onClick={() => apply([{ name, proxy: drafts[name] ?? '' }])}
                      disabled={saving}
                      className="h-8 shrink-0 rounded-full bg-raised px-3 text-xs font-semibold text-fg ring-1 ring-line disabled:opacity-60"
                    >
                      Сохранить
                    </button>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-muted">
                    Пусто — общий прокси из блока выше. Так YouTube можно пустить через VPN, а MP3-сайты оставить
                    напрямую.
                  </p>
                </div>
              )}
            </li>
          );
        })}
      </ul>

      {catalogs.length > 0 && (
        <>
          <h3 className="mt-4 text-xs font-semibold text-muted">Каталоги метаданных</h3>
          <ul className="mt-1 divide-y divide-line/60">
            {catalogs.map((item) => (
              <li key={item.name} className="flex items-center gap-2 py-2">
                <span className={cx('h-2 w-2 shrink-0 rounded-full', item.enabled ? 'bg-accent' : 'bg-line')} aria-hidden="true" />
                <span className="min-w-0 flex-1">
                  <span className={cx('block truncate text-sm', item.enabled ? 'text-fg' : 'text-muted')}>{item.title}</span>
                  <span className="block truncate text-[11px] text-muted">{item.note || (item.enabled ? 'включён' : 'выключен')}</span>
                </span>
                {item.name === 'musicbrainz' ? (
                  <button
                    type="button"
                    onClick={() => toggle(item)}
                    disabled={saving}
                    role="switch"
                    aria-checked={item.enabled}
                    className={switchClass(item.enabled)}
                    aria-label={item.enabled ? 'Выключить каталог' : 'Включить каталог'}
                  >
                    <span className={knobClass(item.enabled)} />
                  </button>
                ) : (
                  <span className="shrink-0 text-[11px] text-muted">всегда</span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
