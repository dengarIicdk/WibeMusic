import { useState } from 'react';
import { api, errorMessage } from '../api/client';
import { Icon, type IconName } from '../components/Icon';
import { Spinner } from '../components/ui';
import { isOffline } from '../lib/netmode';
import { canWave, startWave } from '../lib/wave';

/** Настроения «Мой Вайб»: тап ищет ориентир (Deezer) и запускает волну от найденного исполнителя — тот же
 * механизм, что и «В стиле артиста», поэтому отдельных эндпоинтов не нужно. Арт — CSS: слоистые градиенты,
 * ноль картинок, ноль зависимостей и ноль сетевых запросов, пока никто не нажал. */
interface Mood {
  id: string;
  title: string;
  hint: string;
  query: string;
  icon: IconName;
  /** два цвета арта: сам градиент/узор описан в index.css (`[data-art]`) */
  a: string;
  b: string;
}

export const MOODS: Mood[] = [
  { id: 'rain', title: 'Под дождём', hint: 'лоу-фай, мокрая неоновая ночь', query: 'lofi rain', icon: 'note', a: '#2dd4bf', b: '#1e3a8a' },
  { id: 'night', title: 'Ночной драйв', hint: 'синтвейв и свет фар', query: 'synthwave night drive', icon: 'wave', a: '#8b5cf6', b: '#db2777' },
  { id: 'focus', title: 'Фокус', hint: 'эмбиент без слов', query: 'ambient focus instrumental', icon: 'sparkle', a: '#22d3ee', b: '#0f766e' },
  { id: 'morning', title: 'Утро', hint: 'тёплое и лёгкое', query: 'acoustic morning', icon: 'sun', a: '#fbbf24', b: '#0d9488' },
  { id: 'sport', title: 'Тренировка', hint: 'ритм и адреналин', query: 'workout energy', icon: 'star', a: '#f97316', b: '#8b5cf6' },
  { id: 'road', title: 'Дорога', hint: 'рок для трассы', query: 'road trip rock', icon: 'disc', a: '#2dd4bf', b: '#7c3aed' },
];

export function MoodTiles({ onError }: { onError?: (text: string) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  if (!canWave()) return null;

  const start = async (m: Mood) => {
    if (busy) return;
    setBusy(m.id);
    try {
      if (isOffline()) {
        // офлайн: наружу не ходим — волна собирается из своей библиотеки
        const ok = await startWave(null, 'home_card', { mode: 'normal' });
        if (!ok) onError?.('В библиотеке пока мало песен для волны. Включите онлайн-режим в «Ещё».');
        return;
      }
      // Настроение — это всего лишь ориентир: если каталог не нашёл исполнителя под него, волна всё равно
      // должна играть, поэтому последним шагом стартуем свою (она теперь умеет начинаться и с пустого места).
      let artist: string | undefined;
      try {
        const res = await api.search(m.query);
        artist = res.artists.find((a) => a.ref)?.ref;
      } catch {
        artist = undefined; // сеть подвела — не повод молчать
      }
      const ok = (artist ? await startWave({ artist_ref: artist }, 'catalog_card', { mode: 'normal' }) : false)
        || (await startWave(null, 'home_card', { mode: 'normal' }));
      if (!ok) onError?.(`Под настроение «${m.title}» сейчас ничего не завелось. Попробуйте ещё раз.`);
    } catch (e) {
      onError?.(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="grid grid-cols-2 gap-2 px-4 md:grid-cols-3">
      {MOODS.map((m) => (
        <button
          key={m.id}
          type="button"
          onClick={() => void start(m)}
          disabled={!!busy}
          aria-label={`Настроение «${m.title}»: ${m.hint}`}
          className="mood-tile group relative overflow-hidden rounded-xl border border-line text-left transition hover:brightness-110 focus-visible:brightness-110 disabled:opacity-90"
        >
          <span
            className="mood-art absolute inset-0"
            data-art={m.id}
            aria-hidden="true"
            style={{ ['--m-a' as string]: m.a, ['--m-b' as string]: m.b }}
          />
          <span className="relative flex min-h-[86px] flex-col justify-between p-3">
            <Icon name={m.icon} size={18} className="text-fg/80 drop-shadow" />
            <span>
              <span className="block text-[15px] font-semibold leading-tight drop-shadow">{m.title}</span>
              <span className="mt-0.5 block truncate text-[11.5px] leading-tight text-fg/70">{m.hint}</span>
            </span>
          </span>
          {busy === m.id && (
            <span className="absolute inset-0 grid place-items-center bg-bg/55" aria-hidden="true">
              <Spinner size={20} />
            </span>
          )}
        </button>
      ))}
    </div>
  );
}
