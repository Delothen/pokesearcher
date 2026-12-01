#!/usr/bin/env bash
# Runs on the VM after every push, from the freshly synced copy of the repo.
# It runs as your own user and uses sudo for the steps that need root.
#
#   /opt/pokesearcher/app      code (owned by root)
#   /opt/pokesearcher/venv     virtualenv (owned by root)
#   /var/lib/pokesearcher      database and static files (owned by the service user)
#   /etc/pokesearcher/env      secret key + site hostname (readable by root only)
#
# The frontend is built in CI (GitHub Actions has Node.js); the tar that
# arrives here already contains the built bundle in backend/pokedex/static/dist.
# The VM itself only needs Python.
set -euo pipefail

SERVICE=pokesearcher
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
PREFIX="/opt/$SERVICE"
APP_SRC="$SRC_DIR/backend"

# The unprivileged account the app runs as.
if ! id -u "$SERVICE" >/dev/null 2>&1; then
    sudo useradd --system --user-group --no-create-home \
        --home-dir "/var/lib/$SERVICE" --shell /usr/sbin/nologin "$SERVICE"
fi

sudo mkdir -p "$PREFIX/app"
sudo rsync -a --delete --chown=root:root --chmod=a+rX,go-w "$APP_SRC/" "$PREFIX/app/"

if ! sudo test -x "$PREFIX/venv/bin/python"; then
    python3 -c 'import ensurepip' 2>/dev/null || sudo apt-get install -y python3-venv
    sudo python3 -m venv "$PREFIX/venv"
fi
sudo "$PREFIX/venv/bin/pip" install --quiet --disable-pip-version-check -r "$PREFIX/app/requirements.txt"

# Generated once on the VM; never leaves it.
if ! sudo test -s "/etc/$SERVICE/env"; then
    sudo mkdir -p "/etc/$SERVICE"
    sudo sh -c "umask 077 && python3 -c 'import secrets; print(\"SECRET_KEY=\" + secrets.token_urlsafe(50))' > /etc/$SERVICE/env"
fi

# The site's hostname arrives in site_host (written by the workflow from the
# SITE_HOST secret). It goes into the same root-only env file as the key.
SITE_HOST=""
[ -s "$SRC_DIR/site_host" ] && SITE_HOST="$(tr -d '[:space:]' < "$SRC_DIR/site_host")"
if [ -n "$SITE_HOST" ]; then
    sudo sed -i '/^ALLOWED_HOSTS=/d;/^CSRF_TRUSTED_ORIGINS=/d' "/etc/$SERVICE/env"
    printf 'ALLOWED_HOSTS=%s\nCSRF_TRUSTED_ORIGINS=https://%s\n' "$SITE_HOST" "$SITE_HOST" \
        | sudo tee -a "/etc/$SERVICE/env" >/dev/null
elif ! sudo grep -q '^ALLOWED_HOSTS=' "/etc/$SERVICE/env"; then
    echo "ERROR: the site URL has not been set." >&2
    echo "Add a SITE_HOST secret (your site's hostname) in the GitHub repo's" >&2
    echo "Settings > Secrets and variables > Actions, then re-run the deploy." >&2
    exit 1
fi

# Migrations and collectstatic run as part of the service start (see the unit).
sudo install -m 644 "$SRC_DIR/deploy/$SERVICE.service" "/etc/systemd/system/$SERVICE.service"
sudo install -m 644 "$SRC_DIR/deploy/$SERVICE-refresh.service" "/etc/systemd/system/$SERVICE-refresh.service"
sudo install -m 644 "$SRC_DIR/deploy/$SERVICE-refresh.timer" "/etc/systemd/system/$SERVICE-refresh.timer"
sudo systemctl daemon-reload
sudo systemctl enable --quiet "$SERVICE"
# Daily refresh of the name lists from PokeAPI (manage.py refresh_data).
sudo systemctl enable --quiet --now "$SERVICE-refresh.timer"
if ! sudo systemctl restart "$SERVICE" || ! { sleep 2; systemctl is-active --quiet "$SERVICE"; }; then
    echo "ERROR: $SERVICE failed to start. Recent log:" >&2
    sudo journalctl -u "$SERVICE" -n 40 --no-pager >&2
    exit 1
fi

echo "Deployed: $SERVICE is running."
