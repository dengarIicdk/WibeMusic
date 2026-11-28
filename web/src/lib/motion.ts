/**
 * Анимации в приложении: «Авто» (как в системе) или «Вкл» (всегда, даже если в Windows отключены эффекты).
 *
 * Windows с выключенными анимациями (`MinAnimate=0`) даёт `prefers-reduced-motion: reduce`, и тогда сцена
 * «Моего Вайба», винил и прочие живые детали замирают. Это правильно по умолчанию, но музыку приятно
 * смотреть живой — поэтому переключатель в «Ещё» может включить движение поверх системной настройки.
 * Он ставит `html[data-motion='on']`, и медиазапросы `prefers-reduced-motion` (см. index.css) его уважают.
 */

import { useEffect, useState } from 'react';

export type MotionPref = 'auto' | 'on';

const KEY = 'hm-motion';

function read(): MotionPref {
  try {
    return localStorage.getItem(KEY) === 'on' ? 'on' : 'auto';
  } catch {
    return 'auto';
  }
}

let current: MotionPref = read();
const listeners = new Set<() => void>();

export function motionPref(): MotionPref {
  return current;
}

/** Включены ли анимации сейчас: либо система их не запрещает, либо пользователь включил их вручную. */
export function motionAllowed(): boolean {
  if (current === 'on') return true;
  return typeof matchMedia === 'function' ? !matchMedia('(prefers-reduced-motion: reduce)').matches : true;
}

export function setMotionPref(pref: MotionPref): void {
  if (pref === current) return;
  current = pref;
  try {
    localStorage.setItem(KEY, pref);
  } catch {
    /* приватный режим */
  }
  apply();
  for (const l of listeners) l();
}

function apply(): void {
  if (typeof document === 'undefined') return;
  document.documentElement.dataset.motion = current;
}

/** Ставит `data-motion` на <html>: вызывается один раз в App. */
export function useMotionRoot(): void {
  useEffect(() => {
    apply();
    const l = () => apply();
    listeners.add(l);
    return () => { listeners.delete(l); };
  }, []);
}

export function useMotionPref(): [MotionPref, (pref: MotionPref) => void] {
  const [pref, setPref] = useState<MotionPref>(current);
  useEffect(() => {
    const update = () => setPref(current);
    listeners.add(update);
    update();
    return () => { listeners.delete(update); };
  }, []);
  return [pref, setMotionPref];
}
