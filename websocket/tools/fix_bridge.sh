#!/bin/bash
# One-shot fixer for WebSocket Bridge on stallion-2 (RPi4)
# - Align websockets handler/API in bridge.py
# - Ensure log dir
# - Stop old processes on port 8765
# - Patch systemd unit (MemoryLimit->MemoryMax)
# - Restart service and verify

set -euo pipefail

SERVICE="websocket-bridge"
BRIDGE_DIR="/opt/websocket-bridge"
BRIDGE_PY="$BRIDGE_DIR/bridge/bridge.py"
UNIT_FILE="/etc/systemd/system/${SERVICE}.service"
LOG_DIR="/var/log/bridge"
PORT=8765

red() { echo -e "\033[31m$*\033[0m"; }
green() { echo -e "\033[32m$*\033[0m"; }
yellow() { echo -e "\033[33m$*\033[0m"; }

req_root() {
  if [[ $EUID -ne 0 ]]; then
    red "Please run as root: sudo bash fix_bridge.sh"
    exit 1
  fi
}

backup_file() {
  local f="$1"
  if [[ -f "$f" ]]; then
    cp "$f" "${f}.bak.$(date +%Y%m%d-%H%M%S)"
  fi
}

ensure_log_dir() {
  if [[ ! -d "$LOG_DIR" ]]; then
    mkdir -p "$LOG_DIR"
    chown jimmy:jimmy "$LOG_DIR" || true
    green "Created log dir $LOG_DIR"
  else
    yellow "Log dir exists: $LOG_DIR"
  fi
}

patch_unit() {
  if [[ -f "$UNIT_FILE" ]]; then
    backup_file "$UNIT_FILE"
    sed -i 's/^MemoryLimit=/MemoryMax=/g' "$UNIT_FILE"
    systemctl daemon-reload
    yellow "Patched unit file MemoryLimit->MemoryMax and reloaded systemd"
  else
    yellow "Unit file not found: $UNIT_FILE (skipping)"
  fi
}

stop_old_processes() {
  systemctl stop "$SERVICE" || true

  local pids
  pids=$(lsof -t -i :$PORT || true)
  if [[ -n "$pids" ]]; then
    yellow "Killing processes on port $PORT: $pids"
    kill $pids || true
  fi

  pkill -f magnum_basen_ws_bridge || true
  pkill -f magws || true
}

patch_websocket_handler() {
  if [[ ! -f "$BRIDGE_PY" ]]; then
    red "bridge.py not found at $BRIDGE_PY"
    exit 1
  fi
  backup_file "$BRIDGE_PY"

  # Ensure handler signature matches new websockets API (no path)
  sed -i 's/async def _handle_websocket_client(.*path: str)/async def _handle_websocket_client(self, websocket: WebSocketServerProtocol)/g' "$BRIDGE_PY"

  # Use 'serve' from websockets.server and fix imports robustly
  sed -i "s/websockets\.serve/serve/g" "$BRIDGE_PY"
  # Fix any incorrect import lines produced by previous patches
  sed -i "s/^from server import WebSocketServerProtocol$/from websockets.server import WebSocketServerProtocol, serve/g" "$BRIDGE_PY"
  sed -i "s/^from websockets\.server import WebSocketServerProtocol$/from websockets.server import WebSocketServerProtocol, serve/g" "$BRIDGE_PY"

  # ConnectionClosed import and usage
  grep -q "from websockets.exceptions import ConnectionClosed" "$BRIDGE_PY" || \
    sed -i '1,/^$/s/^from websockets.server.*/from websockets.server import WebSocketServerProtocol, serve\nfrom websockets.exceptions import ConnectionClosed/' "$BRIDGE_PY"
  sed -i "s/except websockets\.exceptions\.ConnectionClosed:/except ConnectionClosed:/g" "$BRIDGE_PY"

  green "Patched websocket handler signature and server call"
}

restart_service() {
  systemctl start "$SERVICE"
  sleep 1
  systemctl status "$SERVICE" --no-pager || true
}

verify_port() {
  local out
  out=$(ss -tulpn 2>/dev/null | grep ":$PORT" || true)
  if [[ -n "$out" ]]; then
    green "Port $PORT is now listening:"
    echo "$out"
  else
    red "Port $PORT is not listening. Check service logs: journalctl -u $SERVICE -f"
  fi
}

main() {
  req_root
  ensure_log_dir
  patch_unit
  stop_old_processes
  patch_websocket_handler
  restart_service
  verify_port
  echo
  yellow "Tip: Test from another machine: wscat -c ws://<RPi-IP>:$PORT"
}

