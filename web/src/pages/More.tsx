import { useEffect, useState, type ReactNode } from 'react';
import { api } from '../api/client';
import type { SoulseekStatusOut } from '../api/types';
import { STANDALONE, SHELL } from '../lib/embedded';
import { useSession } from '../lib/session';
import { Icon, type IconName } from '../components/Icon';
import { PageHeader, Spinner, cx } from '../components/ui';
import { semanticSearchSupported } from '../lib/capabilities';
import { useAsync } from '../lib/hooks';
import { setMotionPref, useMotionPref } from '../lib/motion';
import { useNetMode } from '../lib/netmode';
import { notifyPermission, requestNotifyPermission, type NotifyPermission } from '../lib/notify';
import { Link } from '../lib/router';
import { setSmartEnabled, useSmartEnabled } from '../lib/smartShuffle';
import { attempt, confirmDialog, toast } from '../lib/ui';
import { cycleTheme, themeLabel, useThemeChoice } from '../lib/theme';

interface InstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

// beforeinstallprompt fires early, possibly before this page mounts: keep it globally.
let deferredInstall: InstallPromptEvent | null = null;
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredInstall = e as InstallPromptEvent;
});

export function MorePage() {
  const { me, logout } = useSession();
  const [perm, setPerm] = useState<NotifyPermission>(notifyPermission);
  const [canInstall, setCanInstall] = useState(!!deferredInstall);
  const smart = useSmartEnabled();
  const [mode, setMode] = useNetMode();
  // Есть ли в сборке APK: пункт про Android появляется только вместе с файлом
  const health = useAsync((signal) => api.sourceHealth(signal), []);
  // Умный поиск: Hub сообщает в /healthz, настроен ли embedder. Честный статус вместо «функции не видно».
  const [semantic, setSemantic] = useState<boolean | null>(null);
  useEffect(() => {
    void semanticSearchSupported().then(setSemantic);
  }, []);
  const [motion] = useMotionPref();
  const standalone = window.matchMedia('(display-mode: standalone)').matches;

  useEffect(() => {
    const on = () => setCanInstall(!!deferredInstall);
    window.addEventListener('beforeinstallprompt', on);
    window.addEventListener('appinstalled', on);
    return () => {
      window.removeEventListener('beforeinstallprompt', on);
      window.removeEventListener('appinstalled', on);
    };
  }, []);

  const enableNotifications = async () => {
    const p = await requestNotifyPermission();
    setPerm(p);
    if (p === 'granted') toast('Уведомления включены', 'success');
    else if (p === 'denied') toast('Уведомления запрещены. Разрешите их в настройках сайта в браузере.', 'error');
  };

  const install = async () => {
    if (!deferredInstall) return;
    await deferredInstall.prompt();
    await deferredInstall.userChoice.catch(() => undefined);
    deferredInstall = null;
    setCanInstall(false);
  };

  const doLogout = async () => {
    if (await confirmDialog({ title: 'Выйти из аккаунта?', okLabel: 'Выйти' })) await logout();
  };

  const permText: Record<NotifyPermission, string> = {
    granted: 'Включены',
    denied: 'Запрещены в настройках браузера',
    default: 'Нажмите, чтобы включить',
    unsupported: 'Не поддерживаются этим браузером',
  };

  return (
    <div>
      <PageHeader title="Ещё" />
      <div className="mx-4 mb-4 flex items-center gap-3 rounded-xl bg-surface p-4">
        <span className="flex h-12 w-12 items-center justify-center rounded-full bg-accent text-lg font-bold uppercase text-on-accent">{me.username.slice(0, 1)}</span>
        <div className="min-w-0 flex-1">
          <div className="truncate font-semibold">{me.username}</div>
          <div className="truncate text-xs text-muted">
            {me.is_admin ? 'Администратор' : 'Пользователь'}
            {me.email ? ` · ${me.email}` : ''}
            {me.google_email ? ` · Google: ${me.google_email}` : ''}
          </div>
        </div>
      </div>

      <ul className="mx-4 overflow-hidden rounded-xl bg-surface">
        {STANDALONE && <ThemeItem />}
        {/* Анимации: «Авто» слушает системную настройку, «Вкл» оживляет сцену и винил даже при выключенных эффектах */}
        <Item
          icon="disc"
          title="Анимации"
          sub={motion === 'on' ? 'Сцена едет и винил крутится всегда' : 'Как в системе: при выключенных эффектах всё стоит'}
          onClick={() => setMotionPref(motion === 'on' ? 'auto' : 'on')}
          right={<Switch on={motion === 'on'} />}
        />
        {/* Режим добычи музыки: онлайн — всё из интернета, офлайн — только то, что уже в библиотеке */}
        <Item
          icon={mode === 'offline' ? 'download' : 'wave'}
          title="Режим"
          sub={mode === 'offline'
            ? 'Оффлайн: только песни из библиотеки, без интернета'
            : 'Онлайн: поиск и волна берут новое из интернета'}
          onClick={() => setMode(mode === 'offline' ? 'online' : 'offline')}
          right={<span className={`text-xs font-semibold ${mode === 'offline' ? 'text-dim' : 'text-accent'}`}>
            {mode === 'offline' ? 'Оффлайн' : 'Онлайн'}
          </span>}
        />
        {STANDALONE && (
          <Item
            icon="shuffleSmart"
            title="Умное перемешивание в режимах"
            sub="Кнопка перемешивания в плейлисте и «Понравившихся» добавляет рекомендации"
            onClick={() => setSmartEnabled(!smart)}
            right={<Switch on={smart} />}
          />
        )}
        {/* Сеть: задержки источников и прокси — ответ на «песни долго грузятся» */}
        <Item icon="radio" to="/net" title="Сеть и ускорение" sub="Кто тормозит и как пустить музыку через прокси" />
        <Item icon="history" to="/stats" title="Итоги" sub="Ваша музыка в цифрах: топ, минуты, откуда запускали" />
        {!semantic && (
          <Item
            icon="search"
            title="Умный поиск"
            sub={semantic === null ? 'Проверяем…' : 'Не включён: нужен embedder (векторы звука и текста)'}
          />
        )}
        {/* С телефона: LAN-режим, QR и пароль — только админ может открыть порт наружу */}
        {me.is_admin && (
          <Item icon="radio" to="/phone" title="С телефона" sub="LAN-режим, QR-код и вход с телефона" />
        )}
        {me.is_admin && (
          <Item icon="library" to="/storage" title="Хранилище" sub="Папка музыки, свои папки и пересканирование" />
        )}
        {me.is_admin && (
          <Item icon="history" to="/backups" title="Резервные копии" sub="Копии базы раз в сутки: посмотреть и восстановить" />
        )}
        <Item icon="upload" to="/upload" title="Загрузить файлы" sub="Свои аудиофайлы с телефона" />
        <Item icon="playlist" to="/playlists" title="Плейлисты" sub="Ваши плейлисты в Navidrome" />
        <Item icon="transfer" to="/import" title="Перенести музыку" sub="Из Яндекс Музыки и Spotify: ♥, плейлисты, альбомы" />
        {/* Админка была доступна только по прямому адресу: из «Ещё» на неё не было ссылки */}
        {me.is_admin && <Item icon="lock" to="/admin" title="Админка" sub="Пользователи, вкусы, миксы и волны" />}
        {me.is_admin && <SoulseekSettings />}
        {/* Ссылка на APK — только если файл реально есть в сборке (`/healthz.apk`), иначе она вела на 404 */}
        {!SHELL && health.data?.apk && <Item icon="install" href="/app/latest.apk" title="Приложение для Android" sub="HomeMusic: офлайн, плеер в шторке, тот же аккаунт" />}
        {me.public_music_url && <Item icon="external" href={me.public_music_url} title="Navidrome" sub="Веб-интерфейс библиотеки" />}
        <Item
          icon="bell"
          title="Уведомления"
          sub={permText[perm]}
          onClick={perm === 'default' ? enableNotifications : undefined}
          right={perm === 'granted' ? <Icon name="check" size={20} className="text-accent" /> : undefined}
        />
        {canInstall && !standalone && !SHELL && <Item icon="install" title="Установить приложение" sub="На домашний экран, с «Поделиться» → WibeMusic" onClick={install} />}
        <Item icon="alert" to="/about" title="О приложении" sub="Версия, сборка, логи и диагностика" />
        <Item icon="logout" title="Выйти" onClick={doLogout} danger />
      </ul>

      <p className="px-6 py-6 text-center text-xs text-dim">WibeMusic · личный музыкальный сервис</p>
    </div>
  );
}

