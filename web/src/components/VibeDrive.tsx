/**
 * «Дорога вайба» — сцена в шапке «Моего Вайба»: пока волна играет, машина едет слева направо по дороге,
 * разметка уходит под колёса, а небо потихоньку проходит сутки (рассвет → закат → ночь → рассвет).
 *
 * Всё на CSS-трансформациях и одном inline-SVG: ни canvas, ни rAF, ни запросов. Композитор один:
 * при `playing=false` анимации просто встают на паузу (animation-play-state), а не перезапускаются.
 * Машина — ночной силуэт с неоновым кантом: на фото она читается как ещё одна машина на дороге,
 * а не как наклейка. При `prefers-reduced-motion` (если «Анимации» не включены вручную) не двигается ничего.
 */
const DASHES = [0, 1, 2, 3, 4, 5];

export function VibeDrive({ playing }: { playing: boolean }) {
  return (
    <div className="vibe-drive" data-playing={playing ? '1' : '0'} aria-hidden="true">
      <div className="vibe-sky" />
      <div className="vibe-road" />
      <svg className="vibe-car" viewBox="0 0 132 46" fill="none">
        {/* кузов: тёмный силуэт, светится только кант */}
        <path d="M6 34 L14 22 Q18 16 30 15 L44 14 L58 6 Q64 3 74 3 L92 3 Q104 3 110 10 L120 20 L126 26 Q129 29 128 33 L126 38 L8 38 Z"
          fill="rgba(7,9,16,.94)" stroke="url(#vibeEdge)" strokeWidth="1.9" />
        {/* стекло: отражение неба, почти прозрачное */}
        <path d="M62 8 L74 6 L88 6 L96 12 L60 12 Z" fill="rgba(150,220,255,.22)" />
        <path d="M62 8 L74 6 L88 6 L96 12 L60 12 Z" stroke="rgba(190,240,255,.35)" strokeWidth=".7" />
        {/* неоновый кант по борту */}
        <path d="M11 31 L124 31" stroke="#6ff0ff" strokeWidth="1.4" strokeLinecap="round" opacity=".8" />
        {/* колёса */}
        <g className="vibe-wheel">
          <circle cx="36" cy="37" r="8.6" fill="#05060b" stroke="#5b6b86" strokeWidth="1.3" />
          <circle cx="36" cy="37" r="3.2" fill="#8fa4c4" opacity=".55" />
        </g>
        <g className="vibe-wheel vibe-wheel-rear">
          <circle cx="104" cy="37" r="8.6" fill="#05060b" stroke="#5b6b86" strokeWidth="1.3" />
          <circle cx="104" cy="37" r="3.2" fill="#8fa4c4" opacity=".55" />
        </g>
        {/* фара и стопарь */}
        <path d="M126 26.5 L131 28.5 L126 31 Z" fill="#ffe6a2" />
        <path d="M7 27 L9.5 28.5 L7 30 Z" fill="#ff5c72" />
        <defs>
          <linearGradient id="vibeEdge" x1="6" y1="38" x2="126" y2="4" gradientUnits="userSpaceOnUse">
            <stop stopColor="#7a55ff" />
            <stop offset="0.55" stopColor="#c56bff" />
            <stop offset="1" stopColor="#4fe0ff" />
          </linearGradient>
        </defs>
      </svg>
      {DASHES.map((i) => <i key={i} className="vibe-dash" style={{ animationDelay: `${i * 0.17}s` }} />)}
    </div>
  );
}
