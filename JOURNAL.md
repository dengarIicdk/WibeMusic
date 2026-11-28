# Журнал работ WibeMusic

## 2026-11-23 — служебные экраны релиза (2.1, 2.3–2.6) и бесплатные источники

Доделаны пункты плана релиза, кроме Android. Версия приложения вынесена в `VERSION` + `hub/app/version.py`
(`WIBEMUSIC_VERSION` перекрывает файл, `WIBEMUSIC_BUILT_AT` — дату сборки), `desktop/build-installer.ps1` передаёт
её установщику через `/DAppVersion`.

Новый модуль `hub/app/api/admin_system.py`: «О приложении» (версия, сборка, пути, `/logs/{name}` и диагностика с
вырезанными секретами), «Резервные копии» (список, копия сейчас, восстановление с проверкой `PRAGMA integrity_check`,
снимком текущей базы в `hub-before-restore-*.sqlite3`, снятием `-wal`/`-shm` и перезапуском через `os._exit`),
«Хранилище» (папка музыки, свои папки, `need_restart`, пересканирование), «С телефона» (LAN-тумблер в
`DATA_DIR/network.json`, адрес в сети, пароль администратора из `secrets.json`) и `/restart`. Лаунчер читает
`network.json` и биндит `0.0.0.0` только в LAN-режиме, а установщик спрашивает про музыку и данные при удалении.

Интерфейс: экраны «О приложении», «Резервные копии», «Хранилище», «С телефона» (QR рисуется локально через `qrcode`,
адрес не уходит в сторонний сервис), пункты в «Ещё» — только у администратора, кроме «О приложении».

Источники: добавлены бесплатные каталоги без ключа — Audius (discovery API + `/v1/tracks/{id}/stream`), Internet
Archive (advancedsearch + metadata, файл выбирается лениво) и Jamendo (только при `sources.jamendo.client_id`). Они
стоят в конце `sources.ru`/`default` и в `download_fallback`: не скрапятся, поэтому отвечают, когда зеркала недоступны,
и добавляют файлы на вкладку поиска. `smoke_test_providers` не считает пустой ответ каталога ошибкой.

Установщик пересобран: `desktop/dist/WibeMusic-Setup.exe`, 265 775 785 байт, 01:51. `build-installer.ps1` сохранён как
UTF-8 с BOM: Windows PowerShell 5.1 читал его как ANSI и падал на кириллице в строках. В staging проверены
`hubpppidmin_system.py`, `providers\{audius,archive,jamendo}.py`, `VERSION`, `BUILD_INFO.json` и новые экраны
(`About--JfleN3t.js`, `Backups-Cj0GcG7L.js`, `Storage-Dpe4z1kN.js`, `Phone-DM4CUsaK.js`), `Staging integrity: OK`.

Проверки: `pytest` — 1142 passed, 76 skipped (включая новые `test_audius.py`, `test_archive.py`, `test_jamendo.py`,
`test_admin_system.py`); `npm run build` — прошёл. Живой прогон Hub с поддельным Navidrome: `/api/system/about`,
`/backups` (+ создание и отказ на `../`), `/storage` (+ сохранение), `/network` (+ LAN), `/diagnostics`, `/restart`
отвечают 200 и пишут `network.json`, `config.yaml` и копию базы. Не проверено вживую: UI в браузере (нет Electron/
Playwright в окружении), реальные ответы Audius/Archive/Jamendo (сеть из этой машины блокирует), E2E в CI — по-прежнему
не автоматизировано.


## 2026-11-14 — S08-T01 (DONE; браузерная приёмка требует тестового входа)

