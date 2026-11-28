# ЭТАП 01 — Аудит и исправление недочётов

Дата: 2026-11-17. Статус: DONE.

## Что сделано

### 1. Аудит
- Прошёлся по `hub/app/` и `web/src/`. Общий вывод: кодовая база в хорошем состоянии —
  слоистая структура (api / lib / components / pages), обработка ошибок API уже
  человекочитаемая и на русском (`web/src/api/client.ts`: `detailToMessage` для строк
  FastAPI, массивов валидации, 401/403/404/413/429/5xx, «Нет связи с сервером» при сетевом
  сбое; `errorMessage()` для показа). Критичных дыр не найдено.
- Ruff (свежая версия) нашёл не 3, а **18 замечаний** в `hub/app` (I001, RUF021, RUF005,
  ASYNC109, ASYNC240) — в том числе известные 3 в `listen.py` (строки 33, 617).
- Тестовая среда пересоздана с нуля на этой машине: `uv sync --frozen --group dev`
  (venv отсутствовал), плюс известный из STATE.md нюанс — в Windows-venv нужен `tzdata`,
  иначе падают 99 тестов (ZoneInfoNotFoundError). Установлен в venv (`uv pip install -p
  .venv/Scripts/python.exe tzdata`).

### 2. Исправления
- **Ruff: все 18 замечаний устранены, `ruff check app` — «All checks passed!»**
  - `ruff check --fix`: сортировка импортов (I001) в `listen.py`, `plays.py`,
    `api/smart_shuffle.py`, `api/system.py`, `jobs/downloads.py`; скобки приоритета
    `and/or` (RUF021) в `listen.py:617`, `net.py`, `jobs/downloads.py` — поведение не меняется.
  - Вручную: `library/navidrome.py` (RUF005: `list(...) + [...]` → `[*..., ...]`, 2 места),
    `library/tagger.py` (RUF005), `library/probe.py` (ASYNC109: параметр `timeout` → `limit`
    в `_run`/`probe`/`detect_silences` — внешние вызовы `timeout=` не передают, поведение
    то же), `light.py` (ASYNC240: блокирующий `src.stat()`/`dest.stat()` в логе вынесены в
    `asyncio.to_thread`).
- **Vite warning «chunk >500 kB» устранён** (`web/vite.config.ts`): Vite 8 использует
  Rolldown, `manualChunks` больше не поддерживается — настроен
  `build.rolldownOptions.output.codeSplitting.groups`: отдельные чанки `react`
  (react/react-dom/scheduler) и `vendor` (остальные node_modules). Плюс `React.lazy` для
  тяжёлых и редко открываемых экранов в `web/src/App.tsx` (Admin, AdminUser, все Insights,
  Assistant ×3, Downloads ×2, Import ×3) с фолбэком-спиннером (`PageFallback`).
  Service worker и BUILD_ID-плагин не тронуты: SW прекеширует ассеты из `index.html` и
  докеширует `/assets/*` при первом запросе, так что ленивые чанки работают офлайн со второй
  загрузки.
- **Обработка ошибок API** — уже соответствовала требованиям (см. аудит); дополнительных
  правок не потребовалось.

### 3. UX-мелочи
- Заменён спиннер на скелетон (`SkeletonRows`) на «Главной» PWA (`pages/Home.tsx`) —
  данные приходят дольше 300 мс, скелетон честнее показывает структуру.
- Пустые состояния и ошибки уже были: `Empty`, `ErrorState`, `SkeletonRows` используются в
  Library, Search, Playlists, Mix, Downloads, Import, Admin, MediaLibrary,
  CatalogCollections, Player («Сейчас ничего не играет» с действием-подсказкой), Home
  («Пока здесь пусто» с кнопками «Найти музыку»/«Загрузить файлы»).

## Проверки
- `cd hub && uv run pytest -q` → **1086 passed, 74 skipped** — совпадает с базой, ничего не сломано и не потеряно.
- `cd hub && uv run ruff check app` → **All checks passed!**
- `cd web && npm run build` → typecheck + build прошли, **предупреждения о размере чанка нет**.
  Стартовый бандл: `index` 211 kB (61 kB gzip) + `react` 219 kB (68 kB gzip); ленивые экраны —
  чанками по 0.6–27 kB.

## Что не удалось / ограничения
- Ruff в CI — report-only; локально теперь чисто, при следующем запуске CI можно вернуть
  шаг в блокирующий режим (вне объёма этапа).
- Живой прогон интерфейса в браузере отложен до этапа 2 (`npm run dev:mock`).
