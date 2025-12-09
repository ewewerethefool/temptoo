#!/bin/bash
# Patch the installed bridge.py on stallion-2 to fix websockets imports and handler API
# - Ensures imports: WebSocketServerProtocol + serve; ConnectionClosed
# - Ensures handler signature: (self, websocket) only
# - Restarts service and verifies port 8765

set -euo pipefail

SERVICE="websocket-bridge"
TARGET_BRIDGE_PY="/opt/websocket-bridge/bridge/bridge.py"
PORT=8765

red() { echo -e "\033[31m$*\033[0m"; }
green() { echo -e "\033[32m$*\033[0m"; }
yellow() { echo -e "\033[33m$*\033[0m"; }

req_root() {
  if [[ $EUID -ne 0 ]]; then
    red "Please run as root: sudo bash $0"
    exit 1
  fi
}

backup_file() {
  local f="$1"
  if [[ -f "$f" ]]; then
    cp "$f" "${f}.bak.$(date +%Y%m%d-%H%M%S)"
  fi
}

patch_bridge_py() {
  if [[ ! -f "$TARGET_BRIDGE_PY" ]]; then
    red "bridge.py not found at $TARGET_BRIDGE_PY"
    exit 1
  fi
  backup_file "$TARGET_BRIDGE_PY"

  # Fix incorrect import lines (robust patterns)
  sed -i "s/^\s*from\s\+server\s\+import\s\+WebSocketServerProtocol\(,\s*serve\)\?\s*$/from websockets.server import WebSocketServerProtocol, serve/g" "$TARGET_BRIDGE_PY"
  sed -i "s/^\s*from\s\+websockets\.server\s\+import\s\+WebSocketServerProtocol\s*$/from websockets.server import WebSocketServerProtocol, serve/g" "$TARGET_BRIDGE_PY"

  # Ensure ConnectionClosed import exists
  grep -q "from websockets.exceptions import ConnectionClosed" "$TARGET_BRIDGE_PY" || \
    sed -i '1,/^$/s/^from websockets.server.*/from websockets.server import WebSocketServerProtocol, serve\nfrom websockets.exceptions import ConnectionClosed/' "$TARGET_BRIDGE_PY"

  # Ensure handler signature without path parameter
  sed -i 's/async def _handle_websocket_client([^)]*path: str)/async def _handle_websocket_client(self, websocket: WebSocketServerProtocol)/g' "$TARGET_BRIDGE_PY"

  # Replace websockets.serve with serve symbol (if present)
  sed -i "s/websockets\.serve/serve/g" "$TARGET_BRIDGE_PY"
  # Also fix legacy accidental 'from server import serve' occurrences
  sed -i "s/^\s*from\s\+server\s\+import\s\+serve\s*$/from websockets.server import serve/g" "$TARGET_BRIDGE_PY"

  # Replace exception usage for ConnectionClosed
  sed -i "s/except websockets\.exceptions\.ConnectionClosed:/except ConnectionClosed:/g" "$TARGET_BRIDGE_PY"

  green "Patched $TARGET_BRIDGE_PY"
}

restart_service() {
  systemctl restart "$SERVICE"
  sleep 1
  systemctl status "$SERVICE" --no-pager || true
}

verify() {
  ss -tulpn | grep ":$PORT" || true
}

main() {
  req_root
  patch_bridge_py
  restart_service
  verify
  yellow "Done. Check logs: journalctl -u $SERVICE -n 100 --no-pager"
}

main "$@"
