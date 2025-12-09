#!/bin/bash
# Deploy fixed bridge.py to stallion-2 and restart service

set -euo pipefail

SERVICE="websocket-bridge"
TARGET="/opt/websocket-bridge/bridge/bridge.py"

red() { echo -e "\033[31m$*\033[0m"; }
green() { echo -e "\033[32m$*\033[0m"; }
yellow() { echo -e "\033[33m$*\033[0m"; }

req_root() {
  if [[ $EUID -ne 0 ]]; then
    red "Please run as root: sudo bash $0"
    exit 1
  fi
}

backup_and_deploy() {
  if [[ ! -f "$TARGET" ]]; then
    red "Target not found: $TARGET"
    exit 1
  fi
  
  # Backup
  cp "$TARGET" "${TARGET}.bak.$(date +%Y%m%d-%H%M%S)"
  
  # Deploy fixed bridge.py
  cp /tmp/bridge-fix/bridge.py.fixed "$TARGET"
  
  green "Deployed fixed bridge.py to $TARGET"
}

restart_service() {
  systemctl restart "$SERVICE"
  sleep 2
  systemctl status "$SERVICE" --no-pager || true
}

verify() {
  ss -tulpn | grep ":8765" || red "Port 8765 not listening"
}

main() {
  req_root
  backup_and_deploy
  restart_service
  verify
  green "Done! Check logs: journalctl -u $SERVICE -n 50 --no-pager"
}

main "$@"
