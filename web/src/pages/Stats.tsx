import { useState } from 'react';
import { api } from '../api/client';
import { Cover, ErrorState, PageHeader, SkeletonRows, cx } from '../components/ui';
import { useAsync } from '../lib/hooks';
import { Icon } from '../components/Icon';

const PERIODS = [
  { days: 7, label: 'Неделя' },
  { days: 30, label: 'Месяц' },
  { days: 365, label: 'Год' },
];

const CONTEXT_TINT = ['#38d6c0', '#7c8cff', '#f2a33c', '#e0457b', '#4aa8f0', '#d96bd0'];

/** «Итоги»: свой месяц в цифрах — из своих же событий (`GET /api/stats/summary`). Без внешней аналитики:
 * всё, что здесь есть, приложение уже знает о прослушиваниях. */
export function StatsPage() {
  const [days, setDays] = useState(30);
  const stats = useAsync((s) => api.statsSummary(days, s), [days]);
  const d = stats.data;
  const maxArtist = Math.max(1, ...(d?.top_artists.map((a) => a.plays) ?? [1]));

  return (
    <div className="pb-6">
      <PageHeader title="Итоги" sub="Ваша музыка в цифрах — из ваших же прослушиваний" />

      <div className="mx-4 mb-3 flex gap-2" role="tablist" aria-label="Период">
        {PERIODS.map((p) => (
          <button
            key={p.days}
            type="button"
            role="tab"
            aria-selected={days === p.days}
            onClick={() => setDays(p.days)}
            className={cx(
              'flex-1 rounded-full border px-3 py-2 text-sm font-semibold transition',
              days === p.days ? 'border-transparent bg-accent text-on-accent' : 'border-line bg-surface text-muted hover:text-fg',
            )}
          >
            {p.label}
          </button>
        ))}
      </div>

      {stats.loading && !d ? (
        <SkeletonRows n={5} />
      ) : stats.error && !d ? (
        <div className="mx-4">
          <ErrorState text={stats.error} onRetry={() => stats.reload()} />
        </div>
      ) : d ? (
        <>
          <div className="mx-4 grid grid-cols-2 gap-2 md:grid-cols-4">
            {[
              { k: 'Треков запущено', v: d.started, icon: 'play' as const },
              { k: 'Дослушано', v: d.finished, icon: 'check' as const },
              { k: 'Минут музыки', v: d.minutes, icon: 'note' as const },
              { k: 'Дней с музыкой', v: d.active_days, icon: 'history' as const },
            ].map((c) => (
              <div key={c.k} className="rounded-xl bg-surface p-3">
                <div className="flex items-center gap-1.5 text-[11.5px] text-muted">
                  <Icon name={c.icon} size={14} stroke={2.2} />
                  {c.k}
                </div>
                <div className="mt-1 text-2xl font-bold tabular-nums">{c.v}</div>
              </div>
            ))}
          </div>

          {d.on_repeat && (
            <div className="mx-4 mt-3 overflow-hidden rounded-xl border border-line bg-gradient-to-br from-accent/20 to-surface p-4">
              <div className="text-[11.5px] uppercase tracking-wide text-muted">Зациклено на</div>
              <div className="mt-1 flex items-center gap-3">
                <Cover src={null} size={48} alt="" icon="note" />
                <div className="min-w-0">
                  <div className="truncate text-lg font-bold leading-tight">{d.on_repeat.title}</div>
                  <div className="truncate text-xs text-muted">{d.on_repeat.subtitle} · {d.on_repeat.plays} раз</div>
                </div>
              </div>
            </div>
          )}

          <section aria-label="Топ исполнителей" className="mx-4 mt-4">
            <h2 className="mb-2 text-sm font-semibold">Топ исполнителей</h2>
            <ul className="space-y-1.5">
              {d.top_artists.map((a, i) => (
                <li key={a.title} className="flex items-center gap-3">
                  <span className="w-4 shrink-0 text-right text-xs tabular-nums text-muted">{i + 1}</span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-baseline justify-between gap-2">
                      <span className="truncate text-sm font-medium">{a.title}</span>
                      <span className="shrink-0 text-xs tabular-nums text-muted">{a.plays}</span>
                    </span>
                    <span className="mt-1 block h-1.5 overflow-hidden rounded-full bg-raised">
                      <span
                        className="block h-full rounded-full"
                        style={{ width: `${Math.round((a.plays / maxArtist) * 100)}%`, background: CONTEXT_TINT[i % CONTEXT_TINT.length] }}
                      />
                    </span>
                  </span>
                </li>
              ))}
              {d.top_artists.length === 0 && <li className="text-sm text-muted">Пока пусто: послушайте что-нибудь.</li>}
            </ul>
          </section>

          <section aria-label="Топ треков" className="mx-4 mt-4">
            <h2 className="mb-2 text-sm font-semibold">Топ треков</h2>
            <ul className="divide-y divide-line/60">
              {d.top_tracks.map((t, i) => (
                <li key={`${t.title}-${i}`} className="flex items-center gap-3 py-1.5 text-sm">
                  <span className="w-4 shrink-0 text-right text-xs tabular-nums text-muted">{i + 1}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{t.title}</span>
                    <span className="block truncate text-xs text-muted">{t.subtitle}</span>
                  </span>
                  <span className="shrink-0 text-xs tabular-nums text-muted">{t.plays}×</span>
                </li>
              ))}
              {d.top_tracks.length === 0 && <li className="py-1.5 text-sm text-muted">Пока пусто.</li>}
            </ul>
          </section>

          {d.contexts.length > 0 && (
            <section aria-label="Откуда запускали" className="mx-4 mt-4">
              <h2 className="mb-2 text-sm font-semibold">Откуда запускали</h2>
              <div className="flex flex-wrap gap-2">
                {d.contexts.map((c, i) => (
                  <span key={c.title} className="rounded-full bg-surface px-3 py-1.5 text-xs">
                    <span className="mr-1.5 inline-block h-2 w-2 rounded-full align-middle" style={{ background: CONTEXT_TINT[i % CONTEXT_TINT.length] }} aria-hidden="true" />
                    {c.title} · {c.plays}
                  </span>
                ))}
              </div>
            </section>
          )}

          <p className="mx-4 mt-4 text-[11.5px] leading-relaxed text-muted">
            Пропущено {d.skipped} из {d.started} запусков ({Math.round(d.skip_rate * 100)}%) — по этим данным волна
            и учится: частые ранние пропуски убирают похожее, дослушанное до конца — добавляет.
          </p>
        </>
      ) : null}
    </div>
  );
}
