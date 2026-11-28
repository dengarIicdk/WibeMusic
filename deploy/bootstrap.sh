#!/bin/bash
# Первичная установка WibeMusic на чистый Ubuntu/Debian VPS. Запуск от root из корня репозитория:
#   bash deploy/bootstrap.sh <домен> [путь к музыке]
# Скрипт идемпотентен: повторный запуск не перезаписывает .env и config.yaml.
set -euo pipefail

DOMAIN=${1:?usage: bootstrap.sh <domain> [music root]}
MUSIC_ROOT=${2:-/srv/wibemusic}
REPO_DIR=${REPO_DIR:-/opt/wibemusic}
SRC_DIR=$(cd "$(dirname "$0")/.." && pwd)

say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }

say "Docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
  systemctl enable --now docker
fi
docker compose version >/dev/null || { echo "нужен плагин docker compose v2"; exit 1; }

say "Swap (hub работает и собирается без embedder в 1-2 ГБ RAM)"
if ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

say "Firewall (ufw, если установлен)"
if command -v ufw >/dev/null 2>&1; then
  ufw allow 22/tcp >/dev/null 2>&1 || true
  ufw allow 80/tcp >/dev/null 2>&1 || true
  ufw allow 443/tcp >/dev/null 2>&1 || true
  ufw allow 443/udp >/dev/null 2>&1 || true
  ufw --force enable >/dev/null 2>&1 || true
  ufw status | head -12
fi

say "Код в $REPO_DIR"
if [ -d "$REPO_DIR/.git" ]; then
  git -C "$REPO_DIR" pull --ff-only
elif [ "$(readlink -f "$REPO_DIR")" = "$(readlink -f "$SRC_DIR")" ]; then
  echo "работаем прямо из $SRC_DIR"
else
  mkdir -p "$REPO_DIR"
  cp -a "$SRC_DIR/." "$REPO_DIR/"
fi

say "Каталоги музыки в $MUSIC_ROOT"
mkdir -p "$MUSIC_ROOT/library" "$MUSIC_ROOT/staging" "$MUSIC_ROOT/.trash" "$MUSIC_ROOT/.backups/navidrome"

cd "$REPO_DIR"
say ".env"
if [ ! -f .env ]; then
  cp deploy/env.vps.example .env
  sed -i "s|^DOMAIN=.*|DOMAIN=$DOMAIN|" .env
  sed -i "s|^MUSIC_ROOT=.*|MUSIC_ROOT=$MUSIC_ROOT|" .env
  sed -i "s|^PUBLIC_HUB_URL=.*|PUBLIC_HUB_URL=https://$DOMAIN|" .env
  # Navidrome шифрует пароли этой строкой — после первого запуска её не меняют
  sed -i "s|^ND_PASSWORDENCRYPTIONKEY=.*|ND_PASSWORDENCRYPTIONKEY=$(openssl rand -hex 32)|" .env
  # Fernet-ключ: 32 случайных байта в urlsafe-base64
  sed -i "s|^HUB_SECRET_KEY=.*|HUB_SECRET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" .env
  echo "Создан .env — проверьте ACME_EMAIL, NAVIDROME_ADMIN_PASSWORD, OWNER_EMAIL (nano .env)."
else
  echo ".env уже есть: не перезаписываю."
fi

say "config.yaml"
[ -f config.yaml ] || cp deploy/config.vps.yaml config.yaml

if [ -z "${SKIP_UP:-}" ]; then
  say "Сборка и запуск (первая сборка 5–10 минут)"
  docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
  docker compose -f deploy/docker-compose.yml --env-file .env ps
fi

say "Готово"
cat <<EOF
Адрес:     https://$DOMAIN
Проверка:  curl -fsS https://$DOMAIN/healthz
Логи:      docker compose -f deploy/docker-compose.yml logs -f hub
Обновить:  git pull && docker compose -f deploy/docker-compose.yml up -d --build
EOF
