import { useState } from 'react';
import { api } from '../api/client';
import type { MixMode, WaveLang, WaveSeedIn } from '../api/types';
import { useAsync } from '../lib/hooks';
import { toggle, useListen } from '../lib/listen';
import { isOffline } from '../lib/netmode';
import { canWave, startWave, useWave, WAVE_TITLE } from '../lib/wave';
import { Icon } from './Icon';
import { Spinner, cx } from './ui';

export interface VibeMode {
  id: string;
  title: string;
  hint: string;
  mode: MixMode;
  lang?: WaveLang;
  seed: WaveSeedIn | null;
  /** знак режима: типографика вместо флагов — сразу видно, о каком алфавите речь */
  glyph: string;
  /** какой счётчик из `/api/wave/scripts` показывает, сколько песен библиотеки этому режиму подходит */
  count?: string;
  tint: string;
}

/** Режимы «Мой Вайб»: каждый режим — запуск волны Hub с другим `mode`, языком или сидом.
 * Подпись у каждого — не «красивое слово», а то, что режим правда делает: язык названий, доля знакомого. */
export const VIBE_MODES: VibeMode[] = [
  { id: 'normal', title: 'Баланс', hint: 'Знакомое и новое поровну', mode: 'normal', seed: null, glyph: '50/50', tint: '#38d6c0' },
  { id: 'favorites', title: 'Любимое', hint: 'Больше того, что вы уже ♥', mode: 'favorites', seed: null, glyph: '♥', tint: '#e0457b' },
  { id: 'discover', title: 'Новое', hint: 'Незнакомые имена и песни', mode: 'discover', seed: null, glyph: '✦', tint: '#7c8cff' },
  { id: 'ru', title: 'Кириллица', hint: 'Только русские названия', mode: 'normal', lang: 'ru', seed: null, glyph: 'Аа', count: 'ru', tint: '#f2a33c' },
  { id: 'latin', title: 'Латиница', hint: 'Только названия латиницей', mode: 'normal', lang: 'latin', seed: null, glyph: 'Aa', count: 'latin', tint: '#4aa8f0' },
  { id: 'ja', title: 'Японский', hint: 'Иероглифы и катакана', mode: 'normal', lang: 'ja', seed: null, glyph: 'あ', count: 'ja', tint: '#d96bd0' },
];

/** Режимы от текущего трека: «В стиле артиста» и «По этому треку». */
function seedModesOf(track: { ref: string; nd_song_id?: string | null; artist_ref?: string | null; artists?: { name: string; ref?: string }[] } | null): VibeMode[] {
  if (!track) return [];
  const out: VibeMode[] = [];
  const artist = track.artist_ref ?? track.artists?.find((a) => a.ref)?.ref;
  const artistName = track.artists?.[0]?.name;
  if (artist?.startsWith('dz:')) out.push({ id: 'artist', title: `В стиле ${artistName ?? 'артиста'}`, hint: 'Вайб по исполнителю, который играет сейчас', mode: 'normal', seed: { artist_ref: artist }, glyph: '≈', tint: '#8fb3ff' });
  if (track.nd_song_id) out.push({ id: 'track', title: 'По этому треку', hint: 'Вайб, начатый с текущей песни', mode: 'normal', seed: { nd_song_id: track.nd_song_id }, glyph: '→', tint: '#9be0c0' });
  return out;
}

/** Режим без своего сида берёт текущий трек: у нового пользователя истории ещё нет, и Hub без сида не строит волну. */
export function vibeSeed(mode: VibeMode, track: Parameters<typeof seedModesOf>[0]): WaveSeedIn | null {
  return mode.seed ?? seedModesOf(track)[0]?.seed ?? null;
}

/** Блок «Мой Вайб»: тап по плашке сразу включает этот вайб (подмена текущей волны), а не «выбирает на будущее».
 * Под каждой плашкой — честная подпись: язык названий и сколько таких песен есть в библиотеке. */
