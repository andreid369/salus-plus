#!/usr/bin/env bash
# Try Salus Plus without a thermostat: simulated Salus cloud + fake weather + random demo data.
# Needs Python 3.12+ and `pip install -r requirements.txt`. Opens on http://127.0.0.1:9101
# Login: demo@example.com / demo-password-123
set -euo pipefail
cd "$(dirname "$0")/.."
DEMO_DIR="${DEMO_DIR:-/tmp/salus-plus-demo}"
pkill -f "uvicorn (tests.mock_salus|demo.demo_meteo|tests.mock_telegram|app.main)" 2>/dev/null || true
sleep 1
rm -rf "$DEMO_DIR"; mkdir -p "$DEMO_DIR"

export APP_USER=demo@example.com
export APP_PASSWORD_HASH="$(DEMO_PW=demo-password-123 python3 -c 'import os;from app.secrets_util import hash_password;print(hash_password(os.environ["DEMO_PW"]))')"
export SALUS_USER=user@example.com SALUS_PASS=salus-real-pw          # accepted by the simulated cloud only
export SECRET_KEY=demo-only-secret-key-do-not-use-in-production-0123456789
export SALUS_BASE=http://127.0.0.1:9100
export OPEN_METEO_URL=http://127.0.0.1:9102/v1/forecast ARCHIVE_URL=http://127.0.0.1:9102/v1/archive GEOCODING_URL=http://127.0.0.1:9102/v1/search
export DB_PATH="$DEMO_DIR/demo.db" POLL_SECONDS=20 TZ=Europe/Berlin
export TELEGRAM_TOKEN=TESTTOKEN TELEGRAM_API=http://127.0.0.1:9103 TG_GRACE_SECONDS=1

(uvicorn tests.mock_salus:app --port 9100 >"$DEMO_DIR/salus.log" 2>&1 &)
(uvicorn demo.demo_meteo:app --port 9102 >"$DEMO_DIR/meteo.log" 2>&1 &)
(uvicorn tests.mock_telegram:app --port 9103 >"$DEMO_DIR/tg.log" 2>&1 &)
sleep 2
(uvicorn app.main:app --port 9101 >"$DEMO_DIR/app.log" 2>&1 &)
python3 -m demo.seed_demo "$DB_PATH"
pkill -f "uvicorn app.main" || true; sleep 1          # restart so the app picks up the seeded names/settings
(uvicorn app.main:app --port 9101 >>"$DEMO_DIR/app.log" 2>&1 &)
sleep 4
echo "Demo running: http://127.0.0.1:9101  (demo@example.com / demo-password-123)"
echo "Stop it with: pkill -f 'uvicorn (tests.mock_salus|demo.demo_meteo|tests.mock_telegram|app.main)'"
