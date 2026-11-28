# WibeMusic на своём VPS (Ubuntu/Debian)

Сервер сам хостит музыку, поиск и веб-интерфейс: домашний ПК не нужен, доступ откуда угодно по HTTPS.
Стек минимальный — `caddy`, `hub`, `navidrome`, `youtube-pot`. Тяжёлые необязательные сервисы выключены.

| сервис | RAM (idle) | зачем |
|---|---|---|
| caddy | ~25 МБ | HTTPS (Let's Encrypt сам), HTTP/2/3, прокси на hub |
| navidrome | ~120 МБ | библиотека, воспроизведение, сканы |
| hub | ~200–400 МБ | поиск, скачивание, PWA, API |
| youtube-pot | ~80 МБ | PO-токены для yt-dlp (YouTube Music) |

**Чего в этом стеке нет:**

* `embedder` (ML-векторы для миксов, 3–4 ГБ RAM + NVIDIA GPU) — миксы строятся по метаданным и истории;
* `tunnel` (обратный SSH-туннель) — он нужен только когда приложение крутится на домашнем ПК;
* `slskd` (Soulseek) — включается профилем `soulseek`, если нужен lossless.

## 1. Что нужно до начала

* VPS: **2 ГБ RAM / 2 vCPU** комфортно, **1 ГБ + swap** работает (скрипт добавит 2 ГБ swap);
  диск — под музыку, 10 ГБ минимум.
* Домен: A-запись `music.example.com` → IP сервера. HTTPS Caddy получит сам, но только когда DNS уже смотрит
  на VPS. Порт 80 и 443 должны быть открыты (иначе Let's Encrypt не выдаст сертификат).
* Ubuntu 22.04/24.04 или Debian 12, root или sudo.

## 2. Установка в три команды

```bash
git clone https://github.com/dengarIicdk/WibeMusic.git /opt/wibemusic
cd /opt/wibemusic
bash deploy/bootstrap.sh music.example.com /srv/wibemusic
```

Скрипт ставит Docker (если его нет), добавляет swap, открывает 80/443 в ufw, создаёт `/srv/wibemusic/{library,...}`,
генерирует `.env` с ключами (`ND_PASSWORDENCRYPTIONKEY`, `HUB_SECRET_KEY`), копирует `deploy/config.vps.yaml`
в `config.yaml` и собирает стек. Первая сборка — 5–10 минут (в ней собирается веб-интерфейс и Python-окружение).

Если `.env` уже существует, скрипт его **не перезаписывает** — только докладывает `.env`/`config.yaml`, если их нет.

## 3. Ручная установка (если не хотите скрипт)

```bash
curl -fsSL https://get.docker.com | sh
mkdir -p /srv/wibemusic/{library,staging,.trash,.backups/navidrome}
git clone https://github.com/dengarIicdk/WibeMusic.git /opt/wibemusic && cd /opt/wibemusic
cp deploy/env.vps.example .env
cp deploy/config.vps.yaml config.yaml
openssl rand -hex 32                       # → ND_PASSWORDENCRYPTIONKEY
openssl rand -base64 32 | tr '+/' '-_'     # → HUB_SECRET_KEY
nano .env                                  # DOMAIN, ACME_EMAIL, ключи, NAVIDROME_ADMIN_PASSWORD, OWNER_EMAIL
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
```

### Минимум в `.env`

| переменная | что это |
|---|---|
| `DOMAIN` | домен без `https://`, например `music.example.com` |
| `ACME_EMAIL` | почта для Let's Encrypt (можно пустой) |
| `MUSIC_ROOT` | каталог музыки на сервере, `library/` внутри него |
| `PUBLIC_HUB_URL` | `https://<DOMAIN>` — по нему строятся ссылки, QR «С телефона», CORS |
| `ND_PASSWORDENCRYPTIONKEY` | случайная строка; **после первого запуска не менять** |
| `HUB_SECRET_KEY` | Fernet-ключ: сессии, шифрование токенов источников |
| `NAVIDROME_ADMIN_PASSWORD` | пароль администратора библиотеки |
| `TIMEZONE` | часовой пояс (миксы, отчёты) |
| `HUB_MEM_LIMIT` | лимит памяти hub: `1g` на 2 ГБ VPS, `700m` на 1 ГБ |

Необязательное: `LLM_API_KEY` (ассистент), `LASTFM_API_KEY` (микс дня), `SMTP_*` (регистрация по почте),
`GOOGLE_CLIENT_ID` (вход через Google), `SLSKD_*` + `COMPOSE_PROFILES=soulseek` (Soulseek).

### Soulseek на VPS (по желанию)

`slskd` в idle ест ~40 МБ и не грузит CPU: на слабом VPS он живёт нормально. Включение:

```bash
# .env
SLSKD_API_KEY=$(openssl rand -hex 24)
SLSKD_SLSK_USERNAME=ваш-логин
SLSKD_SLSK_PASSWORD=ваш-пароль
COMPOSE_PROFILES=soulseek

docker compose -f deploy/docker-compose.yml --env-file .env up -d
```

Бюджеты (поиск 4 с, передача 90 с, 2 параллельные передачи) уже заданы в `deploy/config.vps.yaml`.
Soulseek — источник lossless для скачивания в библиотеку: в очереди скачивания он спрашивается первым,
а при прослушивании не используется (очередь у пира идёт секундами-минутами).

## 4. Конфигурация под слабое железо

`config.yaml` (из `deploy/config.vps.yaml`) уже настроен на VPS:

* `jobs.workers: 2` — две задачи скачивания одновременно;
* `ytdlp.max_parallel: 1`, `sleep_requests_s: 0.5` — спокойный темп, YouTube не блокирует;
* `providers.<name>.search_timeout_s` — бюджет каждого источника (`ytdlp` 25 с, HTML-парсеры 5 с);
* `sources.search_budget_s: 35` — общий лимит на трек: медленный сайт очередь не держит;
* `sources.default/ru: [ytdlp, ...]` — YouTube Music первым: у него нет проблем с зеркалами.

Правки `config.yaml` применяются командой `docker compose -f deploy/docker-compose.yml restart hub`
(пересборка не нужна). Домены-зеркала парсеров (`hitmoz.domains`, `muzofond.domains`, `hitmos_fm.domains`) —
тоже здесь: если сайт переехал, допишите новый домен и перезапустите hub.

Лимиты памяти и порты — в `deploy/docker-compose.yml` (`mem_limit`), править там же.

## 5. Первый вход и музыка

1. `https://<DOMAIN>` — экран входа. Первый зарегистрированный пользователь становится администратором
   (либо заявка на доступ приходит на `OWNER_EMAIL`).
2. Положите музыку в `/srv/wibemusic/library/<Исполнитель>/<Альбом>/…` — Navidrome читает её при каждом
   скане (раз в 6 часов), а вручную запустить скан можно в приложении: «Ещё» → «Хранилище» → «Пересканировать».
3. Дальше всё как обычно: поиск, скачивание, «Моя волна». Уже скачанные файлы лежат в `library/`
   и читаются Navidrome напрямую — поиск нужен только для нового.

## 6. Проверка, что всё живо

```bash
curl -fsS https://<DOMAIN>/healthz                     # {"status":"ok"...}
docker compose -f deploy/docker-compose.yml ps          # все сервисы healthy
docker compose -f deploy/docker-compose.yml logs -f hub # ошибки источников, таймауты
docker stats --no-stream                               # сколько реально ест RAM
```

В приложении: «Ещё» → «О приложении» → «Диагностика» — покажет версию, пути и какое зеркало парсера сейчас живое
(`hitmoz_domain`, `muzofond_domain`, `hitmos_fm_domain`).

## 7. Обновление и бэкап

```bash
cd /opt/wibemusic && git pull
docker compose -f deploy/docker-compose.yml up -d --build
```

* Бэкапы баз Navidrome и Hub: `MUSIC_ROOT/.backups/` (расписание в `config.yaml`, `library.backup_hour`),
  в приложении — «Резервные копии» → «Создать копию сейчас».
* Сертификаты Let's Encrypt — в томе `caddy-data`; не удаляйте его, иначе упрётесь в лимиты ACME.
* Восстановление на новом сервере: скопируйте `library/` и `.backups/`, затем повторите шаги 2–3.

## 8. Частые проблемы

**Сертификат не выдаётся.** DNS ещё не указывает на VPS, или закрыт 80. Проверьте `curl -I http://<DOMAIN>`
и `docker compose logs caddy | grep -i acme`.

**OOM, hub перезапускается.** `docker stats` покажет фактическое потребление; увеличьте `HUB_MEM_LIMIT`
или swap. Пересоберите без `embedder` — его в этом стеке нет по умолчанию.

**Поиск пустой / таймауты.** Часть сайтов из РФ недоступна с зарубежного VPS (и наоборот). Смотрите
`logs -f hub`: если у источника стабильные таймауты, он ушёл в конец очереди на 10 минут — это ожидаемо.
Для РФ-источников укажите прокси в `config.yaml` (`net.proxy`) или в приложении «Ещё» → «Сеть».

**YouTube просит «подтвердите, что вы не робот».** Проверьте, что `youtube-pot` healthy, и при необходимости
положите cookies в `MUSIC_ROOT/.youtube-cookies.txt`, указав `YTDLP_COOKIES_FILE` в `.env` (см. README).

**Хочется веб-интерфейс Navidrome наружу.** Он не публикуется намеренно: плеер ходит через Hub. Если нужно,
добавьте в `deploy/Caddyfile` отдельный блок с `handle_path /navidrome/*`, включите `ND_BASEURL=/navidrome`
в compose **и** поменяйте `NAVIDROME_URL` у hub на `http://navidrome:4533/navidrome` — иначе API hub сломается.

## 9. Что дальше

* Android-клиент: он подключается к тому же `https://<DOMAIN>` — см. [mobile/README.md](../mobile/README.md).
* PWA: тот же адрес открывается в браузере телефона, «Добавить на главный экран» — установка без APK.
