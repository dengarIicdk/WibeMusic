# WORKLOG — что было сделано по FULL-PLAN.md (для следующей нейронки)

> Этот файл — полная карта работ, выполненных по плану `docs/redesign-prompts/FULL-PLAN.md`
> (этапы 1–5, все отчёты в `docs/progress/stages/STAGE-01..05-REPORT.md`). Читай его перед
> тем, как что-то менять: здесь перечислены КАЖДЫЙ изменённый файл, ЗАЧЕМ, ЧЕМ проверено,
> что НЕ проверено и где вероятнее всего ошибки. Если что-то сломано — сначала посмотри
> соответствующий пункт отсюда, а не переписывай с нуля.

Дата работ: 2026-11-17. Машина: Windows, Git Bash, Node 26, Python 3.13 (системный),
проект в `Z:\WIBECODING\WibeMusic-master`. **Каталог НЕ является git-репозиторием** —
ничего не закоммичено, все изменения лежат файлами.

---

## 0. Окружение, которое пришлось разворачивать (важно для воспроизведения)

- **uv**: в PATH отсутствует. Установлен через `python -m pip install uv`, запускать как
  `python -m uv …` (или полный путь `C:\Users\DenGarChiK\AppData\Local\Programs\Python\Python313\Scripts\uv.exe`).
- **hub/.venv**: отсутствовал, создан `python -m uv sync --frozen --group dev` в `hub/`.
- **КРИТИЧНО, известная ловушка проекта**: в Windows-venv нужен `tzdata`, иначе **99 тестов
  падают** с `ZoneInfoNotFoundError` (Europe/Moscow и даже UTC). Ставить строго в venv:
  `python -m uv pip install -p .venv/Scripts/python.exe tzdata`
  (без `-p` uv ставит в глобальный Python 3.13 — уже сделано так один раз по ошибке).
- **Inno Setup 6**: ставился `winget install JRSoftware.InnoSetup` →
  `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe` (этот путь уже прописан в build-installer.ps1).
- **Playwright** (для визуальных проверок): ставлен ВНЕ репозитория в `C:\Users\DenGarChiK\.hm-verify`
  (`npm install playwright` + `npx playwright install chromium`). Скрипты: `shoot.cjs`
  (скриншоты страниц), `responsive.cjs` (проверка горизонтальной прокрутки + хоткеев).
  Скриншоты в `~/.hm-verify/shots/`. Мок-сервер: `cd web && npm run dev:mock -- --port 5199`,
  в браузере нужно задать cookie `hm_session=mock; path=/` (см. shoot.cjs).
- **npm блокирует install-scripts**: electron не скачался автоматически. Лечится
  `npm install-scripts approve electron` + `node node_modules/electron/install.js`.
  Если `dist` распаковался криво (только `locales`) — распаковать zip из
  `%LOCALAPPDATA%\electron\Cache\<hash>\electron-v39.2.3-win32-x64.zip` питоном
  (`zipfile.extractall` в `node_modules/electron/dist`) и записать в
  `node_modules/electron/path.txt` строку `electron.exe`.
- **electron-builder**: зафиксирован **25.1.8** (26-я версия тянет git-зависимости, которые
  npm в этом окружении запрещает). Отдельная засада: распаковка `winCodeSign` падает на
  darwin-symlinks (нет прав на symlink без Developer Mode). Обход: распаковать
  `%LOCALAPPDATA%\electron-builder\Cache\winCodeSign\<hash>.7z` питоном в
  `…\Cache\winCodeSign\winCodeSign-2.6.0` (2 ошибки на darwin-симлинках — норм), после этого
  electron-builder находит кэш и собирает. На CI (windows-latest) этого не нужно.
- **.ps1 с кириллицей**: PowerShell 5.1 читает файл как ANSI без BOM → парсинг ломается.
  `build-installer.ps1` записан в UTF-8 **с BOM** — не пересохранять без BOM.

---

## 1. ЭТАП 1 — аудит и фиксы

