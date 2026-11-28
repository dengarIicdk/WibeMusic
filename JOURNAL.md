# Журнал работ WibeMusic

## 2026-11-28 — версия 0.4.3: поиск музыки прямо на телефоне

**Android: свои источники.** `providers/Providers.kt` — hitmox (ru.hitmox.net + зеркала) и muzofond на чистом
HTTP: браузерный UA, `Accept-Language: ru`, разбор `li.tracks__item[data-musmeta]` и `li.item[data-id]` на
регулярках, полный mp3 берётся из `/get/music/…` и CDN-ссылки. `NativeEngine.kt`: `NativeSearch` опрашивает оба
источника параллельно (общий бюджет 9 с, кеш выдачи на минуту, ранжирование по совпадению слов), `NativeDownload`
качает в `filesDir/library/...` вместе с обложкой и пишет строку в `OfflineStore` с `ref` `hitmox:<id>` /
`muzofond:<id>`. Локальный сервер получил `GET /api/search?q=` и `GET /api/save?...`. На автономной странице —
третья вкладка «Поиск»: играть можно сразу (поток источника), ↓ кладёт трек в «Скачанное».

**Перенос .zip на ПК.** `save.import_index` (`hub/app/save.py`) — при импорте архива без базы Hub
(телефонный сейв) строки берутся из `library/index.json`: создаются альбомы (с обложкой), треки получают
`source="save"`, относительный путь и fingerprint. API вызывает это, когда в манифесте `has_hub_db: false`.
Повторный импорт не дублирует строки (проверка по пути). Поэтому песня, скачанная на телефоне, после импорта
`.zip` появляется в библиотеке на компьютере.

Версия 0.4.3 (`versionCode 7`). Проверки: Hub `pytest` — 1201 passed (новые `tests/test_save.py`: архив
телефона с музыкой, повторный импорт, «лёгкий» сейв без строк), `ruff` чист. Не проверено: живой поиск на
телефоне (нет Android-устройства; правила разбора повторяют проверенные в Hub фикстуры).

## 2026-11-28 — версия 0.4.2: телефон находит сервер сам

**Hub.** `app/discovery.py`: UDP-ответчик на порту 8099. Отвечает юникотом только на точный пакет
`WIBEMUSIC-DISCOVER`, в ответе — `app`, `version`, `port`, `name` (имя компьютера), всё в ASCII. Поднимается в
lifespan при старте (`net.discovery`, по умолчанию включён), закрывается в finally; занятый порт не роняет Hub, а
оставляет ручной ввод адреса. Установщик добавил правило брандмауэра UDP 8099 (private), в `deploy/config.vps.yaml`
поиск выключен.

**Android.** `Discovery.kt` шлёт broadcast на все широковещательные адреса интерфейсов плюс `255.255.255.255` раз в
500 мс, слушает ответы 4 секунды, собирает `http://<ip-ответа>:<port>` и дедуплицирует. Стартовый экран — кнопка
«Найти мой сервер»; если найден ровно один, приложение подключается само, дальше как раньше: проверка `/healthz`,
запоминание адреса и автоматическая выгрузка каталога. Первый запуск открывает поиск сразу. Ручной ввод адреса
остался второстепенной кнопкой (нужен для HTTPS/VPS).

Версия 0.4.2 (`versionCode 6`). Проверки: Hub `pytest` — 1198 passed (новые `tests/test_discovery.py` — 4:
ответ на MAGIC, игнор чужих пакетов, ASCII-ответ, занятый порт), `ruff` чист. Не проверено: поиск на живом
телефоне и в сети, где роутер режет broadcast.

## 2026-11-28 — версия 0.4.1: библиотека сервера на телефоне

**Hub.** Новый `GET /api/library/bulk` (`app/api/library.py`, схемы `BulkTrackOut/BulkTracksOut`): страницы по
500 треков (до 2000 за запрос), только метаданные и `ref` в формате `nd:<song>` — тот же, что принимает
`/api/listen/stream`. Параметр `since` (id трека) отдаёт только новые строки, `total` — сколько всего.
Треки без `nd_song_id` пропускаются: их телефон всё равно не смог бы запросить.

