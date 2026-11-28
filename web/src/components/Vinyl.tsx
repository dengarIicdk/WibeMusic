import type { CSSProperties } from 'react';
import { Icon } from './Icon';
import { cx } from './ui';

/** «Винил вайба»: пластинка вместо квадратной обложки — тот же размер, но она вращается, пока звучит музыка.
 *
 * Слои снизу вверх: ротор (диск с канавками, блик и метка на кромке) → лейбл с обложкой → шпиндель → тонарм.
 * Вращается только ротор: обложка-лейбл стоит на месте, поэтому название и картинка остаются читаемыми, а по
 * метке на кромке видно, что пластинка живая. Вращение — одна CSS-анимация `transform` (композитор GPU):
 * ни `requestAnimationFrame`, ни canvas, ни лишних перерисовок React.
 *
 * `tonearm` — только для большого плеера: тонарм опускается на пластинку, когда играет, и приподнимается на
 * паузе (`transition`, не анимация). При `prefers-reduced-motion` не вращается ничего (см. index.css). */
export function Vinyl({
  src,
  alt,
  playing,
  tonearm = false,
  className,
}: {
  src?: string | null;
  alt: string;
  playing: boolean;
  tonearm?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cx('vinyl', playing && 'vinyl-playing', !playing && 'vinyl-paused', className)}
      style={{ aspectRatio: '1 / 1' } as CSSProperties}
    >
      <span className="vinyl-rotor" aria-hidden="true" />
      <span className="vinyl-grooves" aria-hidden="true" />
      <span className="vinyl-sheen" aria-hidden="true" />
      <span className="vinyl-tick" aria-hidden="true" />
      <span className="vinyl-label">
        {src ? (
          <img src={src} alt={alt} draggable={false} decoding="async" />
        ) : (
          <span className="vinyl-note" aria-label={alt} role="img">
            <Icon name="note" size={22} />
          </span>
        )}
      </span>
      <span className="vinyl-spindle" aria-hidden="true" />
      {tonearm && (
        <svg className="vinyl-arm" viewBox="0 0 100 100" aria-hidden="true">
          <circle cx="88" cy="12" r="8.5" fill="#1d1d1d" stroke="#333" strokeWidth="1.2" />
          <circle cx="88" cy="12" r="2.4" fill="var(--color-accent)" opacity=".8" />
          <g className="vinyl-tonearm">
            <rect x="86" y="14" width="4.6" height="52" rx="2.3" fill="#2e2e2e" stroke="#3d3d3d" strokeWidth=".8" />
            <rect x="80.5" y="60" width="15" height="7.5" rx="2" fill="#3a3a3a" stroke="#4a4a4a" strokeWidth=".8" />
            <rect x="85" y="64" width="6" height="3" rx="1.5" fill="var(--color-accent)" opacity=".55" />
          </g>
        </svg>
      )}
    </div>
  );
}