/** Theme of the standalone PWA: a tap cycles «как в системе» → светлая → тёмная. Inside the app the theme
 * is the app's own, so the row is not shown there (the parent renders it only for STANDALONE). */
function ThemeItem() {
  const choice = useThemeChoice();
  const onPick = () => {
    const next = cycleTheme();
    toast(`Тема: ${themeLabel(next).toLowerCase()}`, 'info');
  };
  return <Item icon="sun" title="Тема" sub={themeLabel(choice)} onClick={onPick} right={<Icon name="chevron" size={18} className="text-dim" />} />;
}

const SOULSEEK_STATE: Record<SoulseekStatusOut['state'], string> = {
  disabled: 'Источник выключен',
  unreachable: 'slskd недоступен',
  auth_error: 'Ошибка ключа API',
  connecting: 'Вход в сеть Soulseek',
  disconnected: 'Нет подключения к сети Soulseek',
  ready: 'Подключён к сети Soulseek',
};

function SoulseekSettings() {
  const res = useAsync((signal) => api.soulseekStatus(false, signal), []);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (busy) return;
    setBusy(true);
    const result = await attempt(() => api.soulseekStatus(true));
    if (result) res.setData(result);
    setBusy(false);
  };
  const status = res.data;
  // Soulseek is off unless its account is configured: nothing to check then
  if (!status || status.state === 'disabled') return null;
  const summary = status?.search_error ? 'Пробный поиск не ответил'
    : status?.search_matches != null ? `Поиск ответил: ${status.search_matches} файлов`
    : status ? SOULSEEK_STATE[status.state] : 'Проверить подключение и поиск';
  return (
    <Item icon="search" title="Проверить Soulseek" onClick={run}
      sub={busy ? 'Проверяем…' : summary}
      right={busy ? <Spinner size={18} /> : undefined} />
  );
}