### hub (ruff: было 18 замечаний, стало 0)
| Файл | Что сделано |
|---|---|
| `hub/app/listen.py` | `ruff --fix`: сортировка импортов (I001, строка 33); скобки приоритета `and/or` (RUF021, строка 617). Поведение не менялось |
| `hub/app/plays.py` | I001 (импорты) |
| `hub/app/api/smart_shuffle.py`, `hub/app/api/system.py`, `hub/app/jobs/downloads.py` | I001; в downloads.py ещё RUF021 |
| `hub/app/net.py` | RUF021 (2 шт.) |
| `hub/app/library/navidrome.py` | RUF005: `list(dict.items()) + [...]` → `[*dict.items(), (...)]` (2 места, строки ~215/221) |
| `hub/app/library/tagger.py` | RUF005: `(tuple(x) + (0,0))[:2]` → `(*tuple(x), 0, 0)[:2]` |
| `hub/app/library/probe.py` | ASYNC109: параметр `timeout` переименован в `limit` в `_run()`, `probe()`, `detect_silences()`. Внешние вызовы `timeout=` не передают (проверено grep'ом) — поведение то же |
| `hub/app/light.py` | ASYNC240: блокирующие `src.stat()`/`dest.stat()` в лог-строке вынесены в `await asyncio.to_thread(...)` |

### web
| Файл | Что сделано |
|---|---|
| `web/vite.config.ts` | Добавлен `build.rolldownOptions.output.codeSplitting.groups`: `react` (react/react-dom/scheduler) и `vendor` (node_modules). В Vite 8 `manualChunks` НЕ поддерживается — не возвращать его |
| `web/src/App.tsx` | `React.lazy` для Admin, AdminUser, Insights (Overview/Matrix/Recs×2/Track), Assistant×3, Downloads×2, Import×3 — формат `lazy(() => import('./pages/X').then(m => ({ default: m.X })))` (named exports). Добавлен `<Suspense fallback={<PageFallback/>}>` (PageFallback — Spinner по центру) вокруг маршрута |
| `web/src/pages/Home.tsx` | Спиннер → `SkeletonRows n={4}` на время загрузки |

**Проверки этапа**: hub pytest 1086 passed / 74 skipped; ruff чист; `npm run build` без
предупреждений; стартовый чанк 211 kB (61 kB gzip) + react-чанк 219 kB (68 kB gzip).

---

## 2. ЭТАП 2 — дизайн-система и редизайн

| Файл | Что сделано |
|---|---|
| `web/src/index.css` | В `@theme`: `--color-success`, `--track`, `--skeleton-a/b`, `--shadow-card/float/pop`. Новый блок `:root[data-theme='light']` — полная светлая палитра (акцент `#0d9488`) + `color-scheme: light`. `html { overflow-x: clip }` — страховка от горизонтального пана. Классы `.hm-tall` (landscape-герой 200px), `.player-cover` (landscape 9rem), CSS-тултипы `[data-tip]` (см. этап 3), `.anim-fade` (160 мс fade для смены экранов; добавлен в отключение при prefers-reduced-motion). ВАЖНО: embedded-режим Android не тронут — `.hm-embedded`/`.hm-light` работают как раньше, `data-theme` там не применяется |
| `web/src/lib/theme.ts` | **НОВЫЙ**. Выбор `system/light/dark`, хранение `localStorage['hm-theme']`, `data-theme` на `<html>` до первой отрисовки, слежение за `prefers-color-scheme` при system. В EMBEDDED — no-op |
| `web/src/components/ui.tsx` | Новые: `Chip` (тона default/accent/warn/danger/info), `Card` (surface+shadow-card), `ListItem`, `EmptyState` (алиас Empty). `IconButton` получил `data-tip={label}` для CSS-тултипа |
| `web/src/components/Overlays.tsx` | Тосты: хардкодные hex (`#3a1715` и пр.) → семантические `bg-danger/15 text-danger` и т.п. |
| `web/src/components/TabBar.tsx` | `bg-[#0b0b0b]` → `bg-bg` (и `/95` вариант); активный индикатор: точка-акцент под иконкой (TabBar), вертикальная полоска слева (Sidebar) |
| `web/src/components/Icon.tsx` | Добавлена иконка `sun` (для строки «Тема») |
| `web/src/pages/More.tsx` | Строка «Тема» (`ThemeItem`, только STANDALONE): тап циклит system→light→dark, тост с названием |
| `web/src/pages/Player.tsx` | Обложка `rounded-2xl shadow-float` + `WaveGlow` за ней (opacity-60, radial-маска); `key={track.ref}` + `anim-fade` на обложке |
| `web/src/components/MiniPlayer.tsx` | `key={track.ref}` + `anim-up` на карточке (анимация смены трека), `shadow-2xl` → `shadow-float` |
| `web/src/components/WaveHero.tsx` | Класс `hm-tall`; ширина glow `w-[min(1100px,calc(100vw-32px))]` → `w-full max-w-[1100px]` (иначе overflow при сайдбаре на 1024px — реальный баг, исправлен) |
| `web/mock/plugin.ts` | Фикс падения мок-сервера: `new URL('//')` давал 500 на запросы вида `//favicon.ico` — теперь try/catch и `return false` |

**Проверки этапа**: `npm run build`; скриншоты /vibe /search /library /more /player (пустой
и с играющим треком) в dark+light на 360/768/1440 — просмотрены vision-моделью, нареканий нет.

---

## 3. ЭТАП 3 — адаптивность

| Файл | Что сделано |
|---|---|
| `web/src/lib/hotkeys.ts` | **НОВЫЙ**. Space = play/pause, ↑/↓ = громкость ±5%, `/` = фокус поиска (на /search — фокус, иначе navigate('/search')). Активны только при `(pointer: fine)` и не в EMBEDDED; игнор при вводе в поля/модификаторах. Громкость читается через `VolumeMirror` (скрытый компонент с `useListen(s => s.volume)`), потому что хранилище в `listen.ts` приватное, а **listen.ts трогать запрещено планом** |
| `web/src/App.tsx` | `useEffect(() => startHotkeys(), [])` + `<VolumeMirror />` рядом с `<Overlays />` |
| `web/src/pages/Player.tsx` (очередь) | Свайп-влево (dx>70, |dy|<40) убирает трек из очереди (touchstart/touchend на `<li>`); HTML5 DnD (`draggable` для треков после текущего, `onDrop` → `moveInQueue`); кнопки очереди увеличены до `h-11 w-11` (44px) |
| `web/src/components/MiniPlayer.tsx` | Все мелкие кнопки `h-8/w-8/w-9` → `h-11 w-11` (44px): меню, закрыть, +/- рекомендации, ⏮/⏭ |
| `web/src/index.css` | Тултипы: `@media (hover:hover) and (pointer:fine)`; `[data-tip] { anchor-name: --hm-tip }`, `[data-tip]::after { position: fixed; top: anchor(top); left: anchor(center); translate: -50% calc(-100% - 6px); position-try-fallback: --hm-tip-r, --hm-tip-l }` + два `@position-try` блока (переворот у краёв). **Важно**: имя-якорь НЕ используется в `anchor()` — псевдоэлемент по умолчанию якорится к своему элементу; с именем все тултипы липли к первой кнопке (был такой баг, исправлен). Без поддержки anchor-positioning (Firefox) тултипа просто нет — остаётся нативный `title` |
| `web/src/pages/MediaLibrary.tsx` | Обе сетки альбомов: + `lg:[grid-template-columns:repeat(auto-fill,minmax(150px,1fr))]` |

**История с горизонтальной прокруткой (была найдена и исправлена — не откатывать):**
1. Черновой тултип (`position:absolute`, nowrap) раздувал scrollable overflow → библиотека
   «панировала» на всех ширинах. Переписан на fixed+anchor.
2. `position: fixed` тоже давал pan (Chromium включает такие боксы в overflow ICB) —
   лечится `position-try-fallback` (переворот у краёв) + `html { overflow-x: clip }`.
3. Проверка теперь поведенческая: `window.scrollTo(80,0)` → `scrollX` должен остаться 0.
   `scrollWidth > innerWidth` — плохой детектор (clip всё равно показывает избыточный scrollWidth).

**Проверки этапа**: responsive.cjs — 6 страниц × 5 ширин × 2 темы = 0 прокруток; хоткеи
в headless работают; скриншот тултипа у правого края — виден целиком.

---

## 4. ЭТАП 4 — Electron-оболочка

| Файл | Что сделано |
|---|---|
| `desktop/shell/package.json` | **НОВЫЙ**. electron 39.2.3, electron-builder **25.1.8**; `build.files` = main.js/preload.js/splash.html; `win.icon = ../../wibemusic.ico`; `directories.output: "."` (чтобы win-unpacked оказался в `desktop/shell/win-unpacked`, а не `win-unpacked/win-unpacked`) |
| `desktop/shell/main.js` | **НОВЫЙ**. Логика: single instance lock → сплэш → 3с опрос `healthz` (если сервисы уже работают — окно сразу, launcher не запускается) → иначе spawn `python.exe launcher.py --no-browser` и опрос до 60с (при неудаче диалог «Закрыть/Подождать ещё») → окно 1280×800 (min 960×600, bg #0b0b0b, иконка) → `http://localhost:8080/?shell=1` + UA-метка `WibeMusicShell/1.0`. Меню убрано, Ctrl+R работает, F12 только в debug (`!app.isPackaged` или `HM_SHELL_DEBUG=1`). `setWindowOpenHandler`+`will-navigate`: всё, что не localhost:8080 — в `shell.openExternal`. Закрытие окна = скрытие (трей); трей: «Открыть/Остановить» + dblclick; «Остановить» → `launcher.py --stop` → quit. `before-quit`: если выходим не через «Остановить» — всё равно зовём `--stop` (иначе сироки-процессы). Поиск корня установки: packaged — два уровня вверх от exe; dev — `desktop/`; переопределение `WIBEMUSIC_PYTHON`/`WIBEMUSIC_HOME` |
| `desktop/shell/preload.js` | **НОВЫЙ**. Только `contextBridge.exposeInMainWorld('hmShell', { onSplash })` (sandboxed preload — `app`/fs там недоступны, первая версия с `app.isPackaged` была нерабочей, исправлено) |
| `desktop/shell/splash.html` | **НОВЫЙ**. Сплэш: инлайн-SVG иконка (asar не включает `.ico` из корня установки — первая версия с `<img src="../wibemusic.ico">` не работала бы в packaged), прогресс-бар, текст через `hmShell.onSplash` |
| `desktop/launcher.py` | Добавлен флаг `--no-browser`: подавляет оба `webbrowser.open` (иначе оболочка + браузерная вкладка открывались одновременно). Без флага поведение прежнее |
| `web/src/lib/embedded.ts` | Новый экспорт `SHELL` (`?shell=1` или UA `WibeMusicShell/`) |
| `web/src/pages/More.tsx` | В SHELL скрыты «Приложение для Android» и «Установить приложение» (PWA) |
| `desktop/build-installer.ps1` | Этап shell: `npm ci` + `npx electron-builder --dir` в `desktop/shell`, проверка существования `win-unpacked\WibeMusic.exe`, копирование в `stage\shell\win-unpacked` |
| `desktop/WibeMusic.iss` | Ярлыки «Пуск»/рабочий стол/postinstall → `{app}\shell\win-unpacked\WibeMusic.exe`; автозапуск (HKCU Run) → WibeMusic.exe; «Остановить» и UninstallRun остались на `python.exe launcher.py --stop`; добавлен `PrivilegesRequiredOverridesAllowed=commandline` (нужен для тестовой установки `/CURRENTUSER`; default admin не изменился); `UninstallDisplayIcon` → WibeMusic.exe |
| `desktop/shell/package-lock.json` | Сгенерирован (`npm install`) — нужен для `npm ci` в сборке |

**Проверки этапа**: `npx electron-builder --dir` → `desktop/shell/win-unpacked/WibeMusic.exe`;
живой прогон с фейковым Hub на 8080 (скрипт в `/tmp/fakehub.py`): окно открылось сразу,
нативное, без адресной строки (скриншот `shots/shell-window.png`); CloseMainWindow → окно
скрыто, процессы живы (трей). Полный цикл с настоящими сервисами проверен на этапе 5.

---

## 5. ЭТАП 5 — оптимизация, сборка, финал

| Файл | Что сделано |
|---|---|
| `hub/app/api/library.py` | LRU-кэш ресайзов обложек в `get_cover`: `_cover_cache` (dict, FIFO, max 128), ключ `(album_id, size, mtime cover.jpg)` — правка обложки инвалидирует сама. Кэшируется только `size`-вариант |
| `desktop/build-installer.ps1` | Проверка целостности staging ПЕРЕД ISCC: обязательны `hub/app/static/index.html`, `bin/navidrome.exe`, `bin/ffmpeg.exe`, `bin/deno.exe`, `python/python.exe`, `launcher.py`, `shell/win-unpacked/WibeMusic.exe`; иначе `throw`. ВАЖНО: проверка стоит ПОСЛЕ сборки shell (сначала ставили до — падала, т.к. staging\shell ещё не существовал) |
| `README.md` | Раздел «Самый простой запуск — Windows»: приложение открывается в собственном окне (не браузер), сплэш, трей, «Остановить», автозапуск |
| `JOURNAL.md` | Сводная запись по этапам 1–5 |
| `desktop/dist/WibeMusic-Setup.exe` | Пересобран, 264 120 809 байт (было 185,8 МБ; +66 МБ = Electron) |
| `hub/app/static/` | Обновлён финальной web-сборкой (это часть репо, не артефакт) |

**Проверки этапа**:
- `pytest` 1086 passed / 74 skipped; ruff чист; web build без warnings.
- Установщик собран целиком (лог `/tmp/installer-build2.log`, «Staging integrity: OK (7…)»).
- Тихая установка: `WibeMusic-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER
  /DIR=C:\Users\DenGarChiK\.hm-verify\wmtest` → установилось; SHA-256 `hub\app\static\index.html`
  совпал со свежей сборкой (`f62607b3…`); `shell\win-unpacked\WibeMusic.exe` на месте.
- Запуск установленной оболочки: поднялись Navidrome+Hub (healthz 200, Navidrome 302 на 4533),
  окно показало приложение с реальными данными (скриншот `shots/shell-live.png`).
- `launcher.py --stop` (установленным питоном): pids.json удалён, порты 8080/4533 освобождены.
- Деинсталляция `unins000.exe /VERYSILENT` → каталог пуст, записи автозапуска в реестре нет.

---

## 6. Известные ограничения и ПОТЕНЦИАЛЬНЫЕ ОШИБКИ (куда смотреть в первую очередь)

1. **Хоткей Space**: если фокус на кнопке (например, после клика мышью), Space вызовет И клик
   кнопки, И toggle плеера (preventDefault не отменяет активацию кнопки). Возможное решение —
   игнорировать Space, если `document.activeElement` — кнопка/ссылка. Не проверено.
2. **Тултипы**: CSS Anchor Positioning — только Chromium 125+ (Electron ок, Firefox — нет
   тултипа, только нативный title). Если где-то тултип выглядит обрезанным у края — проверять
   `@position-try --hm-tip-r/l` блоки в `index.css`.
3. **Светлая тема**: проверена на «Ещё», «Главной», списках. Не проверена попиксельно на
   Admin/Insights/Assistant — там могут быть остаточные тёмные хардкоды (грепай `#[0-9a-f]{3,6}`
   по `src/pages` — в компонентах ui/TabBar/Overlays уже чисто).
4. **`data-theme` vs `hm-light`**: в embedded-режиме `lib/theme.ts` — no-op, но если приложение
   Android когда-нибудь пришлёт тему ДО загрузки модуля — порядок инициализации может мигнуть.
   Низкий риск.
5. **MiniPlayer на 360px**: после увеличения кнопок до 44px строка плотнее; заголовок трекает
   (min-w-0/truncate), но на совсем узких экранах можно вернуть `w-9` у не критичных кнопок.
6. **Свайп в очереди**: порог 70px подобран на глаз; в headless жест не воспроизводился —
   проверить руками на телефоне. DnD очереди в headless тоже не гонялся.
7. **Electron `before-quit`**: при обычном закрытии окна приложение НЕ quits (трей), а при
   завершении из трея/обновлении зовёт `launcher.py --stop`. Если пользователь закроет оболочку
   и захочет оставить сервисы работать (например, для телефона) — они будут остановлены.
   Это осознанный выбор, но можно обсудить.
8. **Кэш обложек**: 128 записей × до ~200КБ = до ~25МБ RAM в процессе Hub. Если библиотека
   огромная и памяти жалко — уменьшить `_COVER_CACHE_MAX`.
9. **electron-builder 25.1.8 вместо 26**: если обновлять — вернуть 26 можно только там, где
   npm разрешает git-зависимости (CI). Локально падает на `@electron/node-gyp`.
10. **Не проверено на слух/вживую**: воспроизведение звука, перезагрузка Windows (автозапуск),
    вход admin заново (сессия уже была в данных при тесте), Android APK (не собирался —
    только CI, как и раньше).
11. **Тестовые остатки на машине**: `~/.hm-verify/` (Playwright, скрипты, скриншоты), Inno Setup,
    uv в глобальном Python, electron-кэши в `%LOCALAPPDATA%`. Репозиторий они не загрязняют.
12. **Git**: каталог не репозиторий; STATE.md упоминает remote `wibemusic` — публиковать
    некуда и нечем, изменения только файлами.

---

## 7. Быстрая шпаргалка по командам проверки

```bash
# hub
cd hub && python -m uv run pytest -q          # 1086 passed, 74 skipped
cd hub && python -m uv run ruff check app     # All checks passed!

# web
cd web && npm run build                        # без warnings; static падает в hub/app/static
cd web && npm run dev:mock -- --port 5199      # мок; cookie hm_session=mock

# shell
cd desktop/shell && npx electron-builder --dir # → desktop/shell/win-unpacked/WibeMusic.exe

# installer (нужен ISCC в %LOCALAPPDATA%\Programs\Inno Setup 6)
cd desktop && powershell -ExecutionPolicy Bypass -File build-installer.ps1 `
  -Uv "C:/Users/DenGarChiK/AppData/Local/Programs/Python/Python313/Scripts/uv.exe"

# тихая тестовая установка
./dist/WibeMusic-Setup.exe /VERYSILENT /CURRENTUSER /DIR=<tmp>
# проверка SHA-256 index.html против hub/app/static, затем деинсталляция unins000.exe /VERYSILENT
```

Отчёты этапов: `docs/progress/stages/STAGE-01-REPORT.md` … `STAGE-05-REPORT.md`.