Добавлены read-only Deezer подборки в Hub и frontend: похожие исполнители, радио артиста, жанры, редакционные/чартовые плейлисты и просмотр/прослушивание публичного плейлиста. Добавлены API-контракт, модели/TTL-кэширование, ownership-аннотации и тесты пагинации, включая запрет перехода по внешнему pagination URL. Используется существующий общий плеер; существующее правило не воспроизводить 30-секундные preview не менялось. Решение: [D004](DECISIONS.md#d004--источник-и-контракты-для-широких-подборок). Отчёт: [S08-T01](docs/progress/steps/S08-T01.md).

Проверки: целевые Hub тесты — 52 passed; полная Hub suite после последних правок — 1083 passed, 74 skipped; `npm run build` — прошёл, предупреждение Vite о chunk >500 kB; `compileall` прошёл. Ruff отсутствует в доступной venv. Браузером проверен актуальный стек Multipass: приложение открывается и показывает вход; авторизованная UI/аудиопроверка заблокирована отсутствием тестовой сессии (ожидаемый гостевой `401 /api/auth/me`).

## 2026-11-14 — S09-T01 (CI и документация готовы; EXE ждёт пересборки)

Добавлены GitHub Actions: `checks.yml` (web build и Hub pytest), `windows-installer.yml` (Inno Setup на windows-latest), `android.yml` (JDK 17 и Gradle 8.9) и публикация assets на version tag. Шаг Ruff переведён в report-only: в дереве есть известные замечания вне текущей работы, массовая правка чужих файлов не выполнялась.

README переписан по фактическому поведению: Windows — установщик, меню «Пуск» → WibeMusic, интерфейс `http://localhost:8080`, Navidrome `http://localhost:4533`, пароль `admin` в `%LOCALAPPDATA%\WibeMusic\secrets.json`. Android описан как WebView-клиент без собственного сервера, API 24+, debug-подпись, сборка только в CI. `web/tsconfig.tsbuildinfo` добавлен в `.gitignore`.

Проверки: YAML всех workflow разбирается; `npm run build` прошёл, `hub/app/static` перезаписан свежей сборкой. Прерванная пересборка установщика оставила неполный staging (в `bin` только `navidrome.exe`, `stage/hub` пуст, static нет), поэтому `desktop/dist/WibeMusic-Setup.exe` от 12:16 считается устаревшим. Android SDK/Gradle локально отсутствуют. Отчёт: [S09-T01](docs/progress/steps/S09-T01.md).

## 2026-11-14 — S09-T01 завершён (установщик пересобран и проверен)

Установщик пересобран после production web build: `desktop/dist/WibeMusic-Setup.exe`, 185 788 913 байт, 15:27. Первая попытка упала из-за `-Uv "python -m uv"` (PowerShell искал одноимённый исполняемый файл); повтор с полным путём к `uv.exe` прошёл, скачанные архивы ffmpeg/deno/navidrome были в кэше.

Содержимое EXE проверено не по размеру, а фактической тихой установкой во временный каталог: в установленном дереве есть `hub\app\static\index.html` со ссылкой на `index-COjWPlNM.js`, этот файл побайтно совпадает со свежей сборкой (SHA-256 `33b63ee6…fd14d68`) и содержит экран «Мой Вайб». Установка удалена, остатков в автозапуске нет.

Ограничение: Android-APK собирается только в CI (локально нет Android SDK и Gradle); debug-подпись, release-keystore не настроен.

## 2026-11-14 — S10-T01 (превью убраны, повторы снижены)

Причина превью: серверный запрет `full_only` работал, но фронтенд не передавал `full` в `/api/listen/stream`, а предзагрузка `_warm()` кэшировала превью. Теперь `listenStreamUrl` шлёт `full=1`, `_warm` прогревает только полные версии, метка «превью 30 сек» удалена, а трек без полной версии показывает сообщение вместо звука.

Повторы: память о прослушанном жила только в сессии (`IDLE` 24 ч её закрывает). Добавлены `recent_fingerprints()` (30 дней по `PlayEvent`, поля `artist_credit` / `artists[0].name`) и загрузка их в `heard` при старте волны. Порядок выдачи варьируется перемешиванием равных кандидатов в `absorb()` с детерминированным seed от прогресса сессии — поэтому повторный запрос по неизменённой сессии всё ещё возвращает очередь как была.

Проверки: полный Hub набор — 1086 passed, 74 skipped (3 новых теста); `test_wave` + `test_listen` — 82 passed; миксы — 79 passed; `npm run build` прошёл. Ruff по `wave.py` чист; 3 прежних замечания в `listen.py` (строки 33, 617) не трогались. Отчёт: [S10-T01](docs/progress/steps/S10-T01.md).

## 2026-11-17 — Полная переработка (этапы 1–5, docs/redesign-prompts/FULL-PLAN.md)

Выполнены все пять этапов плана переработки, отчёты в `docs/progress/stages/STAGE-01..05-REPORT.md`.

**Этап 1 — аудит и фиксы.** Ruff: устранены все 18 замечаний в `hub/app` (было 3 известных в `listen.py`; свежий ruff нашёл I001/RUF021/RUF005/ASYNC109/ASYNC240 и в других файлах) — `ruff check app` чист. Vite-предупреждение «chunk >500 kB» убрано: Vite 8 (Rolldown) — настроен `codeSplitting.groups` (react/vendor) и `React.lazy` для Admin/Insights/Assistant/Downloads/Import; стартовый JS 211 kB (61 kB gzip). Тестовая среда пересоздана (`uv sync --frozen --group dev` + `tzdata` в venv). Полный набор — 1086 passed, 74 skipped.

**Этап 2 — дизайн-система.** Токены в `index.css` (success, тени card/float/pop, track, skeleton), светлая тема для автономного режима (`data-theme="light"`) с переключателем «Как в системе → Светлая → Тёмная» на «Ещё» (`lib/theme.ts`); в embedded-режиме тема по-прежнему управляется приложением. Новые примитивы `ui.tsx` (Chip, Card, ListItem, EmptyState), хардкодные hex заменены токенами (TabBar/Sidebar/тосты). Плеер: обложка со свечением WaveGlow, анимации смены трека, индикаторы активных пунктов TabBar/Sidebar, fade-переходы экранов (160 мс, с учётом prefers-reduced-motion). Проверено скриншотами (Playwright) в обеих темах на 360/768/1440.

**Этап 3 — адаптивность.** Сетки альбомов на auto-fill от 1024 px; цели ≥44 px в мини-плеере и очереди; свайп-влево убирает трек из очереди; drag-and-drop строк очереди на десктопе; горячие клавиши (Space — пауза, ↑↓ — громкость, `/` — поиск, `lib/hotkeys.ts`, только при pointer:fine и не в embedded); CSS-тултипы иконочных кнопок через CSS Anchor Positioning с фолбэками у краёв; компактный плеер и герой в landscape телефона. Автопроверка: ни на одной из 6 страниц в обеих темах на 360/412/768/1024/1440 нет горизонтальной прокрутки (попутно исправлены overflow от тултипов и WaveHero).

**Этап 4 — Electron-оболочка.** `desktop/shell` (main/preload/splash): сплэш → опрос healthz (если сервисы уже работают — окно сразу) → запуск `launcher.py --no-browser` → окно 1280×800 без адресной строки; закрытие — в трей («Открыть/Остановить»), «Остановить» зовёт `launcher.py --stop`; внешние ссылки — в системный браузер; single instance; F12 только в debug. Установщик: ярлыки/автозапуск/postinstall переведены на `shell\win-unpacked\WibeMusic.exe`. Живо проверено: окно открывается сразу при работающем Hub, закрытие сворачивает в трей.

**Этап 5 — сборка и финал.** Кэш ресайзов обложек в `api/library.py` (LRU 128 по album+size+mtime). В `build-installer.ps1` — сборка shell и проверка целостности staging (7 обязательных файлов, включая `hub/app/static/index.html` и `shell\win-unpacked\WibeMusic.exe` — чинит «прерванная сборка оставила неполный staging»). Установщик пересобран (264 МБ, Electron +66 МБ), проверен тихой установкой во временный каталог: SHA-256 `index.html` совпадает со свежей сборкой, shell на месте; запуск установленной оболочки поднял Navidrome+Hub, окно показало приложение; `launcher.py --stop` освободил порты 8080/4533; установка удалена, автозапуск чист. В `WibeMusic.iss` добавлен `PrivilegesRequiredOverridesAllowed=commandline` (для тестовых установок; по умолчанию — как было). Финальные проверки: web build без предупреждений, hub pytest 1086 passed / 74 skipped, ruff чист.