**Android.** После успешного подключения к серверу запускается `CatalogSync` — выгрузка каталога в новую
таблицу `catalog` локальной базы (`OfflineStore`, версия схемы 3: ref, artist, title, album, album_id,
duration_s, year, track_no, synced_at). Одна страница за раз, пауза 250 мс, вставка одной транзакцией, в конце
прохода чистка строк, которых сервер больше не отдаёт. Живёт в фоновой службе `SyncService`
(`foregroundServiceType="dataSync"`, уведомление с прогрессом и кнопкой «Стоп»), гаснет сама, когда всё
выгружено. Локальный сервер получил `/api/state` (адрес сервера, размеры, прогресс), `/api/catalog?q=`
(поиск по каталогу, флаг `saved` и готовый `stream`-URL) и `/api/sync?action=start|stop`. Автономная страница —
две вкладки: «Скачанное» (файлы с телефона) и «Вся библиотека» (поиск по каталогу, проигрывание с сервера,
кнопка ↓ — сохранить на телефон).

Версия 0.4.1 (`versionCode 5`). Проверки: Hub `pytest` — 1194 passed (новые `tests/test_bulk_library.py` — 4:
список и ref, страницы и `since`, пропуск треков без `nd_song_id`, лимит размера страницы), `ruff` чист.
Не проверено: сборка и запуск APK на устройстве.

## 2026-11-28 — версия 0.4.0: сохранения в один .zip и автономный Android

**Сохранения `.zip` (ПК и телефон).** Новый модуль `hub/app/save.py`: экспорт собирает `manifest.json`,
`db/hub.sqlite3` (снимок через sqlite backup API), `db/navidrome.sqlite3` (последняя суточная копия — в ней
плейлисты и ♥), `config/config.yaml` и `library/index.json`; галочка «с музыкой» добавляет файлы библиотеки и
обложки. Импорт проверяет формат и защищён от zip-slip, читает загрузку потоком (лимит 32 ГБ), поддерживает
`mode=replace` (замена базы со снимком текущей и перезапуском) и `mode=merge` (избранное, дизлайки, история,
поисковые запросы — `INSERT OR IGNORE` по естественным ключам, текущая база остаётся). Пути в базе Hub
относительные (`artist/album/track.mp3`), поэтому переезд Windows → Android ничего не ломает; абсолютный
`library.music_root` из чужого `config.yaml` при импорте сбрасывается. API: `GET /api/system/save/export`,
`POST /api/system/save/preview`, `POST /api/system/save/import`; на экране «Резервные копии» — блок
«Сохранение в файл» (лёгкий/полный, режим импорта, выбор файла).

**Автономный Android.** `mobile/` получил второй режим: стартовый экран «Автономно на телефоне» / «Подключиться
к серверу». В автономном режиме `LocalServer` (ServerSocket на 127.0.0.1) отдаёт `offline.html` из assets, список
треков и файлы с Range; сеть не опрашивается вообще. `OfflineStore` (SQLite) хранит сохранённые треки,
`Downloader` кладёт файл и обложку в `filesDir/library` (не в кэш WebView) — качает тот же `/api/listen/stream`
под куками WebView. `OfflineService` — foreground-служба с уведомлением и `PARTIAL_WAKE_LOCK` только на время
воспроизведения (в простое её нет: 0% CPU). Мост `WibeMusicNative` (`saveTrack`, `setPlaying`, `exportSave`,
`importSave`, `isOffline`) плюс кнопка «Сохранить на телефон» в MiniPlayer (`web/src/lib/native.ts`).
`SavePort` пишет и читает архивы через Storage Access Framework потоком (ACTION_CREATE_DOCUMENT /
ACTION_OPEN_DOCUMENT), формат совпадает с `app/save.py`, поэтому архив с ПК разворачивается на телефоне.

Сборка: `scripts/build-android.ps1` собирает `WibeMusic-Android-<версия>.apk` из `VERSION`; CI под тегом
прикладывает к релизу оба имени. Версия поднята до 0.4.0 (`VERSION`, `hub/app/version.py`, `hub/pyproject.toml`,
`hub/uv.lock`, `web/package*.json`, `desktop/WibeMusic.iss`, `mobile/app/build.gradle.kts` — `versionCode 4`).

Проверки: Hub `pytest` — 1190 passed, 76 skipped (новые `test_save.py` — 13: экспорт лёгкий/полный, preview,
отказ чужих и битых архивов, zip-slip, импорт с музыкой и без, merge, сброс `music_root`); `ruff` по новым файлам
чист; `npm run build` и `tsc --noEmit` прошли. Не проверено: сборка APK (нет Android SDK на этой машине — только
CI), реальный запуск автономного режима и SAF-импорта на устройстве, импорт архива с ПК на телефон.

## 2026-11-28 — все источники включены, прокси на источник, Rutube и MusicBrainz, экран «Источники»

