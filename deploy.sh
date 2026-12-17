#!/usr/bin/env bash
# deploy.sh — pull latest changes and sync app files to /opt/labnet
set -euo pipefail

LABNET_WEB_DIR="$HOME/labnet_web"
DEPLOY_DIR="/opt/labnet"
SERVICE="labnet_web.service"

echo "=== Pulling latest changes ==="
git -C "$LABNET_WEB_DIR" pull || { echo "ERROR: git pull failed"; exit 1; }

echo ""
echo "=== Syncing app files to $DEPLOY_DIR ==="
rsync -av "$LABNET_WEB_DIR/app.py" "$LABNET_WEB_DIR/requirements.txt" "$DEPLOY_DIR/"
rsync -av --delete "$LABNET_WEB_DIR/templates/" "$DEPLOY_DIR/templates/"

# Sync static/ if it exists
if [ -d "$LABNET_WEB_DIR/static" ]; then
    rsync -av --delete "$LABNET_WEB_DIR/static/" "$DEPLOY_DIR/static/"
fi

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
