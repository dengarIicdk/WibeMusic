import { useState } from 'react';
import { api } from '../api/client';
import type { CatalogGenresOut } from '../api/types';
import { Icon } from '../components/Icon';
import { MoodTiles } from '../components/MoodTiles';
import { VibeDrive } from '../components/VibeDrive';
import { VIBE_MODES, VibeModes, vibeSeed, type VibeMode } from '../components/VibeModes';
import { Cover, ErrorState, Notice, PageHeader, SectionTitle, SkeletonRows, Spinner, cx } from '../components/ui';
import { useAsync } from '../lib/hooks';
import { useNetMode } from '../lib/netmode';
import { toggle, useListen } from '../lib/listen';
import { Link, enc } from '../lib/router';
import { canWave, startWave, useWave } from '../lib/wave';
import { MixCard } from './Mix';
import { AlbumRow, ArtistRow } from './MediaLibrary';

/** «Мой Вайб» — главный экран: режимы, кнопка «Растрясти», настроения (тап = волна от найденного ориентира),
 * микс дня, радиостанции и недавние альбомы из библиотеки, жанры каталога. Всё, кроме настроений, — уже
 * существующие компоненты и запросы: экран наполняется без новых зависимостей и без лишней сети. */
export function VibePage() {
  const { starting } = useWave();
  const playing = useListen((s) => !!s.track && s.context.startsWith('wave:'));
  const track = useListen((s) => s.track);
  const [mode, setMode] = useState<VibeMode>(VIBE_MODES[0]);
  const [moodError, setMoodError] = useState<string | null>(null);
  const [net] = useNetMode();
  const [hintHidden, setHintHidden] = useState(false);
  const offline = net === 'offline';
  const home = useAsync((s) => api.ndHome(s), []);
  // жанры — это каталог Deezer: в офлайне их не просим вовсе
  const genres = useAsync((s) => (offline ? Promise.resolve({ genres: [], playlists: [] } as CatalogGenresOut) : api.catalogGenres(s)), [offline]);
  // библиотека пустая — «Мой Вайб» всё равно должен быть полным: чарт каталога даёт исполнителей
  const charts = useAsync((s) => (offline ? Promise.resolve(null) : api.tasteOnboarding(undefined, s)), [offline]);
  if (!canWave()) return null;

  const busy = starting === '';
  // Любая волна — это «Мой Вайб»: волна от настроения или артиста приходит со своим названием, но играет так же,
  // поэтому сцену и кнопку оживляет сам факт игры, а не совпадение заголовка.
  const on = playing;
  const d = home.data;

  return (
    <div className="pb-4">
      <PageHeader title="Мой Вайб" sub="Бесконечный поток под ваш вкус" />
      {offline && (
        <div className="mx-4 mb-2">
          <Notice kind="info">
            Оффлайн: играем только вашу библиотеку. <Link to="/more" className="underline">Включить онлайн</Link>
          </Notice>
        </div>
      )}
      {/* Первый запуск без истории: чарт даёт музыку, но свой вкус — точнее. Приглашение, не обязанность. */}
      {!offline && !hintHidden && charts.data?.needed && (
        <div className="mx-4 mt-3 rounded-xl border border-line bg-gradient-to-r from-accent/20 to-surface p-3">
          <div className="flex items-start gap-2">
            <Icon name="heart" size={16} className="mt-0.5 shrink-0 text-accent" />
            <div className="min-w-0 flex-1">
              <div className="text-sm font-semibold">Скажите, кого вы слушаете</div>
              <div className="mt-0.5 text-xs leading-relaxed text-muted">
                Пока вкус не сложился, волна идёт по чартам. Выберите 3–5 исполнителей — и первый поток будет ваш.
              </div>
              <Link to="/taste" className="mt-2 inline-flex min-h-8 items-center gap-1 rounded-full bg-fg px-3.5 text-xs font-semibold text-bg">
                Выбрать исполнителей
                <Icon name="chevron" size={14} />
              </Link>
            </div>
            <button
              type="button"
              aria-label="Скрыть приглашение"
              onClick={() => setHintHidden(true)}
              className="shrink-0 rounded-full p-1 text-dim hover:text-fg"
            >
              <Icon name="x" size={16} />
            </button>
          </div>
        </div>
      )}

      <VibeModes origin="catalog_card" selected={mode} onSelect={setMode} />

      {/* герой: одна картинка-настроение под затемнением, внутри — большая кнопка. Картинка 425 КБ, ленивая. */}
      <section className="vibe-hero relative mx-4 mt-4 overflow-hidden rounded-2xl border border-line" aria-label="Запуск вайба">
        <img src="/vibe/hero.jpg" alt="" className="vibe-hero-bg" loading="lazy" decoding="async" />
        <VibeDrive playing={on} />
        <div className="vibe-hero-scrim" aria-hidden="true" />
        <div className="relative flex flex-col items-center gap-2.5 px-4 py-6 text-center">
          <button
            type="button"
            onClick={() => (on ? toggle() : void startWave(vibeSeed(mode, track), 'catalog_card', { mode: mode.mode, lang: mode.lang }))}
            disabled={starting !== null}
            aria-label={on ? 'Пауза' : `Растрясти вайб: ${mode.title}`}
            className="flex h-20 w-20 items-center justify-center rounded-full bg-accent text-on-accent shadow-float transition hover:scale-105 active:scale-95 disabled:opacity-80"
          >
            {busy ? <Spinner size={28} /> : <Icon name={on ? 'pause' : 'refresh'} size={30} stroke={2.4} />}
          </button>
          <div className="font-semibold drop-shadow">{on ? 'Играет' : 'Растрясти вайб'}</div>
          <p className="max-w-sm text-[13px] text-white/75">
            {on ? 'Подстраивается под каждый пропуск и ♥' : `${mode.title}: ${mode.hint.toLowerCase()}`}
          </p>
        </div>
      </section>

      <SectionTitle>Под настроение</SectionTitle>
      {moodError && (
        <div className="mx-4 mb-2">
          <Notice kind="warn">{moodError}</Notice>
        </div>
      )}
      <MoodTiles onError={setMoodError} />

      <MixCard />

      {home.loading ? (
        <SkeletonRows n={2} />
      ) : home.error ? (
        <div className="mx-4 mt-4">
          <ErrorState text={home.error} onRetry={() => home.reload()} />
        </div>
      ) : d ? (
        <>
          {d.radio.length > 0 && (
            <section aria-label="Радиостанции">
              <SectionTitle right={<Link to="/artists" className="text-sm text-muted hover:text-fg">Все</Link>}>
                Радио по исполнителям
              </SectionTitle>
              <ArtistRow artists={d.radio.slice(0, 12)} rowKey="vibe:radio" radio />
            </section>
          )}
          <AlbumRow title="Недавно слушали" albums={d.recent.slice(0, 12)} rowKey="vibe:recent" />
          <AlbumRow title="Новое в библиотеке" albums={d.newest.slice(0, 12)} rowKey="vibe:newest" more="/lib/albums" />
        </>
      ) : null}

      {!offline && charts.data && charts.data.suggestions.length > 0 && !(d && (d.radio.length || d.recent.length)) && (
        <section aria-label="Чарт">
          <SectionTitle>Сейчас в чартах</SectionTitle>
          <div className="no-scrollbar flex gap-3 overflow-x-auto px-4 pb-1">
            {charts.data.suggestions.slice(0, 12).map((a) => (
              <Link key={a.ref} to={`/artist/${enc(a.ref)}`} className="w-24 shrink-0 text-center">
                <Cover src={a.picture_small_url || a.picture_url} size={96} round icon="user" alt="" />
                <div className="mt-1.5 line-clamp-2 text-[12.5px] leading-tight text-fg">{a.name}</div>
              </Link>
            ))}
          </div>
        </section>
      )}

      {genres.data && genres.data.genres.length > 0 && (
        <section aria-label="Жанры">
          <SectionTitle right={<Link to="/catalog/genres" className="text-sm text-muted hover:text-fg">Все жанры</Link>}>Жанры</SectionTitle>
          <div className="grid grid-cols-3 gap-2 px-4 md:grid-cols-6">
            {genres.data.genres.slice(0, 12).map((g, i) => (
              <Link
                key={g.id}
                to={`/catalog/genre/${enc(g.id)}`}
                title={g.name}
                className={cx(
                  'relative flex aspect-square items-end overflow-hidden rounded-xl border border-line p-2 text-[12.5px] font-semibold leading-tight transition hover:brightness-110',
                  !g.picture_small_url && 'mood-art',
                )}
                data-art={g.picture_small_url ? undefined : GENRE_ART[i % GENRE_ART.length]}
                style={{ ['--m-a' as string]: GENRE_HUES[i % GENRE_HUES.length][0], ['--m-b' as string]: GENRE_HUES[i % GENRE_HUES.length][1] }}
              >
                {g.picture_small_url && (
                  <img src={g.picture_small_url} alt="" loading="lazy" decoding="async" className="absolute inset-0 h-full w-full object-cover opacity-80" />
                )}
                <span className="relative z-10 line-clamp-2 drop-shadow">{g.name}</span>
                <span className="absolute inset-0 bg-gradient-to-t from-black/75 via-black/10 to-transparent" aria-hidden="true" />
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

const GENRE_ART = ['focus', 'night', 'rain', 'morning', 'sport', 'road'];
const GENRE_HUES: [string, string][] = [
  ['#2dd4bf', '#7c3aed'],
  ['#8b5cf6', '#db2777'],
  ['#22d3ee', '#0f766e'],
  ['#fbbf24', '#0d9488'],
  ['#f97316', '#8b5cf6'],
  ['#2dd4bf', '#1e3a8a'],
];
