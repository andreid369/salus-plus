#!/usr/bin/env bash
# Creates the secret files with 600 permissions. Run once, from the project folder.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p secrets data
chmod 700 secrets

read -r -p "Salus account email: " u
read -r -s -p "Salus account password (only ever sent to Salus): " p; echo
printf '%s' "$u" > secrets/salus_user
printf '%s' "$p" > secrets/salus_pass
unset p

echo "Choose a NEW password for the dashboard (different from your Salus one):"
python3 -m app.hashpw > secrets/app_password_hash
head -c 48 /dev/urandom | base64 | tr -d '\n' > secrets/secret_key

# Telegram bot (optional): leave empty to enable it later
read -r -s -p "Telegram bot token from @BotFather (Enter = no bot): " tgt; echo
printf '%s' "$tgt" > secrets/telegram_token
unset tgt

chmod 600 secrets/*
echo "Done. Now run: docker compose up -d --build"