main "$@"
#!/bin/bash
# One-shot fixer for WebSocket Bridge on stallion-2 (RPi4)
# - Fix websockets handler signature
# - Ensure log dir exists
# - Stop old bridge processes on port 8765
# - Patch systemd unit (MemoryLimit->MemoryMax)
# - Restart service and show status

set -euo pipefail

SERVICE="websocket-bridge"
BRIDGE_DIR="/opt/websocket-bridge"
BRIDGE_PY="$BRIDGE_DIR/bridge/bridge.py"
UNIT_FILE="/etc/systemd/system/${SERVICE}.service"
LOG_DIR="/var/log/bridge"
PORT=8765

red() { echo -e "\033[31m$*\033[0m"; }
green() { echo -e "\033[32m$*\033[0m"; }
yellow() { echo -e "\033[33m$*\033[0m"; }

req_root() {
  if [[ $EUID -ne 0 ]]; then
    red "Please run as root: sudo bash fix_bridge.sh"
    exit 1
  fi
}

backup_file() {
  local f="$1"
  if [[ -f "$f" ]]; then
    cp "$f" "${f}.bak.$(date +%Y%m%d-%H%M%S)"
  fi
}

ensure_log_dir() {
  if [[ ! -d "$LOG_DIR" ]]; then
    mkdir -p "$LOG_DIR"
    chown jimmy:jimmy "$LOG_DIR" || true
    green "Created log dir $LOG_DIR"
  else
    yellow "Log dir exists: $LOG_DIR"
  fi
}

patch_unit() {
  if [[ -f "$UNIT_FILE" ]]; then
    backup_file "$UNIT_FILE"
    # Replace deprecated MemoryLimit with MemoryMax
    sed -i 's/^MemoryLimit=/MemoryMax=/g' "$UNIT_FILE"
    systemctl daemon-reload
    yellow "Patched unit file MemoryLimit->MemoryMax and reloaded systemd"
  else
    yellow "Unit file not found: $UNIT_FILE (skipping)"
  fi
}

stop_old_processes() {
  # Stop service while patching
  systemctl stop "$SERVICE" || true

  # Kill anything listening on port 8765
  local pids
  pids=$(lsof -t -i :$PORT || true)
  if [[ -n "$pids" ]]; then
    yellow "Killing processes on port $PORT: $pids"
    kill $pids || true
  fi

  # Kill known old bridges
  pkill -f magnum_basen_ws_bridge || true
  pkill -f magws || true
}

patch_websocket_handler() {
  if [[ ! -f "$BRIDGE_PY" ]]; then
    red "bridge.py not found at $BRIDGE_PY"
    exit 1
  fi
  backup_file "$BRIDGE_PY"

  # Ensure handler signature does NOT include path (new websockets API)
  sed -i 's/async def _handle_websocket_client(.*websocket: WebSocketServerProtocol, path: str)/async def _handle_websocket_client(self, websocket: WebSocketServerProtocol)/g' "$BRIDGE_PY"

  # Ensure using 'serve' from websockets.server
  sed -i "s/websockets\.serve/serve/g" "$BRIDGE_PY"
  sed -i "s/from websockets\.server import WebSocketServerProtocol/from websockets.server import WebSocketServerProtocol, serve/g" "$BRIDGE_PY"
  sed -i "s/except websockets\.exceptions\.ConnectionClosed:/except ConnectionClosed:/g" "$BRIDGE_PY"
  # Add import for ConnectionClosed if missing
  grep -q "from websockets.exceptions import ConnectionClosed" "$BRIDGE_PY" || \
    sed -i '1,/^$/s/^from websockets.server.*/from websockets.server import WebSocketServerProtocol, serve\nfrom websockets.exceptions import ConnectionClosed/' "$BRIDGE_PY"

  green "Patched websocket handler signature and server call"
}

restart_service() {
  systemctl start "$SERVICE"
  sleep 1
  systemctl status "$SERVICE" --no-pager || true
}

verify_port() {
  local out
  out=$(netstat -tulpn 2>/dev/null | grep ":$PORT" || true)
  if [[ -n "$out" ]]; then
    green "Port $PORT is now listening:"
    echo "$out"
  else
    red "Port $PORT is not listening. Check service logs: journalctl -u $SERVICE -f"
  fi
}

main() {
  req_root
  ensure_log_dir
  patch_unit
  stop_old_processes
  patch_websocket_handler
  restart_service
  verify_port
  echo
  yellow "Tip: Test from another machine: wscat -c ws://<RPi-IP>:8765"
}

main "$@"
