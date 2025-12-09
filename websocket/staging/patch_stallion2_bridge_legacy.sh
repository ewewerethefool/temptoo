#!/bin/bash
# Force legacy websockets API in installed bridge.py to match older code paths
# - Uses `import websockets` and `websockets.serve`
# - Handler keeps signature `(self, websocket, path)`
# - Exceptions use `websockets.exceptions.ConnectionClosed`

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

patch_to_legacy() {
  if [[ ! -f "$TARGET_BRIDGE_PY" ]]; then
    red "bridge.py not found at $TARGET_BRIDGE_PY"
    exit 1
  fi
  backup_file "$TARGET_BRIDGE_PY"

  # Ensure `import websockets` is present
  grep -q '^import websockets$' "$TARGET_BRIDGE_PY" || \
    sed -i '1,/^$/s/^from websockets.server.*/import websockets\nfrom websockets.server import WebSocketServerProtocol/' "$TARGET_BRIDGE_PY"

  # Remove accidental ', serve' from websockets.server import lines
  sed -i "s/^\s*from\s\+websockets\.server\s\+import\s\+WebSocketServerProtocol\s*,\s*serve\s*$/from websockets.server import WebSocketServerProtocol/g" "$TARGET_BRIDGE_PY"

  # Fix any bad 'from server import ...' lines
  sed -i "s/^\s*from\s\+server\s\+import\s\+WebSocketServerProtocol.*$/from websockets.server import WebSocketServerProtocol/g" "$TARGET_BRIDGE_PY"

  # Use websockets.serve in server start
  sed -i "s/^\s*self\.server\s*=\s*await\s*serve\s*(/        self.server = await websockets.serve(/g" "$TARGET_BRIDGE_PY"
  sed -i "s/^\s*self\.server\s*=\s*await\s*websockets\.serve\s*(/        self.server = await websockets.serve(/g" "$TARGET_BRIDGE_PY"

  # Handler signature should include path
  sed -i 's/async def _handle_websocket_client([^)]*)/async def _handle_websocket_client(self, websocket: WebSocketServerProtocol, path: str)/g' "$TARGET_BRIDGE_PY"

  # Exceptions: use module-qualified ConnectionClosed
  sed -i "s/^\s*except\s\+ConnectionClosed\s*:/        except websockets.exceptions.ConnectionClosed:/g" "$TARGET_BRIDGE_PY"

  green "Patched $TARGET_BRIDGE_PY to legacy websockets API"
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
  patch_to_legacy
  restart_service
  verify
  yellow "Done. Check logs: journalctl -u $SERVICE -n 100 --no-pager"
}

main "$@"
