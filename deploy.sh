#!/usr/bin/env bash
# deploy.sh — pull latest changes and restart labnet_web on freia-ub3
set -euo pipefail

LABNET_WEB_DIR="$HOME/labnet_web"
OPT_LABNET_DIR="/opt/labnet"
SERVICE="labnet_web.service"

echo "=== Pulling labnet_web ==="
git -C "$LABNET_WEB_DIR" pull || { echo "ERROR: git pull failed in $LABNET_WEB_DIR"; exit 1; }

echo ""
echo "=== Pulling /opt/labnet ==="
git -C "$OPT_LABNET_DIR" pull || { echo "ERROR: git pull failed in $OPT_LABNET_DIR"; exit 1; }

echo ""
read -r -p "Restart $SERVICE? [y/N] " answer
if [[ "${answer,,}" == "y" ]]; then
    echo "=== Restarting $SERVICE ==="
    sudo systemctl restart "$SERVICE"

    echo ""
    echo "=== Service status ==="
    systemctl status "$SERVICE" --no-pager
else
    echo "Skipped restart."
fi