export function VibeModes({ origin, selected, onSelect }: { origin: 'home_card' | 'catalog_card'; selected?: VibeMode; onSelect?: (m: VibeMode) => void }) {
  const { title, starting } = useWave();
  const playing = useListen((s) => !!s.track && s.context.startsWith('wave:'));
  const track = useListen((s) => s.track);
  const scripts = useAsync((s) => api.waveScripts(s), []);
  const [inner, setInner] = useState<VibeMode>(VIBE_MODES[0]);
  if (!canWave()) return null;

  const current = selected ?? inner;
  const busy = starting === '';
  const on = playing && title === WAVE_TITLE;

  const run = (m: VibeMode) => {
    if (onSelect) onSelect(m);
    else setInner(m);
    // Тап по режиму = этот вайб сейчас. Раньше выбор лишь подсвечивался, а играла прежняя волна —
    // отсюда «кликаю латиницу, а включается русская песня».
    void startWave(vibeSeed(m, track), origin, { mode: m.mode, lang: m.lang });
  };

  const countOf = (m: VibeMode): string | null => {
    if (!m.count || !scripts.data) return null;
    const n = scripts.data.counts[m.count] ?? 0;
    return n > 0 ? `${n}` : isOffline() ? 'нет' : 'из сети';
  };

  return (
    <section className="mx-4 mt-3" aria-label="Мой Вайб">
      <div className="-mx-4 flex snap-x snap-mandatory gap-2 overflow-x-auto px-4 pb-1 pr-6" role="listbox" aria-label="Режимы вайба">
        {[...VIBE_MODES, ...seedModesOf(track)].map((item) => {
          const active = item.id === current.id;
          const count = countOf(item);
          const loadingThis = starting === '' && active;
          return (
            <button
              key={item.id}
              type="button"
              role="option"
              aria-selected={active}
              title={`${item.title}: ${item.hint}`}
              onClick={() => run(item)}
              disabled={!!starting}
              className={cx(
                'group relative flex min-w-[9.75rem] max-w-[17rem] snap-center items-center gap-2.5 rounded-2xl border px-3 py-2.5 text-left transition',
                active ? 'border-transparent text-on-accent shadow-lg' : 'border-line bg-surface text-fg hover:border-muted/60 hover:bg-raised',
                starting && !active && 'opacity-60',
              )}
              style={active ? { background: `linear-gradient(135deg, ${item.tint}, ${item.tint}bb)` } : undefined}
            >
              <span
                className={cx('flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-[12px] font-bold tracking-tight', active ? 'bg-black/25 text-white' : 'bg-raised text-muted group-hover:text-fg')}
                style={active ? undefined : { color: item.tint }}
                aria-hidden="true"
              >
                {loadingThis ? <Spinner size={15} /> : item.glyph}
              </span>
              <span className="min-w-0">
                <span className="flex items-center gap-1.5 whitespace-nowrap text-[13.5px] font-semibold leading-tight">
                  {item.title}
                  {count && (
                    <span className={cx('rounded-full px-1.5 py-px text-[10.5px] font-medium', active ? 'bg-black/20 text-white/90' : 'bg-raised text-muted')}>
                      {count}
                    </span>
                  )}
                </span>
                <span className={cx('mt-0.5 block truncate text-[11px] leading-tight', active ? 'text-on-accent/75' : 'text-muted')}>
                  {active && on ? 'играет' : item.hint}
                </span>
              </span>
              {active && on && (
                <span className="ml-auto flex items-end gap-px" aria-hidden="true">
                  {[0, 1, 2].map((i) => (
                    <span key={i} className="vibe-eq w-[2px] rounded-full bg-current" style={{ animationDelay: `${i * 0.18}s` }} />
                  ))}
                </span>
              )}
            </button>
          );
        })}
      </div>
      <div className="mt-3 flex items-center justify-between gap-3">
        <p className="min-w-0 text-[13px] text-muted">
          {busy ? 'Подбираем первые треки…' : on ? `Играет «${current.title}» — подстраивается под каждый пропуск и ♥` : `${current.title}: ${current.hint.toLowerCase()}`}
        </p>
        <button
          type="button"
          onClick={() => (on ? toggle() : run(current))}
          disabled={starting !== null}
          aria-label={on ? 'Пауза' : `Включить режим ${current.title}`}
          className="flex h-11 shrink-0 items-center gap-2 rounded-full bg-accent px-4 text-sm font-semibold text-on-accent shadow-lg transition hover:scale-105 active:scale-95 disabled:opacity-80"
        >
          {busy ? <Spinner size={20} /> : <Icon name={on ? 'pause' : 'refresh'} size={20} stroke={2.4} />}
          <span>{on ? 'Пауза' : 'Включить'}</span>
        </button>
      </div>
    </section>
  );
}