**Почему «hitmoz и YouTube отваливаются».** Живая проверка зеркал: `ru.hitmoz.org` молчит (8 с таймаута),
`ru.hitmox.net` отвечает 297 мс; `rus.hitmotop.com` и `hitmos.me` мертвы. Провайдер перебирал зеркала на каждой
проверке здоровья и платил таймаут мёртвого домена. Теперь у hitmoz/hitmos_fm/muzofond есть память о мёртвых
зеркалах (`_domain_down`, 30 минут): первое живое зеркало ставится первым в списке, остальные пропускаются.
`rus.hitmotop.com` убран из списка, добавлено `hitmos.fm` как резерв.

**Прокси на источник.** `ProviderCfg.proxy` (`providers.<name>.proxy` в config.yaml): маршрут только для этого
источника — YouTube через VPN, MP3-сайты напрямую. `net.provider_proxy(name)` учитывает его первым, затем общий
`.env` (`OUTBOUND_PROXY`/`OUTBOUND_PROXY_HOSTS`) и выбор приложения. `make_client(proxy=…)` форсирует маршрут для
клиента; все провайдеры и yt-dlp (включая клиент поиска YouTube Music и клиент медиа) создают клиентов через него,
поэтому изменение применяется без перезапуска (клиенты пересоздаются).

**Новые источники.** `muzofond` (был в прошлом обновлении) и новый `rutube`: открытый JSON API
`/api/search/video/` (id, title, duration, video_url, thumbnail), файл забирает yt-dlp, звук извлекается
ffmpeg-ом при скачивании (`format_spec = worst[acodec!=none]`, `streams = False`). Фильтры: эфиры, удалённые,
клипы длиннее `rutube.max_duration_s`, «реакции/разборы» (общий `is_noise`). Включены также ранее спавшие:
`soundcloud` и `yt_reupload` (убраны из `sources.blocked`), `hitmos_fm` (в очереди), `soulseek` (как раньше —
по `.env`), каталог `musicbrainz`.

**MusicBrainz в пайплайне.** `MusicBrainzClient.get_recording()` + `mb:` ref: если Deezer ничего не нашёл (или
не ответил), `/api/search` добирает треки от MB; такой трек слушается и скачивается — `listen._resolve_musicbrainz`
строит `TrackQuery` из метаданных и ищет файл обычными источниками (при расхождении длительности повторяет поиск
без неё), `expand_batch` принимает `mb:` в `track_refs`. Включается `catalog.musicbrainz: true`.

**Скорость поиска.** `sources.parallel: true` (по умолчанию) — `search_in_order()` запускает поиск по всем
источникам сразу, а ответы отдаёт в порядке приоритета: время поиска равно максимуму из бюджетов, а не их сумме.
Бюджеты ужесточены до 3–5 с для HTML-парсеров (`providers.hitmoz/muzofond/hitmos_fm: 4`, `rutube: 5`),
yt-dlp остаётся 20 с (извлечение ссылки само по себе медленное).

**Экран «Источники»** (`/api/net/sources` + `SourcesCard` на странице «Сеть и ускорение»): список всех источников
звука и каталогов, включение/выключение, порядок стрелками, прокси на источник, статус «не отвечает» с остатком
времени и кнопка «Сбросить статус» (`svc.clear_down()` + `clear_miss()`). Настройки пишутся в `config.yaml` и
применяются сразу; если файл только для чтения (Docker), выбор живёт до перезапуска — об этом говорит тост.

Проверки: Hub `pytest` — 1176 passed, 76 skipped (новые `test_rutube.py` — 5, `test_sources_mb.py` — 12);
`ruff` по изменённым файлам чист; `npm run build` + `tsc --noEmit` прошли, `hub/app/static` пересобран.
Живой прогон: `hitmoz` → зеркало `ru.hitmox.net`, 3 кандидата; `hitmos.fm` — 3; `muzofond` — 5 и поток 206;
`rutube` — 2 кандидата и настоящее скачивание: 6,8 МБ mp4 → 3,7 МБ m4a после извлечения звука ffmpeg-ом
(нашлась и исправлена ошибка: `media_url` родителя подставлял YouTube-адрес, теперь Rutube отдаёт свою страницу).
Не проверено: прокси-маршрут через настоящий SOCKS5, экран «Источники» в браузере на телефоне.

## 2026-11-28 — автономный VPS, Android без домашнего ПК, отказоустойчивый поиск

