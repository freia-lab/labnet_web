#!/usr/bin/env bash
# deploy.sh — pull latest changes and restart labnet_web on freia-ub3
set -euo pipefail

LABNET_WEB_DIR="$HOME/labnet_web"
OPT_LABNET_DIR="/opt/labnet"
SERVICE="labnet_web.service"
DB_SRC="/var/lib/labnet/labnet.db"
DB_DST="$LABNET_WEB_DIR/labnet.db"

echo "=== Pulling labnet_web ==="
git -C "$LABNET_WEB_DIR" pull || { echo "ERROR: git pull failed in $LABNET_WEB_DIR"; exit 1; }

echo ""
echo "=== Pulling /opt/labnet ==="
git -C "$OPT_LABNET_DIR" pull || { echo "ERROR: git pull failed in $OPT_LABNET_DIR"; exit 1; }

echo ""
read -r -p "Copy new labnet.db from $DB_SRC? [y/N] " answer
if [[ "${answer,,}" == "y" ]]; then
    echo "=== Copying labnet.db ==="
    cp "$DB_SRC" "$DB_DST"
    echo "Copied $DB_SRC → $DB_DST"

    echo ""
    echo "=== Committing and pushing labnet.db ==="
    git -C "$LABNET_WEB_DIR" add labnet.db
    git -C "$LABNET_WEB_DIR" commit -m "Update labnet.db from $DB_SRC ($(date '+%Y-%m-%d %H:%M'))"
    git -C "$LABNET_WEB_DIR" push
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
