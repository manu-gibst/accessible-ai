#!/usr/bin/env bash
# Install or update the hosted app on this server. Run as root after unpacking the code
# into /opt/accessible-ai. Safe to run again. It does not start, stop or enable anything.
set -euo pipefail
APP=/opt/accessible-ai
DATA=/var/lib/accessible-ai

[ "$(id -u)" = 0 ] || { echo "Run as root." >&2; exit 1; }
[ -f "$APP/pyproject.toml" ] || { echo "Unpack the code into $APP first." >&2; exit 1; }

id accessible-ai >/dev/null 2>&1 ||
  useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin accessible-ai
install -d -o accessible-ai -g accessible-ai -m 0700 "$DATA"
install -d -o root -g root -m 0755 /etc/accessible-ai /var/lib/accessible-ai-health
[ -f /etc/accessible-ai/env ] ||
  install -o root -g root -m 0600 "$APP/deploy/contabo/env.example" /etc/accessible-ai/env

python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install --quiet --upgrade pip
"$APP/.venv/bin/pip" install --quiet "$APP"
(cd "$APP/deploy/contabo/whatsapp" &&
  PUPPETEER_CACHE_DIR="$APP/.cache/puppeteer" npm ci --omit=dev --no-audit --no-fund)

chown -R root:root "$APP"
chmod -R a+rX "$APP"
install -m 0644 "$APP/deploy/contabo/accessible-ai.service" \
  "$APP/deploy/contabo/accessible-ai-health.service" \
  "$APP/deploy/contabo/accessible-ai-health.timer" /etc/systemd/system/
systemctl daemon-reload
echo "Installed. Fill in /etc/accessible-ai/env, then:"
echo "  systemctl enable --now accessible-ai accessible-ai-health.timer"