function Switch({ on }: { on: boolean }) {
  return (
    <span role="switch" aria-checked={on} className={cx('relative h-6 w-10 shrink-0 rounded-full transition-colors', on ? 'bg-accent' : 'bg-line')}>
      <span className={cx('absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all', on ? 'left-[18px]' : 'left-0.5')} />
    </span>
  );
}

function Item({
  icon,
  title,
  sub,
  to,
  href,
  onClick,
  right,
  danger,
}: {
  icon: IconName;
  title: string;
  sub?: string;
  to?: string;
  href?: string;
  onClick?: () => void;
  right?: ReactNode;
  danger?: boolean;
}) {
  const inner = (
    <>
      <Icon name={icon} size={22} className={danger ? 'text-danger' : 'text-muted'} />
      <span className="min-w-0 flex-1">
        <span className={cx('block', danger && 'text-danger')}>{title}</span>
        {sub && <span className="block truncate text-xs text-muted">{sub}</span>}
      </span>
      {right ?? ((to || href || onClick) && <Icon name={href ? 'external' : 'chevron'} size={18} className="text-dim" />)}
    </>
  );
  const cls = 'flex min-h-16 w-full items-center gap-4 px-4 py-2 text-left hover:bg-fg/5';
  return (
    <li className="border-b border-line/60 last:border-0">
      {to ? (
        <Link to={to} className={cls}>
          {inner}
        </Link>
      ) : href ? (
        <a href={href} target="_blank" rel="noopener noreferrer" className={cls}>
          {inner}
        </a>
      ) : onClick ? (
        <button type="button" onClick={onClick} className={cls}>
          {inner}
        </button>
      ) : (
        <div className={cls}>{inner}</div>
      )}
    </li>
  );
}