**VPS.** Добавлен минимальный стек `deploy/docker-compose.yml`: `caddy` + `hub` + `navidrome` + `youtube-pot`,
с `mem_limit` на каждый сервис (192m/1g/512m/256m). Порт наружу публикует только Caddy (80/443/udp), hub и
navidrome — `expose` внутри compose-сети. `embedder` (ML-векторы), `tunnel` и `slskd` в этом стеке отсутствуют
(slskd включается профилем `soulseek`). `deploy/Caddyfile` — автоматический HTTPS (Let's Encrypt), HTTP/3,
`flush_interval -1` для потокового аудио и SSE, HSTS/nosniff/Referrer-Policy, `request_body max_size 700MB`.
`deploy/bootstrap.sh` — установка Docker, swap 2 ГБ, ufw, каталоги, генерация `ND_PASSWORDENCRYPTIONKEY` и
`HUB_SECRET_KEY` (openssl, без Python на сервере), сборка стека; повторный запуск ничего не перезаписывает.
`deploy/config.vps.yaml` — бюджеты под 1–2 ГБ RAM: `jobs.workers: 2`, `ytdlp.max_parallel: 1`, порядок
источников с YouTube Music первым. Инструкция: `docs/DEPLOY-VPS.md` (установка, `.env`, проверки, бэкапы,
разбор проблем), в README — раздел со ссылкой.

**Android.** `MainActivity.kt` переписан: адрес сервера нормализуется (голый домен → `https://`), проверяется
запросом `/healthz` в фоне до сохранения (опечатка видна сразу), последние 4 сервера — в списке «Недавние»,
сверху полоса с текущим сервером и кнопкой «Сменить». Ошибка сети на главной странице возвращает экран выбора
с подставленным адресом (раньше была тупиковая заглушка). «Назад» — через `OnBackPressedCallback`, листает
историю WebView. Версия 0.2.0 (`versionCode 2`), добавлена зависимость `androidx.activity:activity-ktx`.

**PWA.** `web/public/sw.js`: кэш обложек `/api/library/albums/*/cover` и `/api/uploads/*/cover` (cache-first,
LRU 60 МБ), `/vibe/*` и `/icons/*` — cache-first; оболочка отдаётся из кэша через 2.5 с, если сеть медленная
(раньше ждала ответа целиком). `/api/*` JSON по-прежнему не кэшируется. Hub отдаёт прослушанный файл с
`Cache-Control: private, max-age=600` (`api/listen.py`), превью — по-прежнему `no-store`: повторное включение
знакомого трека не тянет мегабайты заново. `mobile/README.md` — вход в внешний домен, сборка APK локально
(JDK 17 + SDK 34 + Gradle 8.9, keystore) и через GitHub Actions.

**Поиск.** Новый провайдер `hub/app/providers/muzofond.py` (muzofond.fm, зеркало muzofond.org): серверный HTML,
`ul.songsListen > li.item[data-id]`, файл — по CDN-ссылке `data-url` (base64-обёртка над прямым MP3, Range 206,
`audio/mpeg`). Домены проверяются по очереди и кэшируются на 10 минут. Живой прогон: поиск «КИНО — Группа крови»
дал 5 кандидатов, поток отдал 206. Устойчивость: `providers.<name>.search_timeout_s` и `miss_cache_s` в
`config.yaml`; `search_provider` оборачивает поиск в `asyncio.wait_for`, помечает упавший источник
(`svc.mark_down`, ошибки 403/429/5xx/DNS/таймаут) и запоминает «нет результата» на `miss_cache_s`, чтобы
повторное нажатие не платило те же секунды; `sources.search_budget_s` ограничивает общий бюджет скачивания и
уходит к найденному вместо ожидания. В `/api/system/health` добавлены `muzofond_domain`/`hitmos_fm_domain`
рядом с `hitmoz_domain`. `muzofond` вписан в порядок источников `sources.ru/default` в коде и в
`config.example.yaml`; домены-зеркала правятся в `config.yaml` без пересборки.

Проверки: Hub `pytest` — 1159 passed, 76 skipped (новые `test_muzofond.py` — 8, `test_provider_fallback.py` — 8,
плюс кэш-заголовок в `test_listen.py`); `ruff` по изменённым файлам чист (в остальных `app/` — 13 прежних
замечаний вне этой работы); `npm run build` прошёл, `hub/app/static` пересобран с новым `sw.js`;
`docker compose -f deploy/docker-compose.yml config` разбирается, `AppConfig.model_validate` принимает оба
конфига. Не проверено: сборка APK (нет Android SDK локально — только CI), реальный деплой на VPS и выдача
сертификата Caddy, поведение в браузере на телефоне.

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
