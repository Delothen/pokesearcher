#!/usr/bin/env bash
# Run a manage.py command on the production server as the pokesearcher
# account, with the same settings as the running service, e.g.
#
#   /opt/pokesearcher/app/deploy/manage.sh createsuperuser
set -euo pipefail

SERVICE=pokesearcher

# The settings from the installed service file, plus every line of the env
# file (secret key, allowed hosts, ...).
read -ra settings <<< "$(systemctl show "$SERVICE" --property=Environment --value)"
mapfile -t env_lines < <(sudo cat "/etc/$SERVICE/env")
settings+=("${env_lines[@]}")

cd "/opt/$SERVICE/app"
exec sudo -u "$SERVICE" env "${settings[@]}" "/opt/$SERVICE/venv/bin/python" manage.py "$@"
